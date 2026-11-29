"""LiveHub 工单正式存储、备用队列和幂等补写。"""
import hashlib
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import uuid4

from core.livehub_contracts import TicketSubmission

log = logging.getLogger(__name__)
TRANSITIONS = {"open": "in_progress", "in_progress": "resolved", "resolved": "closed"}
TABLES = {"repair": "repair_tickets", "human_handoff": "human_handoff_tickets"}


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class SubmissionConflict(Exception):
    pass


class TicketStore:
    def __init__(self, path: str, redis_client=None, retries: int = 3):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.redis = redis_client
        self.retries = retries
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS submissions (submission_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, kind TEXT NOT NULL, ticket_id TEXT NOT NULL, created_at TEXT NOT NULL)")
            for table in TABLES.values():
                db.execute(f"CREATE TABLE IF NOT EXISTS {table} (ticket_id TEXT PRIMARY KEY, submission_id TEXT NOT NULL UNIQUE, trace_id TEXT NOT NULL, conv_id TEXT NOT NULL, user_id TEXT NOT NULL, description TEXT NOT NULL, location TEXT, contact TEXT, fault_category TEXT, reason_code TEXT NOT NULL, priority TEXT NOT NULL, priority_reason_code TEXT NOT NULL, priority_reason TEXT, priority_rule_set TEXT, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, citation_source_ids TEXT NOT NULL)")
                db.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_status ON {table}(status, updated_at)")
            handoff_columns = {row["name"] for row in db.execute("PRAGMA table_info(human_handoff_tickets)")}
            if "summary" not in handoff_columns:
                db.execute("ALTER TABLE human_handoff_tickets ADD COLUMN summary TEXT")
                db.execute("UPDATE human_handoff_tickets SET summary=description WHERE summary IS NULL")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=0.15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=150")
        return db

    def backup(self, directory: Optional[str] = None) -> str:
        destination = Path(directory) if directory else self.path.parent / "backups"
        destination.mkdir(parents=True, exist_ok=True)
        target = destination / f"livehub-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.db"
        with self._connect() as src, sqlite3.connect(target) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                target.unlink(missing_ok=True)
                raise sqlite3.DatabaseError("备份完整性检查失败")
        return str(target)

    @staticmethod
    def fingerprint(kind: str, message: str, user_id: str) -> str:
        return hashlib.sha256(json.dumps([kind, message, user_id], ensure_ascii=False).encode()).hexdigest()

    def _write(self, payload: dict) -> TicketSubmission:
        sid = payload["submission_id"]
        kind = payload["kind"]
        fingerprint = payload["fingerprint"]
        table = TABLES[kind]
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM submissions WHERE submission_id=?", (sid,)).fetchone()
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise SubmissionConflict("submission_id 已用于另一条消息")
                return self._result(payload, "created", existing["ticket_id"])
            ticket_id = ("RP-" if kind == "repair" else "HH-") + uuid4().hex[:12].upper()
            now = _now()
            db.execute(f"INSERT INTO {table} (ticket_id,submission_id,trace_id,conv_id,user_id,description,location,contact,fault_category,reason_code,priority,priority_reason_code,priority_reason,priority_rule_set,status,created_at,updated_at,citation_source_ids) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                ticket_id, sid, payload["trace_id"], payload["conv_id"], payload["user_id"], payload["description"], payload.get("location"), payload.get("contact"), payload.get("fault_category"), payload["reason_code"], payload["priority"], payload["priority_reason_code"], payload.get("priority_reason"), payload.get("priority_rule_set"), "open", now, now, json.dumps(payload.get("citation_source_ids", []), ensure_ascii=False),
            ))
            if kind == "human_handoff":
                db.execute("UPDATE human_handoff_tickets SET summary=? WHERE ticket_id=?", (payload["description"], ticket_id))
            db.execute("INSERT INTO submissions VALUES (?,?,?,?,?)", (sid, fingerprint, kind, ticket_id, now))
        return self._result(payload, "created", ticket_id)

    @staticmethod
    def _result(payload: dict, state: str, ticket_id=None, failure_code=None):
        return TicketSubmission(submission_id=payload["submission_id"], kind=payload["kind"], state=state, ticket_id=ticket_id, priority=payload["priority"], reason_code=payload["priority_reason_code"], retry_after_seconds=10 if state == "queued" else None, failure_code=failure_code)

    def submit(self, payload: dict) -> TicketSubmission:
        sid = payload["submission_id"]
        queue_key = f"livehub:pending:{sid}"
        if self.redis is not None:
            try:
                queued = self.redis.get(queue_key)
                if queued:
                    previous = json.loads(queued)
                    if previous["fingerprint"] != payload["fingerprint"]:
                        raise SubmissionConflict("submission_id 已用于另一条消息")
                    payload = previous
            except SubmissionConflict:
                raise
            except Exception:
                log.exception("读取备用队列失败")
        for attempt in range(self.retries):
            try:
                result = self._write(payload)
                if self.redis is not None:
                    try:
                        self.redis.delete(queue_key)
                        self.redis.srem("livehub:pending:ids", sid)
                    except Exception:
                        log.exception("清理已补写队列项失败")
                return result
            except SubmissionConflict:
                raise
            except sqlite3.Error:
                log.exception("SQLite 写入失败，尝试 %s/%s", attempt + 1, self.retries)
                if attempt + 1 < self.retries:
                    time.sleep(0.05 * (attempt + 1))
        if self.redis is not None:
            try:
                # SET 与索引加入必须在 Redis 同一事务中完成，避免出现无法被补写任务发现的孤立条目。
                with self.redis.pipeline(transaction=True) as pipe:
                    pipe.set(queue_key, json.dumps(payload, ensure_ascii=False), nx=True)
                    pipe.sadd("livehub:pending:ids", sid)
                    created, _ = pipe.execute()
                if not created:
                    previous = json.loads(self.redis.get(queue_key))
                    if previous["fingerprint"] != payload["fingerprint"]:
                        raise SubmissionConflict("submission_id 已用于另一条消息")
                return self._result(payload, "queued")
            except SubmissionConflict:
                raise
            except Exception:
                log.exception("Redis 备用队列写入失败")
        return self._result(payload, "failed", failure_code="STORAGE_UNAVAILABLE")

    def flush_pending(self, limit=50) -> int:
        if self.redis is None:
            return 0
        completed = 0
        for sid in list(self.redis.sscan_iter("livehub:pending:ids", count=limit))[:limit]:
            sid = sid.decode() if isinstance(sid, bytes) else sid
            try:
                data = self.redis.get(f"livehub:pending:{sid}")
                if data:
                    self._write(json.loads(data))
                self.redis.delete(f"livehub:pending:{sid}")
                self.redis.srem("livehub:pending:ids", sid)
                completed += 1
            except Exception:
                log.exception("补写失败 submission_id=%s", sid)
        return completed

    def submission(self, sid: str):
        try:
            with self._connect() as db:
                row = db.execute("SELECT * FROM submissions WHERE submission_id=?", (sid,)).fetchone()
                if row:
                    ticket = db.execute(f"SELECT priority,priority_reason_code FROM {TABLES[row['kind']]} WHERE ticket_id=?", (row["ticket_id"],)).fetchone()
                    return TicketSubmission(submission_id=sid, kind=row["kind"], state="created", ticket_id=row["ticket_id"], priority=ticket["priority"], reason_code=ticket["priority_reason_code"])
        except sqlite3.OperationalError:
            pass
        if self.redis is not None:
            data = self.redis.get(f"livehub:pending:{sid}")
            if data:
                return self._result(json.loads(data), "queued")
        return None

    def get(self, kind: str, ticket_id: str):
        with self._connect() as db:
            row = db.execute(f"SELECT * FROM {TABLES[kind]} WHERE ticket_id=?", (ticket_id,)).fetchone()
        return self._decode(row) if row else None

    def list(self, kind: str, status=None, limit=50):
        with self._connect() as db:
            if status:
                rows = db.execute(f"SELECT * FROM {TABLES[kind]} WHERE status=? ORDER BY updated_at DESC LIMIT ?", (status, min(limit, 100))).fetchall()
            else:
                rows = db.execute(f"SELECT * FROM {TABLES[kind]} ORDER BY updated_at DESC LIMIT ?", (min(limit, 100),)).fetchall()
        return [self._decode(row) for row in rows]

    def update(self, kind: str, ticket_id: str, status: str):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(f"SELECT status FROM {TABLES[kind]} WHERE ticket_id=?", (ticket_id,)).fetchone()
            if not row:
                return None
            if TRANSITIONS.get(row["status"]) != status:
                raise ValueError("不允许的工单状态流转")
            db.execute(f"UPDATE {TABLES[kind]} SET status=?,updated_at=? WHERE ticket_id=?", (status, _now(), ticket_id))
        return self.get(kind, ticket_id)

    @staticmethod
    def _decode(row):
        result = dict(row)
        result["citation_source_ids"] = json.loads(result["citation_source_ids"])
        return result
