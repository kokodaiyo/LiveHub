"""从受版本管理的 LiveHub 原稿目录读取并验证知识文档。"""

import json
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from core.livehub_contracts import KnowledgeDocument


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    document_type: str
    version: str = Field(min_length=1)
    status: Literal["active", "retired"]
    validity_basis: str = "dated"
    effective_date: Optional[str] = None
    expires_at: Optional[str] = None
    applicable_scope: Optional[str] = None
    section: Optional[str] = None
    page: Optional[int] = None
    event_start: Optional[str] = None
    event_end: Optional[str] = None


def load_knowledge_sources(manifest_path: Path) -> List[Dict[str, Any]]:
    """校验整个 manifest；仅返回 active 文档，避免部分导入。"""
    manifest_path = Path(manifest_path).resolve()
    root = manifest_path.parent
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("知识目录 manifest 必须是 JSON 数组")

    documents: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(entries, start=1):
        entry = ManifestEntry.model_validate(raw)
        if entry.source_id in seen:
            raise ValueError(f"第 {index} 条 source_id 重复：{entry.source_id}")
        seen.add(entry.source_id)
        path = (root / entry.file).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() not in {".md", ".txt"}:
            raise ValueError(f"第 {index} 条原稿路径不合法：{entry.file}")
        content = path.read_text(encoding="utf-8").strip()
        doc = KnowledgeDocument.model_validate({
            **entry.model_dump(exclude={"file", "status"}),
            "content": content,
            "source_file": entry.file,
        })
        if entry.status == "active":
            documents.append(doc.model_dump(mode="json"))
    return documents
