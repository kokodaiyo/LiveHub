"""LiveHub 请求类型与风险事实的确定性校验；不计算工单优先级。"""

import re
from typing import List, Optional

from core.livehub_contracts import RequestType, RiskFact, RiskFactCode


_CLAUSE = re.compile(r"[^，,。；;！!？?\n]+")
_PATTERNS = {
    RiskFactCode.PERSON_TRAPPED: re.compile(r"(?:有人|人员|乘客|孩子|老人|我|我们|本人)?(?:被困|困在电梯|困人)|电梯(?:把)?(?:我|我们)困住"),
    RiskFactCode.CONTINUOUS_LEAK: re.compile(r"持续(?:大量)?漏水|一直(?:大量)?漏水|不断漏水|大量漏水|水流不停|爆管|水管爆裂"),
    RiskFactCode.ACTIVE_LEAK: re.compile(r"漏水|渗水|滴水|水管破|爆管"),
    RiskFactCode.ELEVATOR_STOPPED: re.compile(r"电梯(?:停了|停运|故障|不动|坏了|停用)|停梯"),
}
_ELECTRIC = re.compile(r"配电箱|电箱|插座|电线|电闸|电气设施|电器|强电")
_WATER = re.compile(r"漏水|渗水|水流|积水|进水|水管破|爆管")
_NEGATION = re.compile(r"(?:没有|没人|无人|并未|未|没|不|无|不是).{0,3}$")
_DIRECT_TRAPPED = re.compile(r"(?:我|我们|本人)(?:现在|正在|已经|刚刚|又|还)?(?:被困|困在电梯)|电梯(?:把)?(?:我|我们)困住")
_RESOLVED_TRAPPED = re.compile(r"(?:已经|已|后来|现在)(?:脱困|脱险|出来|获救)|(?:不再|不|没)(?:被困|困在)")
_HYPOTHETICAL = ("如果", "假如", "假设", "万一", "比如", "举例", "之前", "去年", "上次", "过去", "昨天", "前天", "当时", "曾经")
_NOW = ("现在", "目前", "正在", "刚刚", "刚才", "我家", "我们楼", "本楼", "楼道里")
_FAULT = re.compile(r"报修|漏水|渗水|滴水|爆管|电梯|停电|停水|灯坏|照明坏|门禁坏|设备故障|维修|水管|水龙头|下水道|电闸")
_STATUS = re.compile(r"工单|报修单|处理单|维修单|单号")
_STATUS_ACTION = re.compile(r"查询|查一下|查查|进度|状态|怎么样了|处理到哪|编号|单号|跟进")


def _not_current(clause: str, match_start: int, message: str, *, direct_report: bool = False) -> bool:
    before = clause[:match_start]
    if _NEGATION.search(before[-7:]):
        return True
    if any(term in before for term in ("如果", "假如", "假设", "万一", "比如", "举例", "之前", "去年", "上次", "过去", "昨天", "前天", "当时", "曾经")):
        return True
    if any(term in clause for term in _HYPOTHETICAL) and not any(term in clause for term in _NOW):
        return True
    # “我被困在电梯里怎么办”是在报告自己的处境；问号不应覆盖明确的现场事实。
    if direct_report and not _RESOLVED_TRAPPED.search(clause[match_start:]):
        return False
    if any(term in message for term in ("怎么办", "如何处理", "应急措施", "会不会", "是否会", "是否", "有没有")):
        if not any(term in message for term in ("正在", "我家", "我们楼", "刚刚", "刚才")):
            return True
    if ("吗" in message or "？" in message or "?" in message) and not any(term in message for term in ("正在", "我家", "我们楼", "刚刚", "刚才")):
        return True
    return False


def scan_risk_facts(message: str) -> List[RiskFact]:
    """从当前消息提取有原文位置的事实；否定、假设和一般问法不算现场事实。"""
    facts: List[RiskFact] = []
    seen = set()
    for clause_match in _CLAUSE.finditer(message):
        clause = clause_match.group().strip()
        if not clause:
            continue
        for code, pattern in _PATTERNS.items():
            for match in pattern.finditer(clause):
                direct_report = code == RiskFactCode.PERSON_TRAPPED and bool(
                    _DIRECT_TRAPPED.search(clause[max(0, match.start() - 8):match.end() + 8])
                )
                if _not_current(clause, match.start(), message, direct_report=direct_report):
                    continue
                evidence = match.group()
                key = (code, evidence)
                if key not in seen:
                    facts.append(RiskFact(code=code, evidence=evidence, source="rule"))
                    seen.add(key)
        water = _WATER.search(clause)
        electric = _ELECTRIC.search(clause)
        between = clause[min(water.end(), electric.end()):max(water.start(), electric.start())] if water and electric else ""
        if water and electric and not _not_current(clause, water.start(), message) and not re.search(r"没有|未|不|远离", between):
            start, end = min(water.start(), electric.start()), max(water.end(), electric.end())
            evidence = clause[start:end]
            key = (RiskFactCode.WATER_NEAR_ELECTRICITY, evidence)
            if key not in seen:
                facts.append(RiskFact(code=RiskFactCode.WATER_NEAR_ELECTRICITY, evidence=evidence, source="rule"))
                seen.add(key)
    return facts


def validate_model_fact(message: str, code: RiskFactCode, evidence: str) -> Optional[RiskFact]:
    """模型只能补充可在原文定位、且通过同一现时性规则的事实。"""
    if not evidence or evidence not in message:
        return None
    if not any(fact.code == code for fact in scan_risk_facts(evidence)):
        return None
    # 原文中的否定或假设可能在摘录之外，需在整条消息里再校验。
    if not any(fact.code == code and fact.evidence in evidence for fact in scan_risk_facts(message)):
        return None
    return RiskFact(code=code, evidence=evidence, source="model")


def classify_request(message: str, facts: List[RiskFact], model_type: Optional[RequestType] = None) -> RequestType:
    """确定性事实优先；混合诉求中的现场报修优先于查单。"""
    if facts:
        return RequestType.FAULT_REPORT
    if _STATUS.search(message) and _STATUS_ACTION.search(message):
        return RequestType.TICKET_STATUS
    if any(term in message for term in ("吗", "是否", "有没有", "会不会")) and not any(term in message for term in ("正在", "我家", "我们楼", "刚刚", "刚才")):
        return RequestType.CONSULTATION
    if any(term in message for term in _HYPOTHETICAL) and not any(term in message for term in _NOW):
        return RequestType.CONSULTATION
    if _FAULT.search(message) and any(term in message for term in ("报修", "帮我修", "请来修", "坏了", "停了", "漏水了", "正在", "现在", "我家")):
        if not any(term in message for term in _HYPOTHETICAL):
            return RequestType.FAULT_REPORT
    if model_type == RequestType.FAULT_REPORT and _FAULT.search(message):
        if not any(term in message for term in ("怎么办", "如何", "假如", "如果")):
            return model_type
    return RequestType.CONSULTATION


def needs_risk_clarification(message: str, request_type: RequestType, facts: List[RiskFact]) -> bool:
    if request_type != RequestType.CONSULTATION or facts:
        return False
    if re.search(r"(?:没有|没人|无人|并未|未|没|不).{0,3}(?:被困|困人)", message):
        return False
    return bool(re.search(r"困人|被困|配电箱.{0,12}漏水|漏水.{0,12}配电箱", message))
