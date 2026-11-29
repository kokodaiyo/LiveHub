"""LiveHub 演示分级规则：只依据当前消息中重新校验的事实决定优先级。"""

from typing import Optional

from core.livehub_contracts import LiveHubIntentResult, Priority, PriorityDecision, RequestType, RiskFactCode
from core.livehub_intent import scan_risk_facts


# 同级规则按表中顺序稳定择一；级别和处置标准仍需物业确认。
_RULES = (
    (RiskFactCode.PERSON_TRAPPED, Priority.P0, "有人被困，涉及人身安全"),
    (RiskFactCode.WATER_NEAR_ELECTRICITY, Priority.P0, "漏水接近电气设施，存在触电风险"),
    (RiskFactCode.ELEVATOR_STOPPED, Priority.P1, "电梯停运或故障，影响重要设施使用"),
    (RiskFactCode.CONTINUOUS_LEAK, Priority.P1, "持续或大量漏水，需要尽快处置"),
    (RiskFactCode.ACTIVE_LEAK, Priority.P2, "存在一般漏水或滴漏"),
)


def decide_repair_priority(message: str, recognition: LiveHubIntentResult) -> Optional[PriorityDecision]:
    """重新扫描原文，不信任模型给出的等级、事实代码或脱离原文的证据。"""
    verified = scan_risk_facts(message)
    if recognition.request_type != RequestType.FAULT_REPORT and not verified:
        return None

    for code, priority, reason in _RULES:
        evidence = list(dict.fromkeys(fact.evidence for fact in verified if fact.code == code))
        if evidence:
            return PriorityDecision(
                priority=priority,
                reason_code=code.value,
                reason=reason,
                matched_fact_codes=[code],
                evidence=evidence,
            )

    # 只有已识别为现场报修、但没有命中上述风险事实时才给基础级别。
    return PriorityDecision(
        priority=Priority.P2,
        reason_code="GENERAL_FAULT",
        reason="现场故障描述未命中更高风险规则，需补充具体情况",
    )
