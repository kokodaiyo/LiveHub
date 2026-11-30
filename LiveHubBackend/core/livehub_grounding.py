"""LiveHub 的可核查出处：只把当前原稿中的原文片段作为业务结论。"""

import re
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Sequence, Tuple
from zoneinfo import ZoneInfo

from core.livehub_contracts import Citation, GroundedClaim, KnowledgeDocument


def _sentences(content: str) -> List[str]:
    return [part.strip() for part in re.split(r"[。\n]+", content) if part.strip()]


def is_payment_timing_query(query: str) -> bool:
    return any(term in query for term in (
        "开始缴费", "开始交费", "缴费了吗", "交费了吗", "可以缴费", "能缴费",
        "缴费时间", "缴费期限", "缴费周期", "缴费截止", "什么时候缴", "什么时候交",
        "截止日期", "到期日",
    ))


def _relevance(query: str, sentence: str, document_type: str) -> int:
    """只用于挑选原文，不用于改写或推断原文含义。"""
    query = query.lower()
    sentence = sentence.lower()
    if "公告" in query and any(term in query for term in ("在哪里", "在哪", "哪里", "怎么查看")):
        if not any(term in sentence for term in ("公告栏", "查看", "发布渠道", "网站", "公示位置")):
            return 0
    payment_timing = is_payment_timing_query(query)
    if payment_timing:
        if not any(term in sentence for term in (
            "缴费期限", "缴费周期", "缴费截止", "交费期限", "正式截止", "缴费最后一天", "缴费渠道",
        )):
            return 0
    if "减免" in query and "减免" not in sentence:
        return 0
    score = sum(1 for index in range(len(query) - 1) if query[index:index + 2] in sentence)
    if "物业费" in query and "物业费" in sentence:
        score += 5
    groups = (
        (("物业费", "收费标准", "多少钱", "每平米"), ("收费标准", "元/平方米")),
        (("车位", "停车"), ("车位", "元/月")),
        (("充电", "电费"), ("充电", "元/度")),
        (("电话", "联系", "报修热线"), ("电话", "客服", "热线")),
        (("维修", "报修", "急修", "抢修"), ("维修", "急修", "抢修", "接待")),
        (("停电", "停水", "电梯停"), ("停电", "停水", "停梯", "停电时间")),
    )
    for query_terms, source_terms in groups:
        if any(term in query for term in query_terms) and any(term in sentence for term in source_terms):
            score += 5
    if any(term in query for term in ("物业费", "收费标准", "每平米")) and "收费标准" in sentence and "元/平方米" in sentence:
        score += 20
    if any(term in query for term in ("报修电话", "物业电话", "客服电话", "联系物业")):
        if "阳光花园客服" in sentence or "物业服务中心电话" in sentence:
            score += 20
        elif any(term in sentence for term in ("业委会", "居委会", "派出所", "投诉电话", "供暖公司")):
            score -= 10
    if document_type == "notice" and "2026" in sentence and any(term in query for term in ("停电", "停水")):
        score += 20
    if document_type == "notice" and payment_timing and "正式截止" in sentence and any(
        term in sentence for term in ("物业费", "物业服务费", "缴费")
    ):
        score += 20
    return score


def ground_livehub_hits(
    query: str,
    hits: Sequence[Dict[str, Any]],
    documents: Sequence[Dict[str, Any]],
    knowledge_base: Any,
    as_of: date | datetime,
    max_claims: int = 3,
) -> Tuple[str, List[Citation], List[GroundedClaim]]:
    """逐条核对集合、manifest 与原稿。输出的结论只能是原文摘录。"""
    active = {doc.source_id: doc for doc in (KnowledgeDocument.model_validate(raw) for raw in documents)}
    candidates = []
    for hit in hits:
        if not isinstance(hit, dict) or hit.get("fallback") or not knowledge_base.verify_managed_hit(hit, as_of):
            continue
        doc = active.get(hit["source_id"])
        if not doc or hit.get("version") != doc.version or (hit.get("source_file") or "") != (doc.source_file or ""):
            continue
        if any(word in query for word in ("通知", "公告")) and doc.document_type.value != "notice":
            continue
        if doc.document_type.value == "notice":
            if any(word in query for word in ("电梯", "停梯")) and not any(word in doc.title for word in ("电梯", "停梯")):
                continue
            if "停水" in query and not any(word in doc.title for word in ("停水", "供水")):
                continue
        if hit.get("document_type") != doc.document_type.value:
            continue
        if hit.get("validity_basis") != doc.validity_basis.value:
            continue
        if hit.get("effective_date") != (doc.effective_date.isoformat() if doc.effective_date else ""):
            continue
        if hit.get("expires_at") != (doc.expires_at.isoformat() if doc.expires_at else ""):
            continue
        if hit.get("event_start") != (doc.event_start.isoformat() if doc.event_start else ""):
            continue
        if hit.get("event_end") != (doc.event_end.isoformat() if doc.event_end else ""):
            continue
        if hit.get("published_at", "") != (doc.published_at.isoformat() if doc.published_at else ""):
            continue
        if hit.get("event_start_at", "") != (doc.event_start_at.isoformat() if doc.event_start_at else ""):
            continue
        if hit.get("event_end_at", "") != (doc.event_end_at.isoformat() if doc.event_end_at else ""):
            continue
        if hit.get("confirmed_restored_at", "") != (doc.confirmed_restored_at.isoformat() if doc.confirmed_restored_at else ""):
            continue
        chunks = knowledge_base._chunk_text(doc.content, chunk_size=500)
        chunk = hit.get("chunk")
        if not isinstance(chunk, int) or chunk >= len(chunks) or chunks[chunk] != hit.get("content"):
            continue
        for sentence in _sentences(chunks[chunk]):
            score = _relevance(query, sentence, doc.document_type.value)
            if doc.confirmed_restored_at and "停水" in query and "恢复供水" in sentence:
                score += 10
            if score >= 3:
                candidates.append((score, hit, doc, sentence))

    candidates.sort(key=lambda item: item[0], reverse=True)
    if any(word in query for word in ("现在", "目前", "当前")) and not re.search(r"20\d{2}年\d{1,2}月\d{1,2}日", query):
        recent_notices = [item[2] for item in candidates if item[2].document_type.value == "notice"]
        if recent_notices:
            latest = max(recent_notices, key=lambda doc: doc.published_at or datetime.min.replace(tzinfo=ZoneInfo("Asia/Shanghai")))
            candidates = [item for item in candidates if item[2].document_type.value != "notice" or item[2].source_id == latest.source_id]
    if candidates:
        best_score = candidates[0][0]
        candidates = [item for item in candidates if item[0] >= max(1, best_score - 5)]
    citations: List[Citation] = []
    claims: List[GroundedClaim] = []
    seen_sentences = set()
    for _, hit, doc, sentence in candidates:
        if sentence in seen_sentences:
            continue
        seen_sentences.add(sentence)
        ref_id = str(len(citations) + 1)
        citations.append(Citation(
            ref_id=ref_id,
            source_id=doc.source_id,
            title=doc.title,
            version=doc.version,
            chunk=hit["chunk"],
            content_preview=sentence,
            document_type=doc.document_type,
            effective_date=doc.effective_date,
            validity_basis=doc.validity_basis,
            section=doc.section,
            page=doc.page,
            event_start=doc.event_start,
            event_end=doc.event_end,
            published_at=doc.published_at,
            event_start_at=doc.event_start_at,
            event_end_at=doc.event_end_at,
            expected_restore_at=doc.expected_restore_at,
            confirmed_restored_at=doc.confirmed_restored_at,
            status_observed_at=doc.status_observed_at,
            source_file=doc.source_file,
        ))
        claims.append(GroundedClaim(text=sentence, citation_refs=[ref_id]))
        if len(claims) >= max_claims:
            break

    if not claims:
        return "未找到足以核实这项问题的本小区现行资料，请通过已公布的物业渠道确认。", [], []

    zone = ZoneInfo("Asia/Shanghai")
    instant = as_of if isinstance(as_of, datetime) else datetime.combine(as_of, time.min, tzinfo=zone)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=zone)
    instant = instant.astimezone(zone)
    lines = []
    for claim, citation in zip(claims, citations):
        if citation.document_type.value == "notice" and citation.confirmed_restored_at and instant >= citation.confirmed_restored_at:
            prefix = f"恢复公告（截至 {citation.confirmed_restored_at.isoformat()} 已确认恢复供水；后续状态以最新公告为准）"
        elif citation.document_type.value == "notice" and "截止" in citation.title and citation.event_end_at and instant >= citation.event_end_at:
            prefix = f"历史缴费公告（截止时间为 {citation.event_end_at.isoformat()}；当前规则请核对后续公告）"
        elif citation.document_type.value == "notice" and citation.event_end_at and instant >= citation.event_end_at:
            prefix = f"历史公告（公告安排的时段截至 {citation.event_end_at.isoformat()}，不能据此确认当前状态）"
        elif citation.document_type.value == "notice" and citation.event_end and citation.event_end < instant.date():
            prefix = f"历史公告（所述事件截至 {citation.event_end.isoformat()}，不能据此确认当前状态）"
        elif citation.document_type.value == "notice" and citation.event_start_at and instant < citation.event_start_at:
            end_text = f"，至 {citation.event_end_at.isoformat()}" if citation.event_end_at else ""
            prefix = f"计划公告（事件安排从 {citation.event_start_at.isoformat()} 开始{end_text}，尚未发生）"
        elif citation.document_type.value == "notice" and citation.status_observed_at and instant - citation.status_observed_at > timedelta(hours=6):
            prefix = f"截至 {citation.status_observed_at.isoformat()} 的公告（当前实际状态缺少后续确认；预计恢复时间不是实际恢复证明）"
        elif citation.document_type.value == "notice" and citation.event_start_at:
            prefix = "公告安排的事件时段（实际现场状态仍以最新通知为准）"
        else:
            prefix = "公示原文"
        lines.append(f"{prefix}：{claim.text} [{citation.ref_id}]")
    return "\n".join(lines), citations, claims
