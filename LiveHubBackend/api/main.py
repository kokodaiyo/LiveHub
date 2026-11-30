"""
LiveHub 智能客服系统 — FastAPI 入口

启动时打印小熊饼干图案。
所有核心组件在 lifespan 中初始化，通过环境变量配置。
"""
import asyncio
import logging
import os
import pathlib
import re
import secrets
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Awaitable, Dict, List, Optional, TypeVar
from uuid import UUID
from zoneinfo import ZoneInfo


_ROOT = str(pathlib.Path(__file__).parent.parent.resolve())
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import uvicorn
from agents.agent_orchestrator import AgentAdvice, QUESTION_TEXT, QuestionCode
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request as FastAPIRequest, Response, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from core.llm_config import get_llm_config
from core.livehub_contracts import AgentAction, AgentType, GroundedClaim, LiveHubIntentResult, Priority, PriorityDecision, RecentTurn, RequestType, RiskFact, TicketSubmission
from core.livehub_tickets import SubmissionConflict, TicketStore
from core.livehub_grounding import ground_livehub_hits, is_payment_timing_query
from core.livehub_intent import scan_risk_facts
from core.livehub_priority import decide_repair_priority

load_dotenv()

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

BANNER = r"""
    ʕ•ᴥ•ʔ  ʕ•ᴥ•ʔ  ʕ•ᴥ•ʔ
   ╔══════════════════════╗
   ║   LiveHub  v2.0     ║
   ║   智能客服 AI 系统    ║
   ╚══════════════════════╝
    ʕ•ᴥ•ʔ  ʕ•ᴥ•ʔ  ʕ•ᴥ•ʔ
"""

# ── 全局组件（lifespan 中初始化）─────────────────────────────────────────────
_orchestrator = None
_memory       = None
_tool_manager = None
_monitor      = None
_evaluator    = None
_skill_manager = None
_handoff_store = None
_knowledge_base = None
_knowledge_profile = "livehub"
_livehub_documents: List[Dict[str, Any]] = []
_livehub_recognizer = None
_ticket_store = None
_ticket_worker = None
_backup_worker = None
_knowledge_worker = None
_knowledge_lock = asyncio.Lock()
_knowledge_status: Dict[str, Any] = {"errors": {}, "last_updated_at": None, "signature": None}
_StageResult = TypeVar("_StageResult")

HTTP_REQUESTS_TOTAL = Counter(
    "livehub_http_requests_total",
    "LiveHub HTTP 请求总数",
    ["method", "path", "status"],
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "livehub_http_request_duration_seconds",
    "LiveHub HTTP 请求耗时（秒）",
    ["method", "path", "status"],
)
CHAT_STAGE_DURATION_SECONDS = Histogram(
    "livehub_chat_stage_duration_seconds",
    "LiveHub 对话各阶段耗时（秒）",
    ["stage", "outcome"],
)
CHAT_STAGE_FAILURES_TOTAL = Counter(
    "livehub_chat_stage_failures_total",
    "LiveHub 对话各阶段失败次数",
    ["stage"],
)
PROFILE_UPDATE_ATTEMPTS_TOTAL = Counter(
    "livehub_profile_update_attempts_total",
    "LiveHub 异步用户画像更新尝试次数",
    ["outcome"],
)
PROFILE_UPDATE_FAILURES_TOTAL = Counter(
    "livehub_profile_update_failures_total",
    "LiveHub 异步用户画像更新失败次数",
)
LIVEHUB_SUBMISSIONS_TOTAL = Counter("livehub_ticket_submissions_total", "LiveHub 工单提交结果", ["kind", "state"])
LIVEHUB_BACKFILLS_TOTAL = Counter("livehub_ticket_backfills_total", "LiveHub 工单补写成功数")

def _cors_allowed_origins() -> List[str]:
    """从环境变量读取允许访问 API 的前端来源。"""
    raw_origins = os.getenv("CORS_ALLOWED_ORIGINS", "*")
    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    return origins or ["*"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _knowledge_base, _knowledge_profile, _livehub_documents, _livehub_recognizer, _orchestrator, _skill_manager, _ticket_store, _ticket_worker, _backup_worker, _knowledge_worker, _knowledge_status

    from agents.agent_orchestrator import AgentOrchestrator
    from core.intent_recognizer import IntentRecognizer
    from core.skill_loader import SkillManager
    from mcp.knowledge_base import KnowledgeBase
    from mcp.auto_knowledge_sources import discover_sources
    from core.livehub_contracts import KnowledgeDocument

    if os.getenv("KNOWLEDGE_PROFILE", "livehub").strip().lower() != "livehub":
        raise ValueError("此项目仅支持 KNOWLEDGE_PROFILE=livehub")
    _knowledge_profile = "livehub"
    cfg = get_llm_config()
    _livehub_recognizer = IntentRecognizer(
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
        api_format=cfg["api_format"],
    )
    _skill_manager = SkillManager(
        root_dir=os.getenv("LIVEHUB_SKILLS_DIR", str(pathlib.Path(_ROOT) / "skills")),
        max_prompt_chars=int(os.getenv("LIVEHUB_SKILLS_MAX_PROMPT_CHARS", "5000")),
    )
    _skill_manager.load()
    _orchestrator = AgentOrchestrator(
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
        api_format=cfg["api_format"],
        skill_manager=_skill_manager,
    )
    _knowledge_base = KnowledgeBase(
        chroma_host=os.getenv("CHROMA_HOST", "chromadb"),
        chroma_port=int(os.getenv("CHROMA_PORT", "8000")),
        chroma_path=os.getenv("CHROMA_PERSIST_DIRECTORY", "/app/data/chroma"),
        collection_name="livehub_knowledge",
        load_defaults=False,
        require_validity=True,
        allow_local_fallback=False,
    )
    source_root = pathlib.Path(os.getenv("LIVEHUB_KNOWLEDGE_DIR", str(pathlib.Path(_ROOT) / "knowledge_sources")))
    community = os.getenv("LIVEHUB_COMMUNITY_NAME", "阳光花园")
    discovered, errors, signature = await asyncio.to_thread(discover_sources, source_root, community)
    _livehub_documents = []
    for raw in discovered:
        try:
            _livehub_documents.append(KnowledgeDocument.model_validate(raw).model_dump(mode="json"))
        except Exception as error:
            errors[raw["source_file"]] = str(error)
    count = _knowledge_base.sync_managed_documents(_livehub_documents)
    _knowledge_status = {
        "errors": errors, "last_updated_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        "signature": signature,
    }
    logger.info("LiveHub 已就绪: documents=%s chunks=%s", len(_livehub_documents), count)
    async def _knowledge_loop():
        global _livehub_documents, _knowledge_status
        pending_signature = None
        while True:
            await asyncio.sleep(10)
            try:
                discovered, errors, signature = await asyncio.to_thread(discover_sources, source_root, community)
                if signature == _knowledge_status["signature"]:
                    pending_signature = None
                    continue
                if pending_signature != signature:
                    pending_signature = signature
                    continue  # require two identical scans so uploads can finish
                pending_signature = None
                valid = []
                for raw in discovered:
                    try:
                        valid.append(KnowledgeDocument.model_validate(raw).model_dump(mode="json"))
                    except Exception as error:
                        errors[raw["source_file"]] = str(error)
                previous = {doc["source_file"]: doc for doc in _livehub_documents}
                for path in errors:
                    if path in previous:
                        valid.append(previous[path])  # malformed replacement keeps last good copy
                async with _knowledge_lock:
                    if [(doc["source_id"], doc["version"]) for doc in valid] != [
                        (doc["source_id"], doc["version"]) for doc in _livehub_documents
                    ]:
                        await asyncio.to_thread(_knowledge_base.sync_managed_documents, valid)
                    _livehub_documents = valid
                    _knowledge_status = {
                        "errors": errors, "last_updated_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                        "signature": signature,
                    }
                logger.info("知识热更新完成: documents=%s errors=%s", len(valid), len(errors))
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("知识热更新失败；继续使用上一版")
    _knowledge_worker = asyncio.create_task(_knowledge_loop())
    redis_client = None
    try:
        import redis
        redis_client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), socket_timeout=1)
        redis_client.ping()
    except Exception:
        logger.exception("Redis 备用队列启动时不可用")
    _ticket_store = TicketStore(os.getenv("LIVEHUB_TICKET_DB_PATH", "/app/data/handoffs/livehub.db"), redis_client)
    async def _flush_loop():
        while True:
            await asyncio.sleep(10)
            try:
                completed = await asyncio.to_thread(_ticket_store.flush_pending)
                if completed:
                    LIVEHUB_BACKFILLS_TOTAL.inc(completed)
            except Exception:
                logger.exception("工单补写任务失败")
    _ticket_worker = asyncio.create_task(_flush_loop())
    async def _backup_loop():
        while True:
            try:
                await asyncio.to_thread(_ticket_store.backup)
            except Exception:
                logger.exception("工单定期备份失败")
            await asyncio.sleep(6 * 3600)
    _backup_worker = asyncio.create_task(_backup_loop())
    try:
        yield
    finally:
        _ticket_worker.cancel()
        _backup_worker.cancel()
        _knowledge_worker.cancel()
        try:
            await _ticket_worker
        except asyncio.CancelledError:
            pass
        try:
            await _backup_worker
        except asyncio.CancelledError:
            pass
        try:
            await _knowledge_worker
        except asyncio.CancelledError:
            pass
    logger.info("LiveHub 已关闭")


# ── FastAPI ───────────────────────────────────────────────────────────────────
app = FastAPI(
    title="LiveHub 小区物业服务助手",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── 请求/响应模型 ─────────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message:     str = Field(min_length=1, max_length=4000)
    user_id:     str = "anonymous"
    conv_id:     Optional[str] = None
    history:     List[RecentTurn] = Field(default_factory=list, max_length=6)
    submission_id: UUID


class KnowledgeCitation(BaseModel):
    """本次回复实际使用的知识库来源摘要。"""
    source_id: str
    ref_id: Optional[str] = None
    title: str
    chunk: int
    score: float
    content_preview: str
    version: Optional[str] = None
    effective_date: Optional[str] = None
    scope: Optional[str] = None
    document_type: Optional[str] = None
    validity_basis: Optional[str] = None
    expires_at: Optional[str] = None
    event_start: Optional[str] = None
    event_end: Optional[str] = None
    published_at: Optional[str] = None
    event_start_at: Optional[str] = None
    event_end_at: Optional[str] = None
    expected_restore_at: Optional[str] = None
    confirmed_restored_at: Optional[str] = None
    status_observed_at: Optional[str] = None
    source_file: Optional[str] = None
    section: Optional[str] = None
    page: Optional[int] = None


class SkillUsage(BaseModel):
    """本次回复实际注入的业务 Skill 摘要。"""
    name: str
    version: str
    owner: str = ""
    matched_keywords: List[str] = []


class HandoffTicket(BaseModel):
    """LiveHub 内置人工工单，可持久化查询和更新处理状态。"""
    ticket_id: str
    trace_id: str = ""
    conv_id: str
    user_id: str
    agent_type: str
    status: str = "open"
    delivery: str = "internal_ticket_center"
    reason: str
    reason_label: str
    priority: str
    summary: str
    created_at: str
    updated_at: str
    citation_source_ids: List[str] = []


class HandoffTicketUpdate(BaseModel):
    status: str


class HandoffTicketList(BaseModel):
    items: List[HandoffTicket] = []


class ChatResponse(BaseModel):
    trace_id:    str
    conv_id:     str
    response:    str
    intent:      str
    agent_type:  str
    escalated:   bool
    latency_ms:  float
    knowledge_used: bool = False
    citations: List[KnowledgeCitation] = []
    grounded_claims: List[GroundedClaim] = []
    request_type: Optional[RequestType] = None
    risk_facts: List[RiskFact] = []
    priority_decision: Optional[PriorityDecision] = None
    next_action: Optional[AgentAction] = None
    handoff_reason_code: Optional[str] = None
    missing_fields: List[str] = []
    needs_clarification: bool = False
    skills_used: List[SkillUsage] = []
    handoff_ticket: Optional[HandoffTicket] = None
    ticket_submission: Optional[TicketSubmission] = None


# ── 路由 ──────────────────────────────────────────────────────────────────────
_TRACE_ID_PATTERN = re.compile(r"[^A-Za-z0-9._:-]+")


def _normalize_trace_id(value: Optional[str]) -> str:
    """规范客户端追踪标识；无有效值时生成新的请求级标识。"""
    normalized = _TRACE_ID_PATTERN.sub("", (value or "").strip())[:64]
    return normalized or f"trc-{uuid.uuid4().hex[:16]}"


@app.middleware("http")
async def trace_requests(request: FastAPIRequest, call_next):
    """为每个 HTTP 请求建立可回传、可检索的 trace ID。"""
    trace_id = _normalize_trace_id(request.headers.get("X-Trace-ID"))
    request.state.trace_id = trace_id
    started_at = time.monotonic()
    logger.info(f"[trace_id={trace_id}] HTTP 开始 method={request.method} path={request.url.path}")
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = (time.monotonic() - started_at) * 1000
        metric_path = _metric_path(request)
        HTTP_REQUESTS_TOTAL.labels(request.method, metric_path, "500").inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(request.method, metric_path, "500").observe(elapsed_ms / 1000)
        logger.exception(f"[trace_id={trace_id}] HTTP 异常 duration_ms={elapsed_ms:.1f}")
        raise
    response.headers["X-Trace-ID"] = trace_id
    elapsed_ms = (time.monotonic() - started_at) * 1000
    metric_path = _metric_path(request)
    status = str(response.status_code)
    HTTP_REQUESTS_TOTAL.labels(request.method, metric_path, status).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(request.method, metric_path, status).observe(elapsed_ms / 1000)
    logger.info(
        f"[trace_id={trace_id}] HTTP 完成 status={response.status_code} duration_ms={elapsed_ms:.1f}"
    )
    return response


def _metric_path(request: FastAPIRequest) -> str:
    """返回低基数指标路径，避免把动态 ID 写入 Prometheus 标签。"""
    route = request.scope.get("route")
    route_path = getattr(route, "path", None)
    if route_path:
        return str(route_path)
    return request.url.path


async def _run_chat_stage(
    stage: str,
    operation: Awaitable[_StageResult],
    trace_id: str,
) -> _StageResult:
    """记录对话阶段的耗时与失败指标，并保持原始异常语义。"""
    started_at = time.monotonic()
    try:
        result = await operation
    except asyncio.CancelledError:
        raise
    except Exception:
        elapsed_ms = (time.monotonic() - started_at) * 1000
        CHAT_STAGE_FAILURES_TOTAL.labels(stage).inc()
        CHAT_STAGE_DURATION_SECONDS.labels(stage, "failure").observe(elapsed_ms / 1000)
        logger.exception(
            f"[trace_id={trace_id}] 阶段失败 stage={stage} duration_ms={elapsed_ms:.1f}"
        )
        raise

    elapsed_ms = (time.monotonic() - started_at) * 1000
    CHAT_STAGE_DURATION_SECONDS.labels(stage, "success").observe(elapsed_ms / 1000)
    logger.info(
        f"[trace_id={trace_id}] 阶段完成 stage={stage} duration_ms={elapsed_ms:.1f}"
    )
    return result


async def _update_profile_safely(
    memory_manager: Any,
    user_id: str,
    conv_id: str,
    trace_id: str,
    *,
    attempts: int = 2,
    retry_delay_s: float = 0.2,
) -> bool:
    """在响应返回后更新画像；有限重试并把失败暴露为指标。"""
    for attempt in range(1, attempts + 1):
        try:
            await memory_manager.update_profile(user_id, conv_id)
            PROFILE_UPDATE_ATTEMPTS_TOTAL.labels("success").inc()
            logger.info(
                f"[trace_id={trace_id}] 用户画像更新完成 attempt={attempt}"
            )
            return True
        except asyncio.CancelledError:
            raise
        except Exception:
            PROFILE_UPDATE_ATTEMPTS_TOTAL.labels("failure").inc()
            PROFILE_UPDATE_FAILURES_TOTAL.inc()
            logger.exception(
                f"[trace_id={trace_id}] 用户画像更新失败 attempt={attempt}/{attempts}"
            )
            if attempt < attempts:
                await asyncio.sleep(retry_delay_s)
    return False


@app.get("/health")
async def health():
    if _knowledge_base is None or _livehub_recognizer is None or _orchestrator is None:
        raise HTTPException(503, "服务未就绪")
    return {"status": "ok", "knowledge_chunks": _knowledge_base.doc_count, "agents": _orchestrator.get_stats()}


@app.get("/skills", tags=["Skills"])
async def skills_summary():
    """查看当前已加载的 Skills，便于确认热加载结果和排查解析错误。"""
    if _skill_manager is None:
        raise HTTPException(503, "Skills 未初始化")
    return _skill_manager.summary()


@app.post("/skills/reload", tags=["Skills"])
async def reload_skills():
    """运行时重新扫描 Skill 目录，不需要重启服务。"""
    if _skill_manager is None:
        raise HTTPException(503, "Skills 未初始化")
    _skill_manager.reload()
    if _orchestrator is not None:
        _orchestrator.set_skill_manager(_skill_manager)
    return _skill_manager.summary()


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: FastAPIRequest):
    """先识别现场风险与请求类型，再构建有出处的保守回复。"""
    if _livehub_recognizer is None or _knowledge_base is None or _orchestrator is None:
        raise HTTPException(503, "LiveHub 服务未就绪")
    trace_id = request.state.trace_id
    conv_id = req.conv_id or str(uuid.uuid4())
    started_at = time.monotonic()
    recognition = await _run_chat_stage(
        "livehub_intent",
        _livehub_recognizer.recognize(req.message, [turn.model_dump() for turn in req.history[-6:]]),
        trace_id,
    )
    recognition = recognition.model_copy(update={"risk_facts": scan_risk_facts(req.message)})
    priority_decision = decide_repair_priority(req.message, recognition)
    if priority_decision is not None and recognition.request_type != RequestType.FAULT_REPORT:
        recognition = recognition.model_copy(update={"request_type": RequestType.FAULT_REPORT})
    advice = await _run_chat_stage(
        "agent", _orchestrator.run(req.message, recognition, priority_decision), trace_id
    )
    result = await _livehub_knowledge_chat(req.message, conv_id, trace_id, started_at, recognition, priority_decision, advice)
    if _ticket_store is None:
        raise HTTPException(503, "工单服务未就绪")
    should_repair = advice.action == AgentAction.REPAIR_INTAKE and priority_decision is not None
    urgent = bool(priority_decision and priority_decision.priority == Priority.P0)
    # 普通报修先收集位置与联系信息；紧急情况即使资料不全也记录。
    should_submit = (should_repair and (urgent or not advice.missing_fields)) or advice.action == AgentAction.HUMAN_HANDOFF
    if should_submit:
        kind = "repair" if should_repair else "human_handoff"
        location_match = re.search(r"(?:\d+|[一二三四五六七八九十]+)号楼|(?:\d+|[一二三四五六七八九十]+)栋|地库|地下车库|楼道|单元|门口|大厅|公共区域", req.message)
        contact_match = re.search(r"1[3-9]\d{9}|0\d{2,3}-?\d{7,8}", req.message)
        reason = advice.handoff_reason_code or "GENERAL_FAULT"
        payload = {
            "submission_id": str(req.submission_id), "kind": kind,
            "fingerprint": TicketStore.fingerprint(kind, req.message, req.user_id),
            "trace_id": trace_id, "conv_id": conv_id, "user_id": req.user_id,
            "description": req.message, "location": location_match.group() if location_match else None,
            "contact": contact_match.group() if contact_match else None,
            "fault_category": priority_decision.reason_code if should_repair else None,
            "reason_code": priority_decision.reason_code if should_repair else reason,
            "priority": priority_decision.priority.value if should_repair else "P2",
            "priority_reason_code": priority_decision.reason_code if should_repair else reason,
            "priority_reason": priority_decision.reason if should_repair else "需要工作人员核对",
            "priority_rule_set": priority_decision.rule_set if should_repair else None,
            "citation_source_ids": [c.source_id for c in result.citations],
        }
        try:
            submission = await asyncio.to_thread(_ticket_store.submit, payload)
        except SubmissionConflict as error:
            raise HTTPException(409, str(error)) from error
        result.ticket_submission = submission
        LIVEHUB_SUBMISSIONS_TOTAL.labels(kind, submission.state.value).inc()
        prefix = "报修工单" if should_repair else "人工处理工单"
        source_lines = [line for line in result.response.splitlines() if line.startswith("公示原文：")]
        if submission.state.value == "created":
            result.response = f"{prefix}已创建，工单号 {submission.ticket_id}。" + ("\n" + "\n".join(source_lines) if source_lines else "")
        elif submission.state.value == "queued":
            result.response = f"提交已进入备用队列，等待补写正式{prefix}；目前没有正式工单号。可联系物业工作人员并提供提交 ID 查询补写结果。"
        else:
            result.response = f"{prefix}提交失败，尚未创建工单。请通过物业已公布的联系渠道另行提交，并提供追踪号 {trace_id} 供排查。"
        if submission.state.value != "created" and source_lines:
            result.response += "\n" + "\n".join(source_lines)
        if should_repair and urgent:
            if priority_decision.reason_code == "PERSON_TRAPPED":
                result.response += "\n你描述自己被困在电梯内，请立即使用电梯内紧急呼叫装置，并通过公示的物业 24 小时客服求助；不要强行开门。提交工单不表示已通知或已派工。"
            else:
                result.response += "\n现场涉及紧急风险，请远离危险区域并立即通过公示的物业紧急联系渠道求助。提交工单不表示已通知或已派工。"
            if advice.missing_fields:
                result.response += "\n如方便，请补充所在楼栋、具体电梯位置和联系电话；不要因此延误紧急求助。"
        if not should_repair and reason in ("BILLING_DISPUTE", "BILLING_RECORD_REVIEW"):
            result.response += "\n当前不能核实某户实际应缴、已缴或欠缴金额；工单不表示费用已调整。"
    elif should_repair:
        result.response = "报修信息尚不完整，未创建工单。\n" + " ".join(
            QUESTION_TEXT[QuestionCode.LOCATION if field == "location" else QuestionCode.CONTACT]
            for field in advice.missing_fields
        )
    return result


def _require_staff(request: FastAPIRequest):
    configured = os.getenv("LIVEHUB_ADMIN_TOKEN", "")
    if not configured:
        raise HTTPException(503, "管理访问密钥未配置")
    supplied = request.headers.get("X-LiveHub-Admin-Key", "")
    if not secrets.compare_digest(configured, supplied):
        raise HTTPException(403, "无权访问工单")
    if _ticket_store is None:
        raise HTTPException(503, "工单服务未就绪")


@app.get("/ticket-submissions/{submission_id}", tags=["工单"])
async def get_submission(submission_id: UUID, request: FastAPIRequest):
    _require_staff(request)
    item = await asyncio.to_thread(_ticket_store.submission, str(submission_id))
    if item is None:
        raise HTTPException(404, "提交记录不存在")
    return item


@app.get("/repair-tickets/{ticket_id}", tags=["工单"])
async def get_repair(ticket_id: str, request: FastAPIRequest):
    _require_staff(request)
    item = await asyncio.to_thread(_ticket_store.get, "repair", ticket_id)
    if item is None:
        raise HTTPException(404, "工单不存在")
    return item


@app.patch("/repair-tickets/{ticket_id}/status", tags=["工单"])
async def update_repair(ticket_id: str, body: Dict[str, str], request: FastAPIRequest):
    _require_staff(request)
    try:
        item = await asyncio.to_thread(_ticket_store.update, "repair", ticket_id, body.get("status", ""))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if item is None:
        raise HTTPException(404, "工单不存在")
    return item


async def _livehub_knowledge_chat(
    message: str, conv_id: str, trace_id: str, started_at: float,
    recognition: LiveHubIntentResult,
    priority_decision: Optional[PriorityDecision] = None,
    advice: Optional[AgentAdvice] = None,
) -> ChatResponse:
    """知识改造阶段的保守回答；工单动作待受控流程接入。"""
    hits: List[Dict[str, Any]] = []
    retrieval_failed = False
    agent_type = advice.agent_type if advice else AgentType.GENERAL
    knowledge_query = (
        f"报修电话 {os.getenv('LIVEHUB_COMMUNITY_NAME', '阳光花园')}物业客服 24小时服务"
        if recognition.request_type == RequestType.FAULT_REPORT or recognition.needs_clarification
        else message
    )
    search_needed = (
        recognition.request_type != RequestType.TICKET_STATUS
        and (not advice or advice.action != AgentAction.HUMAN_HANDOFF)
        and _should_use_knowledge(message)
    )
    async with _knowledge_lock:
        as_of = datetime.now(ZoneInfo("Asia/Shanghai"))
        if _knowledge_base is not None and search_needed:
            try:
                result_limit = 10 if agent_type == AgentType.BILLING and is_payment_timing_query(knowledge_query) else 5
                hits = await asyncio.to_thread(_knowledge_base.search, knowledge_query, result_limit)
                if agent_type == AgentType.BILLING:
                    hits = [
                        hit for hit in hits
                        if hit.get("document_type") == "fee_rule"
                        or (
                            hit.get("document_type") == "notice"
                            and any(term in hit.get("title", "") for term in ("物业费", "缴费", "收费", "车位费"))
                        )
                    ]
            except Exception:
                retrieval_failed = True
                logger.exception("[trace_id=%s] LiveHub 检索失败", trace_id)
        response, verified_citations, claims = await asyncio.to_thread(
            ground_livehub_hits, knowledge_query, hits, _livehub_documents, _knowledge_base, as_of
        ) if _knowledge_base is not None else (
            "本小区资料暂时无法核实，请稍后重试。", [], []
        )
    if retrieval_failed:
        response = "本小区知识检索暂时失败，无法核实这项问题，请稍后重试。"
    if recognition.request_type == RequestType.TICKET_STATUS:
        response, verified_citations, claims = "工单详情和状态由受保护的工作人员接口查询；此聊天请求未验证查询权限，不能核实工单处理状态。", [], []
    if advice and advice.action == AgentAction.HUMAN_HANDOFF:
        response = (
            "这个问题需要人工核对具体账单或收费争议；当前不能查询某户实际金额，且尚未提交人工处理单。"
            if advice.handoff_reason_code in ("BILLING_DISPUTE", "BILLING_RECORD_REVIEW")
            else "这项诉求建议人工处理；当前尚未提交人工处理单。"
        )
        verified_citations, claims = [], []
    # 此阶段不建单，不能沿用旧 SaaS 升级流程或声称已受理。
    if recognition.request_type == RequestType.FAULT_REPORT:
        if priority_decision is not None and priority_decision.priority == Priority.P0:
            response = "描述中涉及可能的人身或电气风险，请远离危险区域并立即通过物业已公布的紧急联系渠道求助。\n" + response
        response += "\n此入口尚未提交工单；如需报修或核对实际账单，请通过物业已公布的渠道联系。"
    elif not advice and any(word in message for word in ("收费争议", "账单核对", "多收", "欠费", "已缴")):
        response += "\n当前不能核实某户的实际账单；此入口尚未提交人工处理单。"
    if recognition.needs_clarification:
        response += "\n如果正在发生，请立即联系公示的物业客服；" + QUESTION_TEXT[QuestionCode.RISK_STATUS]
    elif advice and advice.action == AgentAction.REPAIR_INTAKE and advice.missing_fields:
        response += "\n" + " ".join(
            QUESTION_TEXT[QuestionCode.LOCATION if field == "location" else QuestionCode.CONTACT]
            for field in advice.missing_fields
        )
    elif advice and advice.action == AgentAction.CLARIFY and advice.question_code in QUESTION_TEXT:
        response += "\n" + QUESTION_TEXT[advice.question_code]
    citations = [KnowledgeCitation(
        ref_id=entry.ref_id,
        source_id=entry.source_id,
        title=entry.title,
        chunk=entry.chunk,
        score=0.0,
        content_preview=entry.content_preview,
        version=entry.version,
        effective_date=entry.effective_date.isoformat() if entry.effective_date else None,
        scope=None,
        document_type=entry.document_type.value,
        validity_basis=entry.validity_basis.value,
        event_start=entry.event_start.isoformat() if entry.event_start else None,
        event_end=entry.event_end.isoformat() if entry.event_end else None,
        published_at=entry.published_at.isoformat() if entry.published_at else None,
        event_start_at=entry.event_start_at.isoformat() if entry.event_start_at else None,
        event_end_at=entry.event_end_at.isoformat() if entry.event_end_at else None,
        expected_restore_at=entry.expected_restore_at.isoformat() if entry.expected_restore_at else None,
        confirmed_restored_at=entry.confirmed_restored_at.isoformat() if entry.confirmed_restored_at else None,
        status_observed_at=entry.status_observed_at.isoformat() if entry.status_observed_at else None,
        source_file=entry.source_file,
        section=entry.section,
        page=entry.page,
    ) for entry in verified_citations]
    return ChatResponse(
        trace_id=trace_id,
        conv_id=conv_id,
        response=response,
        intent=recognition.request_type.value,
        agent_type=agent_type.value,
        escalated=False,
        latency_ms=round((time.monotonic() - started_at) * 1000, 1),
        knowledge_used=bool(claims),
        citations=citations,
        grounded_claims=claims,
        request_type=recognition.request_type,
        risk_facts=recognition.risk_facts,
        priority_decision=priority_decision,
        needs_clarification=recognition.needs_clarification or bool(advice and (
            advice.missing_fields or advice.action == AgentAction.CLARIFY
        )),
        missing_fields=advice.missing_fields if advice else [],
        next_action=advice.action if advice else None,
        handoff_reason_code=advice.handoff_reason_code if advice else None,
        skills_used=[SkillUsage(**usage) for usage in advice.skills_used] if advice else [],
    )


@app.get("/handoffs", tags=["工单"])
async def list_handoffs(request: FastAPIRequest, status: Optional[str] = None, limit: int = 50):
    _require_staff(request)
    return {"items": await asyncio.to_thread(_ticket_store.list, "human_handoff", status, limit)}


@app.get("/handoffs/{ticket_id}", tags=["工单"])
async def get_handoff(ticket_id: str, request: FastAPIRequest):
    _require_staff(request)
    item = await asyncio.to_thread(_ticket_store.get, "human_handoff", ticket_id)
    if item is None:
        raise HTTPException(404, "工单不存在")
    return item


@app.patch("/handoffs/{ticket_id}", tags=["工单"])
async def update_handoff(ticket_id: str, req: HandoffTicketUpdate, request: FastAPIRequest):
    _require_staff(request)
    try:
        ticket = await asyncio.to_thread(_ticket_store.update, "human_handoff", ticket_id, req.status)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if ticket is None:
        raise HTTPException(404, "工单不存在")
    return ticket


def _should_use_knowledge(message: str) -> bool:
    """跳过纯寒暄；本小区业务问题进入同一条知识检索链路。"""
    msg = (message or "").strip().lower()
    if not msg:
        return False
    greetings = {"你好", "您好", "嗨", "hi", "hello", "hey", "早上好", "晚上好"}
    if msg in greetings:
        return False
    business_keywords = [
        "物业费", "收费", "缴费", "账单", "车位", "停车", "充电", "报修",
        "维修", "漏水", "电梯", "停水", "停电", "门禁", "照明",
        "公告", "设备", "说明书", "客服", "服务时间",
    ]
    return len(msg) >= 4 or any(kw in msg for kw in business_keywords)


@app.get("/monitor")
async def monitor_summary():
    if _orchestrator is None or _knowledge_base is None:
        raise HTTPException(503, "服务未就绪")
    return {"agent_stats": _orchestrator.get_stats(), "tool_stats": {}, "active_alerts": [], "recent_alerts": [], "suggestions": [], "knowledge_chunks": _knowledge_base.doc_count}


@app.get("/metrics")
async def prometheus_metrics():
    """Prometheus 指标入口。"""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/search")
async def search(query: str, top_k: int = 5):
    if _knowledge_base is None:
        raise HTTPException(503, "知识库未就绪")
    try:
        async with _knowledge_lock:
            limit = max(1, min(top_k, 10))
            # A failed sync may leave new chunks in Chroma. Only the last fully
            # published source versions may leave the public search endpoint.
            hits = await asyncio.to_thread(_knowledge_base.search, query, max(limit, _knowledge_base.doc_count))
            published = {(doc["source_id"], doc["version"]) for doc in _livehub_documents}
            now = datetime.now(ZoneInfo("Asia/Shanghai"))
            hits = [
                hit for hit in hits
                if (hit.get("source_id"), hit.get("version")) in published
                and _knowledge_base.verify_managed_hit(hit, now)
            ][:limit]
    except Exception:
        logger.exception("LiveHub 检索失败")
        raise HTTPException(503, "知识检索暂时失败")
    return {"query": query, "results": hits, "reranked": False}


@app.post("/knowledge/add", tags=["知识库"])
async def add_knowledge():
    raise HTTPException(409, "请将已核对的原稿放入 knowledge_sources/，系统会自动校验并同步")


@app.post("/knowledge/upload", tags=["知识库"])
async def upload_knowledge():
    raise HTTPException(409, "请将已核对的原稿放入 knowledge_sources/，系统会自动校验并同步")


@app.get("/knowledge/stats", tags=["知识库"])
async def knowledge_stats():
    if _knowledge_base is None:
        raise HTTPException(503, "知识库未就绪")
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    async with _knowledge_lock:
        published = sum(
            (not doc.get("published_at") or datetime.fromisoformat(doc["published_at"]) <= now)
            and (not doc.get("effective_date") or doc["effective_date"] <= now.date().isoformat())
            and (not doc.get("expires_at") or doc["expires_at"] > now.date().isoformat())
            for doc in _livehub_documents
        )
        return {
            "document_count": published,
            "scheduled_count": len(_livehub_documents) - published,
            "total_chunks": _knowledge_base.doc_count,
            "last_updated_at": _knowledge_status["last_updated_at"],
            "errors": _knowledge_status["errors"],
        }
