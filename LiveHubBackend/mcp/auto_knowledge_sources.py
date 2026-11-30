"""Discover approved community documents without an operator-maintained manifest."""

from __future__ import annotations

import hashlib
import io
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

SHANGHAI = "Asia/Shanghai"
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_CHARS = 200_000
DATE_RE = re.compile(r"(20\d{2})[年/.-](\d{1,2})[月/.-](\d{1,2})日?")
TIME_RE = re.compile(r"(\d{1,2})[:：](\d{2})")
DOC_NUMBER_RE = re.compile(r"(?:公告|公示|文档)编号\s*[:：]\s*([A-Za-z0-9-]+)")
_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _iso_local(value: datetime | None) -> str | None:
    return value.replace(tzinfo=ZoneInfo(SHANGHAI)).isoformat() if value else None


def _plain_line(line: str) -> str:
    return re.sub(r"[#*]", "", line).strip()


def _dated_times(text: str) -> list[datetime]:
    """Read dates and their immediately following times, including Chinese weekdays."""
    clean = _plain_line(text)
    dates = list(DATE_RE.finditer(clean))
    values: list[datetime] = []
    for index, match in enumerate(dates):
        following = clean[match.end(): dates[index + 1].start() if index + 1 < len(dates) else len(clean)]
        following = re.sub(r"^\s*[（(][^）)]*[）)]", "", following)
        time_match = TIME_RE.search(following[:20])
        hour, minute = (int(time_match[1]), int(time_match[2])) if time_match else (0, 0)
        if hour > 24 or minute > 59 or (hour == 24 and minute):
            raise ValueError("时间超出范围")
        value = datetime(int(match[1]), int(match[2]), int(match[3]))
        values.append(value + timedelta(days=1) if hour == 24 else value.replace(hour=hour, minute=minute))
    return values


def _field(lines: list[str], *names: str) -> str | None:
    for line in lines:
        clean = _plain_line(line)
        if any(clean.startswith(name + "：") or clean.startswith(name + ":") for name in names):
            return re.split(r"[:：]", clean, maxsplit=1)[1].strip()
    return None


def _docx_text(data: bytes) -> str:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_FILE_BYTES * 3:
                raise ValueError("Word 解压后过大")
            root = ElementTree.fromstring(archive.read("word/document.xml"))
    except (BadZipFile, KeyError, ElementTree.ParseError) as error:
        raise ValueError("无法解析 Word 正文") from error
    lines = []
    for paragraph in root.iter(_WORD_NS + "p"):
        text = "".join(node.text or "" for node in paragraph.iter(_WORD_NS + "t")).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def _read_document(path: Path) -> str:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("文件超过 10 MB")
    data = path.read_bytes()
    if path.suffix.lower() == ".docx":
        content = _docx_text(data)
    else:
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError("文本文件必须为 UTF-8") from error
    content = content.strip()
    if not content or len(content) > MAX_EXTRACTED_CHARS:
        raise ValueError("正文为空或过长")
    return content


def _classify(title: str, filename: str) -> str:
    if filename.lower().startswith("notice_") or any(word in title for word in ("通知", "公告")):
        return "notice"
    if any(word in title for word in ("收费", "价目表", "费用标准")):
        return "fee_rule"
    if "手册" in title or "说明书" in title:
        return "equipment_manual"
    if any(word in title for word in ("服务", "指引", "报修", "投诉")):
        return "service_guide"
    raise ValueError("无法判断文档类型；请在标题中写明通知、收费、手册或服务")


def _notice_times(lines: list[str]) -> tuple[datetime, datetime | None, datetime | None]:
    event_line = next(
        (line for line in lines if DATE_RE.search(line) and (
            "停水时间" in line or "停梯时间" in line or "停电时间" in line or
            re.match(r"^自\s*20\d{2}年", _plain_line(line))
        )),
        None,
    )
    if event_line is None:
        raise ValueError("公告缺少可解析的事件开始时间")
    values = _dated_times(event_line)
    if not values:
        raise ValueError("公告缺少可解析的事件日期")
    end = values[1] if len(values) > 1 and any(word in _plain_line(event_line) for word in ("至", "到")) else None
    if end is None and len(values) == 1:
        clean = _plain_line(event_line)
        time_matches = list(TIME_RE.finditer(clean))
        if len(time_matches) > 1 and re.search(r"[—–-]|\b至\b|到", clean) and "截至目前" not in clean:
            hour, minute = int(time_matches[1][1]), int(time_matches[1][2])
            end = values[0].replace(hour=hour, minute=minute)
            if end <= values[0]:
                end += timedelta(days=1)
    expected = None
    for line in lines:
        if "预计恢复" in line:
            estimates = _dated_times(line)
            if estimates:
                expected = estimates[0]
            else:
                clock = TIME_RE.search(_plain_line(line))
                if clock:
                    expected = values[0].replace(hour=int(clock[1]), minute=int(clock[2]))
            if expected is not None:
                break
    return values[0], end, expected


def _deadline_time(lines: list[str]) -> datetime:
    """Find an explicit deadline in a dated notice; 24:00 means next midnight."""
    for line in lines:
        if "截止" not in line or not DATE_RE.search(line):
            continue
        values = _dated_times(line)
        if values and TIME_RE.search(line):
            return values[0]
    raise ValueError("截止公告缺少带日期和时间的截止期限")


def parse_source(path: Path, root: Path, community: str = "阳光花园") -> dict[str, Any]:
    content = _read_document(path)
    lines = [line for line in content.splitlines() if line.strip()]
    title = _plain_line(lines[0])
    if community not in content:
        raise ValueError(f"文档未注明当前小区“{community}”")
    kind = _classify(title, path.name)
    relative_path = path.relative_to(root).as_posix()
    number = DOC_NUMBER_RE.search(re.sub(r"[*]", "", content))
    source_id = number[1] if number else "LH-AUTO-" + hashlib.sha256(relative_path.encode()).hexdigest()[:16]
    version = "sha256-" + hashlib.sha256(content.encode()).hexdigest()[:16]
    effective = _field(lines, "生效日期", "执行起始日期")
    effective_date = _dated_times(effective)[0].date().isoformat() if effective and _dated_times(effective) else None
    published_at = None
    event_start = event_end = expected_restore = status_observed = confirmed_restored = None
    if kind == "notice":
        published = _field(lines, "发布日期")
        published_values = _dated_times(published or "")
        if not published_values:
            raise ValueError("公告缺少发布日期")
        published_at = _iso_local(published_values[0])
        effective_date = published_values[0].date().isoformat()
        restoration = next(
            (line for line in lines if DATE_RE.search(line) and
             any(label in line for label in ("实际恢复供水时间", "确认恢复供水时间")) and "预计" not in line),
            None,
        )
        if restoration and any(word in content for word in ("已恢复供水", "供水已恢复", "恢复供水通知")):
            confirmed_restored = _dated_times(restoration)[0]
            if confirmed_restored > published_values[0]:
                raise ValueError("已确认的恢复供水时间不能晚于公告发布时间")
            event_start = confirmed_restored
        elif any(word in title for word in ("停水", "停电", "停梯", "电梯停运")):
            event_start, event_end, expected_restore = _notice_times(lines)
        elif "截止" in title:
            event_end = _deadline_time(lines)
            if event_end <= published_values[0]:
                raise ValueError("截止时间不能早于公告发布时间")
        else:
            # General notices may describe a rule or reminder without an outage.
            # Publication time alone controls when they become visible.
            pass
        status_text = _field(lines, "当前状态") or ""
        if any(word in status_text for word in ("正在", "抢修中", "已恢复", "已停")):
            status_observed = published_at
    return {
        "source_id": source_id,
        "title": title,
        "content": content,
        "document_type": kind,
        "version": version,
        "validity_basis": "dated" if effective_date else "undated_assumed_active",
        "effective_date": effective_date,
        "expires_at": None,
        "applicable_scope": community,
        "source_file": relative_path,
        "published_at": published_at,
        "event_start": event_start.date().isoformat() if event_start else None,
        "event_end": event_end.date().isoformat() if event_end else None,
        "event_start_at": _iso_local(event_start),
        "event_end_at": _iso_local(event_end),
        "expected_restore_at": _iso_local(expected_restore),
        "confirmed_restored_at": _iso_local(confirmed_restored),
        "status_observed_at": status_observed,
    }


def discover_sources(root: Path, community: str = "阳光花园") -> tuple[list[dict[str, Any]], dict[str, str], str]:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"知识目录不存在：{root}")
    documents: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    signatures: list[str] = []
    first_by_id: dict[str, str] = {}
    duplicate_ids: set[str] = set()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.name.startswith((".", "~$")):
            continue
        if path.name.lower() == "readme.md" or path.suffix.lower() not in {".md", ".txt", ".docx"}:
            continue
        relative = path.relative_to(root).as_posix()
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                signatures.append(relative + ":oversize:" + str(path.stat().st_size))
                raise ValueError("文件超过 10 MB")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            signatures.append(relative + ":" + digest)
            doc = parse_source(path, root, community)
            source_id = doc["source_id"]
            if source_id in first_by_id:
                duplicate_ids.add(source_id)
                errors[first_by_id[source_id]] = f"文档编号重复：{source_id}"
                raise ValueError(f"文档编号重复：{source_id}")
            first_by_id[source_id] = relative
            documents.append(doc)
        except (OSError, ValueError) as error:
            errors[relative] = str(error)
    documents = [doc for doc in documents if doc["source_id"] not in duplicate_ids]
    signature = hashlib.sha256("\n".join(signatures).encode()).hexdigest()
    return documents, errors, signature
