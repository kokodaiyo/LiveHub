"""LiveHub v1 数据与 API 契约；业务流程将在后续改造步骤接入。"""

from datetime import date, datetime
from enum import Enum
from typing import Dict, List, Literal, Optional, Set
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AgentType(str, Enum):
    GENERAL = "general"
    FAULT = "fault"
    BILLING = "billing"


class RequestType(str, Enum):
    CONSULTATION = "consultation"
    FAULT_REPORT = "fault_report"
    TICKET_STATUS = "ticket_status"


class AgentAction(str, Enum):
    ANSWER = "answer"
    CLARIFY = "clarify"
    REPAIR_INTAKE = "repair_intake"
    HUMAN_HANDOFF = "human_handoff"
    TICKET_STATUS = "ticket_status"


class RiskFactCode(str, Enum):
    PERSON_TRAPPED = "PERSON_TRAPPED"
    WATER_NEAR_ELECTRICITY = "WATER_NEAR_ELECTRICITY"
    CONTINUOUS_LEAK = "CONTINUOUS_LEAK"
    ACTIVE_LEAK = "ACTIVE_LEAK"
    ELEVATOR_STOPPED = "ELEVATOR_STOPPED"


class RiskFact(ContractModel):
    code: RiskFactCode
    evidence: str = Field(min_length=1)
    source: Literal["rule", "model"]


class LiveHubIntentResult(ContractModel):
    request_type: RequestType
    risk_facts: List[RiskFact] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    needs_clarification: bool = False
    reason: str = ""


class RecentTurn(ContractModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=500)


class DocumentType(str, Enum):
    NOTICE = "notice"
    FEE_RULE = "fee_rule"
    EQUIPMENT_MANUAL = "equipment_manual"
    SERVICE_GUIDE = "service_guide"


class ValidityBasis(str, Enum):
    DATED = "dated"
    UNDATED_ASSUMED_ACTIVE = "undated_assumed_active"


class Priority(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"


class PriorityDecision(ContractModel):
    """后端规则结果；rule_set 明示当前为待物业确认的演示规则。"""

    priority: Priority
    reason_code: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    rule_set: Literal["livehub-demo-v1"] = "livehub-demo-v1"
    matched_fact_codes: List[RiskFactCode] = Field(default_factory=list)
    evidence: List[str] = Field(default_factory=list)


class TicketKind(str, Enum):
    REPAIR = "repair"
    HUMAN_HANDOFF = "human_handoff"


class RepairStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class HandoffStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


# 首版只允许线性流转；重开或取消需先明确业务规则。
REPAIR_TRANSITIONS: Dict[RepairStatus, Set[RepairStatus]] = {
    RepairStatus.OPEN: {RepairStatus.IN_PROGRESS},
    RepairStatus.IN_PROGRESS: {RepairStatus.RESOLVED},
    RepairStatus.RESOLVED: {RepairStatus.CLOSED},
    RepairStatus.CLOSED: set(),
}
HANDOFF_TRANSITIONS: Dict[HandoffStatus, Set[HandoffStatus]] = {
    HandoffStatus.OPEN: {HandoffStatus.IN_PROGRESS},
    HandoffStatus.IN_PROGRESS: {HandoffStatus.RESOLVED},
    HandoffStatus.RESOLVED: {HandoffStatus.CLOSED},
    HandoffStatus.CLOSED: set(),
}


class SubmissionState(str, Enum):
    CREATED = "created"
    QUEUED = "queued"
    FAILED = "failed"


class KnowledgeDocument(ContractModel):
    source_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    document_type: DocumentType
    version: str = Field(min_length=1, max_length=80)
    effective_date: Optional[date] = None
    expires_at: Optional[date] = None
    validity_basis: ValidityBasis = ValidityBasis.DATED
    applicable_scope: Optional[str] = None  # 例如某栋、某设备；不是小区身份校验
    section: Optional[str] = None
    page: Optional[int] = Field(default=None, ge=1)
    event_start: Optional[date] = None
    event_end: Optional[date] = None
    published_at: Optional[datetime] = None
    event_start_at: Optional[datetime] = None
    event_end_at: Optional[datetime] = None
    expected_restore_at: Optional[datetime] = None
    confirmed_restored_at: Optional[datetime] = None
    status_observed_at: Optional[datetime] = None
    source_file: Optional[str] = None

    @model_validator(mode="after")
    def check_dates(self) -> "KnowledgeDocument":
        if self.validity_basis == ValidityBasis.DATED and self.effective_date is None:
            raise ValueError("dated 文档必须包含 effective_date")
        if self.validity_basis == ValidityBasis.UNDATED_ASSUMED_ACTIVE and self.effective_date is not None:
            raise ValueError("未标注生效日期的文档不能编造 effective_date")
        if self.expires_at is not None and self.effective_date is not None and self.expires_at < self.effective_date:
            raise ValueError("expires_at 不能早于 effective_date")
        if self.event_end is not None and self.event_start is not None and self.event_end < self.event_start:
            raise ValueError("event_end 不能早于 event_start")
        if self.event_end_at is not None and self.event_start_at is not None and self.event_end_at <= self.event_start_at:
            raise ValueError("event_end_at 必须晚于 event_start_at")
        return self


class Citation(ContractModel):
    ref_id: str = Field(min_length=1)  # 单次回复中的引用标记，例如 "1"
    source_id: str
    title: str
    version: str
    chunk: int = Field(ge=0)
    content_preview: str
    document_type: DocumentType
    effective_date: Optional[date] = None
    validity_basis: ValidityBasis = ValidityBasis.DATED
    section: Optional[str] = None
    page: Optional[int] = Field(default=None, ge=1)
    event_start: Optional[date] = None
    event_end: Optional[date] = None
    published_at: Optional[datetime] = None
    event_start_at: Optional[datetime] = None
    event_end_at: Optional[datetime] = None
    expected_restore_at: Optional[datetime] = None
    confirmed_restored_at: Optional[datetime] = None
    status_observed_at: Optional[datetime] = None
    source_file: Optional[str] = None


class GroundedClaim(ContractModel):
    text: str = Field(min_length=1)
    citation_refs: List[str] = Field(min_length=1)


class TicketSubmission(ContractModel):
    """提交结果与正式工单状态分离；排队不等于正式建单。"""

    submission_id: UUID
    kind: TicketKind
    state: SubmissionState
    ticket_id: Optional[str] = None
    priority: Priority
    reason_code: str = Field(min_length=1)
    retry_after_seconds: Optional[int] = Field(default=None, ge=1)
    failure_code: Optional[str] = None

    @model_validator(mode="after")
    def check_ticket_id(self) -> "TicketSubmission":
        if self.state == SubmissionState.CREATED and not self.ticket_id:
            raise ValueError("created 状态必须包含正式 ticket_id")
        if self.state != SubmissionState.CREATED and self.ticket_id:
            raise ValueError("queued/failed 状态不能包含正式 ticket_id")
        if self.state == SubmissionState.FAILED and not self.failure_code:
            raise ValueError("failed 状态必须包含 failure_code")
        return self


class RepairTicket(ContractModel):
    ticket_id: str
    submission_id: UUID  # 创建动作的幂等键，不能用 trace_id 代替
    trace_id: str
    conv_id: str
    user_id: str  # 客户端标识；不能单独作为查询工单的授权凭据
    fault_category: str
    description: str
    location: Optional[str] = None  # 紧急情况可先建单，再补充位置
    contact: Optional[str] = None
    priority: Priority
    priority_reason_code: str
    priority_reason: Optional[str] = None
    priority_rule_set: Optional[str] = None
    status: RepairStatus
    created_at: datetime
    updated_at: datetime
    citation_source_ids: List[str] = Field(default_factory=list)


class HumanHandoffTicket(ContractModel):
    ticket_id: str
    submission_id: UUID
    trace_id: str
    conv_id: str
    user_id: str
    reason_code: str
    summary: str
    priority: Priority
    priority_reason_code: str
    priority_reason: Optional[str] = None
    priority_rule_set: Optional[str] = None
    status: HandoffStatus
    created_at: datetime
    updated_at: datetime
    citation_source_ids: List[str] = Field(default_factory=list)


class LiveHubChatRequest(ContractModel):
    message: str = Field(min_length=1, max_length=4000)
    user_id: str = "anonymous"
    conv_id: Optional[str] = None
    submission_id: UUID  # 每条用户消息由客户端生成；重试同一消息时复用
    history: List[RecentTurn] = Field(default_factory=list, max_length=6)


class LiveHubChatResponse(ContractModel):
    trace_id: str
    conv_id: str
    response: str
    request_type: RequestType
    agent_type: AgentType
    citations: List[Citation] = Field(default_factory=list)
    grounded_claims: List[GroundedClaim] = Field(default_factory=list)
    priority_decision: Optional[PriorityDecision] = None
    next_action: Optional[AgentAction] = None
    handoff_reason_code: Optional[str] = None
    ticket_submission: Optional[TicketSubmission] = None
    needs_clarification: bool = False
    missing_fields: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_citation_refs(self) -> "LiveHubChatResponse":
        available = {citation.ref_id for citation in self.citations}
        if len(available) != len(self.citations):
            raise ValueError("citations.ref_id 在单次回复中必须唯一")
        for claim in self.grounded_claims:
            if not set(claim.citation_refs) <= available:
                raise ValueError("grounded_claims 引用了不存在的出处")
        return self


class RepairStatusUpdate(ContractModel):
    status: RepairStatus


class HandoffStatusUpdate(ContractModel):
    status: HandoffStatus
