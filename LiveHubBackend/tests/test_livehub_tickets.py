import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from core.livehub_tickets import SubmissionConflict, TicketStore


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.members = set()

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, nx=False):
        if hasattr(self, "_pipeline_ops"):
            self._pipeline_ops.append(("set", key, value, nx))
            return self
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    def delete(self, key):
        self.values.pop(key, None)

    def sadd(self, key, value):
        if hasattr(self, "_pipeline_ops"):
            self._pipeline_ops.append(("sadd", key, value))
            return self
        self.members.add(value)

    def pipeline(self, transaction=True):
        self._pipeline_ops = []
        return self

    def execute(self):
        ops = self._pipeline_ops
        del self._pipeline_ops
        return [getattr(self, op[0])(*op[1:]) for op in ops]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if hasattr(self, "_pipeline_ops"):
            del self._pipeline_ops

    def srem(self, key, value):
        self.members.discard(value)

    def sscan_iter(self, key, count=50):
        return iter(self.members.copy())


def payload(message="3号楼电梯停了"):
    return dict(submission_id=str(uuid4()), kind="repair", fingerprint=TicketStore.fingerprint("repair", message, "u1"), trace_id="trc", conv_id="conv", user_id="u1", description=message, location="3号楼", contact="13800138000", fault_category="ELEVATOR_STOPPED", reason_code="ELEVATOR_STOPPED", priority="P1", priority_reason_code="ELEVATOR_STOPPED", citation_source_ids=[])


class TicketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = TicketStore(str(Path(self.temp.name) / "tickets.db"), FakeRedis(), retries=1)

    def tearDown(self):
        self.temp.cleanup()

    def test_idempotent_persistence_and_linear_status(self):
        item = payload()
        first = self.store.submit(item)
        second = self.store.submit(item)
        self.assertEqual(first.ticket_id, second.ticket_id)
        self.assertEqual(len(self.store.list("repair")), 1)
        with self.assertRaises(ValueError):
            self.store.update("repair", first.ticket_id, "closed")
        self.assertEqual(self.store.update("repair", first.ticket_id, "in_progress")["status"], "in_progress")
        self.assertEqual(TicketStore(self.store.path, self.store.redis).get("repair", first.ticket_id)["status"], "in_progress")
        changed = dict(item, fingerprint="different")
        with self.assertRaises(SubmissionConflict):
            self.store.submit(changed)

    def test_queue_and_backfill(self):
        item = payload()
        real_write = self.store._write
        self.store._write = lambda _: (_ for _ in ()).throw(__import__("sqlite3").OperationalError("locked"))
        queued = self.store.submit(item)
        self.assertEqual(queued.state.value, "queued")
        self.assertIsNone(queued.ticket_id)
        self.store._write = real_write
        self.assertEqual(self.store.flush_pending(), 1)
        self.assertEqual(self.store.submission(item["submission_id"]).state.value, "created")
        self.assertEqual(self.store.flush_pending(), 0)
        self.assertEqual(len(self.store.list("repair")), 1)

    def test_handoff_has_independent_table_and_summary(self):
        item = payload("我家物业费为什么多收了200元")
        item.update(kind="human_handoff", priority="P2", reason_code="BILLING_DISPUTE", priority_reason_code="BILLING_DISPUTE")
        item["fingerprint"] = TicketStore.fingerprint(item["kind"], item["description"], item["user_id"])
        created = self.store.submit(item)
        self.assertEqual(created.kind.value, "human_handoff")
        self.assertEqual(len(self.store.list("repair")), 0)
        self.assertEqual(self.store.get("human_handoff", created.ticket_id)["summary"], item["description"])

    def test_failed_when_both_stores_unavailable(self):
        item = payload()
        self.store._write = lambda _: (_ for _ in ()).throw(__import__("sqlite3").OperationalError("locked"))
        self.store.redis = None
        failed = self.store.submit(item)
        self.assertEqual(failed.state.value, "failed")
        self.assertIsNone(failed.ticket_id)


if __name__ == "__main__":
    unittest.main()
