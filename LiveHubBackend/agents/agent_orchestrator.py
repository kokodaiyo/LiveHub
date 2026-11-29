"""LiveHub 三 Agent 路由与受约束的下一步建议；不执行建单或通知。"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from core.livehub_contracts import AgentAction, AgentType, LiveHubIntentResult, Priority, PriorityDecision, RequestType
from core.llm_client import create_llm_client
from core.llm_utils import extract_text_content

logger = logging.getLogger(__name__)


class QuestionCode(str, Enum):
    NONE = "none"
    RISK_STATUS = "risk_status"
    LOCATION = "location"
    CONTACT = "contact"
    BILLING_DETAIL = "billing_detail"
    SERVICE_SCOPE = "service_scope"


QUESTION_TEXT = {
    QuestionCode.RISK_STATUS: "请确认这是否为正在发生的情况，以及现场是否有人被困或存在电气危险。",
    QuestionCode.LOCATION: "请补充故障发生的楼号、单元或具体公共区域。",
    QuestionCode.CONTACT: "请补充便于物业回访的联系方式。",
    QuestionCode.BILLING_DETAIL: "请说明你想了解收费标准、计算方式还是缴费时间。",
    QuestionCode.SERVICE_SCOPE: "请说明你想了解哪项物业服务或设施。",
}


_PROMPTS = {
    AgentType.GENERAL: (
        "你是 LiveHub 本小区通用物业服务 Agent。负责物业公告、服务事项和一般咨询。"
        "只服务本小区，无需询问小区归属。业务结论必须来自已核验的知识片段；你在此阶段只选择下一步动作与追问类型。"
    ),
    AgentType.FAULT: (
        "你是 LiveHub 故障处理 Agent。识别报修所需的位置、联系方式及现场风险，优先关照困人、漏水接近电气设施。"
        "紧急情况先提示安全求助，不因信息缺失而降低风险等级。你只能建议报修或追问，不能声称已建单、通知、派工或修复。"
    ),
    AgentType.BILLING: (
        "你是 LiveHub 物业收费答疑 Agent。只依据本小区已核验的收费规则解释标准、计算口径和期限。"
        "不能查询或猜测某户实际应缴、已缴、欠缴金额；实际账单核对与收费争议只能建议人工处理。"
        "不能承诺减免、调整费用或声称已建人工处理单。"
    ),
}

_BILLING = re.compile(r"物业费|收费|缴费|车位费|停车费|充电费|账单|费用|多收|欠费|已缴|缴纳|减免|发票")
_FAULT = re.compile(r"报修|漏水|渗水|爆管|电梯|停电|停水|设备|维修|故障|门禁|照明|水龙头|配电箱")
_BILL_REVIEW = re.compile(r"实际账单|应缴|已缴|欠缴|多收|少收|重复收费|收费争议|账单争议|核对|对账|减免|我家.{0,12}(?:账单|多了|少了|多少钱|交了|扣了)")
_GENERAL_HANDOFF = re.compile(r"转人工|人工客服|找人工|人工处理|投诉")
_LOCATION = re.compile(r"(?:\d+|[一二三四五六七八九十]+)号楼|(?:\d+|[一二三四五六七八九十]+)栋|地库|地下车库|楼道|单元|门口|大厅|公共区域")
_CONTACT = re.compile(r"1[3-9]\d{9}|0\d{2,3}-?\d{7,8}")


@dataclass
class AgentAdvice:
    agent_type: AgentType
    action: AgentAction
    question_code: QuestionCode = QuestionCode.NONE
    missing_fields: List[str] = field(default_factory=list)
    handoff_reason_code: Optional[str] = None
    model_available: bool = False
    skills_used: List[Dict[str, Any]] = field(default_factory=list)


class BaseAgent:
    def __init__(self, agent_type: AgentType, client: Any, model: str, skill_manager: Optional[Any], timeout_s: float):
        self.agent_type = agent_type
        self._client = client
        self._model = model
        self._skill_manager = skill_manager
        self._timeout_s = timeout_s
        self.calls = 0
        self.successes = 0

    def system_prompt(self, message: str) -> str:
        prompt = _PROMPTS[self.agent_type]
        skills = self._skill_manager.prompt_for(message, self.agent_type.value) if self._skill_manager else ""
        return (
            f"{prompt}\n\n{skills}\n\n"
            "只返回 JSON：{\"action\":\"answer|clarify|repair_intake|human_handoff|ticket_status\","
            "\"question_code\":\"none|risk_status|location|contact|billing_detail|service_scope\"}。"
            "这只是建议，不执行操作；不得返回自由文本、电话、金额、优先级或工单状态。"
        )

    async def suggest(self, message: str, request_type: RequestType) -> tuple[Optional[AgentAction], QuestionCode]:
        self.calls += 1
        try:
            response = await asyncio.wait_for(self._client.messages.create(
                model=self._model,
                max_tokens=160,
                temperature=0.0,
                system=self.system_prompt(message),
                messages=[{"role": "user", "content": f"请求类型：{request_type.value}\n用户消息：{message}"}],
            ), timeout=self._timeout_s)
            raw = extract_text_content(response.content)
            data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
            action = AgentAction(data["action"])
            question = QuestionCode(data.get("question_code", "none"))
            self.successes += 1
            return action, question
        except Exception as error:
            logger.warning("LiveHub %s Agent 建议不可用，使用后端规则: %s", self.agent_type.value, error)
            return None, QuestionCode.NONE


class AgentOrchestrator:
    """路由与受控建议。建单和最终回复由 API 的后端流程负责。"""

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        model: str = "claude-3-5-sonnet-20241022",
        skill_manager: Optional[Any] = None,
        api_format: str = "anthropic",
        timeout_s: float = 3.0,
    ):
        client = create_llm_client(api_key, base_url, api_format)
        self._skill_manager = skill_manager
        self._agents = {
            agent_type: BaseAgent(agent_type, client, model, skill_manager, timeout_s)
            for agent_type in AgentType
        }

    def set_skill_manager(self, skill_manager: Optional[Any]) -> None:
        self._skill_manager = skill_manager
        for agent in self._agents.values():
            agent._skill_manager = skill_manager

    @staticmethod
    def route(message: str, recognition: LiveHubIntentResult) -> AgentType:
        if recognition.request_type == RequestType.FAULT_REPORT:
            return AgentType.FAULT
        if recognition.request_type == RequestType.TICKET_STATUS:
            return AgentType.GENERAL
        billing, fault = bool(_BILLING.search(message)), bool(_FAULT.search(message))
        if billing and fault:
            return AgentType.GENERAL
        if billing:
            return AgentType.BILLING
        if fault:
            return AgentType.FAULT
        return AgentType.GENERAL

    async def run(
        self,
        message: str,
        recognition: LiveHubIntentResult,
        priority_decision: Optional[PriorityDecision] = None,
    ) -> AgentAdvice:
        agent_type = self.route(message, recognition)
        action, question, missing, handoff_reason = self._policy(message, recognition, agent_type)
        # P0、查单和实际账单人工核对均有确定性流程，不等待模型。
        model_available = False
        if action not in (AgentAction.TICKET_STATUS, AgentAction.HUMAN_HANDOFF) and not (
            priority_decision and priority_decision.priority == Priority.P0
        ):
            proposed_action, proposed_question = await self._agents[agent_type].suggest(message, recognition.request_type)
            model_available = proposed_action is not None
            if action == AgentAction.ANSWER and proposed_action == AgentAction.CLARIFY:
                if proposed_question in (QuestionCode.BILLING_DETAIL, QuestionCode.SERVICE_SCOPE):
                    action, question = AgentAction.CLARIFY, proposed_question
            elif action == AgentAction.CLARIFY and question == QuestionCode.NONE:
                question = proposed_question
        skills_used = self._skill_manager.usage_for(message, agent_type.value) if self._skill_manager else []
        return AgentAdvice(
            agent_type=agent_type,
            action=action,
            question_code=question,
            missing_fields=missing,
            handoff_reason_code=handoff_reason,
            model_available=model_available,
            skills_used=skills_used,
        )

    @staticmethod
    def _policy(message: str, recognition: LiveHubIntentResult, agent_type: AgentType):
        if recognition.request_type == RequestType.TICKET_STATUS:
            return AgentAction.TICKET_STATUS, QuestionCode.NONE, [], None
        if recognition.request_type == RequestType.FAULT_REPORT:
            missing = []
            if not _LOCATION.search(message):
                missing.append("location")
            if not _CONTACT.search(message):
                missing.append("contact")
            question = QuestionCode.LOCATION if "location" in missing else (
                QuestionCode.CONTACT if "contact" in missing else QuestionCode.NONE
            )
            return AgentAction.REPAIR_INTAKE, question, missing, None
        if recognition.needs_clarification:
            return AgentAction.CLARIFY, QuestionCode.RISK_STATUS, [], None
        if agent_type == AgentType.BILLING and _BILL_REVIEW.search(message):
            reason = "BILLING_DISPUTE" if re.search(r"多收|少收|重复收费|争议|减免", message) else "BILLING_RECORD_REVIEW"
            return AgentAction.HUMAN_HANDOFF, QuestionCode.NONE, [], reason
        if _GENERAL_HANDOFF.search(message):
            reason = "COMPLAINT" if "投诉" in message else "USER_REQUESTED_HUMAN"
            return AgentAction.HUMAN_HANDOFF, QuestionCode.NONE, [], reason
        return AgentAction.ANSWER, QuestionCode.NONE, [], None

    def get_stats(self) -> Dict[str, Any]:
        return {
            agent_type.value: {
                "calls": agent.calls,
                "success_rate": round(agent.successes / agent.calls, 3) if agent.calls else 1.0,
            }
            for agent_type, agent in self._agents.items()
        }
