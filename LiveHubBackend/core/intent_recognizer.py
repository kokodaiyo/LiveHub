"""LiveHub 小区物业请求识别器。模型辅助提取，后端校验现场事实。"""

import asyncio
import json
import logging
import math
from typing import Any, Dict, List, Optional

from core.livehub_contracts import LiveHubIntentResult, RequestType, RiskFactCode
from core.livehub_intent import classify_request, needs_risk_clarification, scan_risk_facts, validate_model_fact
from core.llm_client import create_llm_client
from core.llm_utils import extract_text_content

logger = logging.getLogger(__name__)


class IntentRecognizer:
    """在回答前确定咨询、现场报修或查工单；不决定工单优先级。"""

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        model: str = "claude-3-5-sonnet-20241022",
        api_format: str = "anthropic",
        timeout_s: float = 5.0,
    ):
        self.client = create_llm_client(api_key, base_url, api_format)
        self.model = model
        self.timeout_s = timeout_s

    async def recognize(
        self,
        message: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> LiveHubIntentResult:
        """规则兜底先扫描原文；模型结果只有通过事实代码与证据校验才被采纳。"""
        facts = scan_risk_facts(message)
        context = "\n".join(
            f"{item.get('role', '')}: {str(item.get('content', ''))[:200]}"
            for item in (history or [])[-3:]
        )
        prompt = f"""你是本小区物业请求识别器。只分析最后一条用户消息；最近对话仅用于理解省略指代。
请求类型只能是 consultation（咨询规则、假设或应急知识）、fault_report（正在发生的故障报修）、ticket_status（查询已有工单）。
仅提取正在发生且未被否定的风险事实。每条 evidence 必须逐字摘自最后一条用户消息。不要判断 P0/P1/P2。
事实代码：PERSON_TRAPPED、WATER_NEAR_ELECTRICITY、CONTINUOUS_LEAK、ACTIVE_LEAK、ELEVATOR_STOPPED。
示例：“电梯停了，没有人被困”→ fault_report，只提取 ELEVATOR_STOPPED。
示例：“电梯困人怎么办”→ consultation，facts 为空。
示例：“我家漏水到配电箱旁边”→ fault_report，提取 WATER_NEAR_ELECTRICITY 和 ACTIVE_LEAK。
最近对话：{context or '无'}
最后一条用户消息：{message}
只返回 JSON：{{"request_type":"consultation|fault_report|ticket_status","confidence":0.0,"facts":[{{"code":"PERSON_TRAPPED","evidence":"原文"}}]}}"""
        data: Dict[str, Any] = {}
        try:
            response = await asyncio.wait_for(self.client.messages.create(
                model=self.model,
                max_tokens=300,
                temperature=0.0,
                messages=[{"role": "user", "content": prompt}],
            ), timeout=self.timeout_s)
            raw = extract_text_content(response.content)
            parsed = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
            if isinstance(parsed, dict):
                data = parsed
        except Exception as error:
            logger.warning("LiveHub 意图模型不可用，使用规则兜底: %s", error)

        raw_facts = data.get("facts")
        for raw_fact in raw_facts if isinstance(raw_facts, list) else []:
            if not isinstance(raw_fact, dict):
                continue
            try:
                code = RiskFactCode(raw_fact.get("code"))
                fact = validate_model_fact(message, code, raw_fact.get("evidence", ""))
            except (TypeError, ValueError):
                continue
            if fact and not any(item.code == fact.code for item in facts):
                facts.append(fact)

        try:
            model_type = RequestType(data.get("request_type"))
        except ValueError:
            model_type = None
        request_type = classify_request(message, facts, model_type)
        try:
            confidence = float(data.get("confidence", 0.0))
            if not math.isfinite(confidence):
                confidence = 0.0
            confidence = min(max(confidence, 0.0), 1.0)
        except (TypeError, ValueError):
            confidence = 0.0
        return LiveHubIntentResult(
            request_type=request_type,
            risk_facts=facts,
            confidence=confidence,
            needs_clarification=needs_risk_clarification(message, request_type, facts),
            reason="model_and_rules" if data else "rule_fallback",
        )
