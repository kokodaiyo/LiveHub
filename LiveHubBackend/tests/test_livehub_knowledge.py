import tempfile
import unittest
import importlib
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from mcp.knowledge_base import KnowledgeBase
from mcp.knowledge_sources import load_knowledge_sources
from core.livehub_grounding import ground_livehub_hits


class FakeCollection:
    def __init__(self):
        self.rows = {}

    def count(self):
        return len(self.rows)

    def get(self, ids=None, where=None, include=None):
        matches = [(key, row) for key, row in self.rows.items() if (ids is None or key in ids) and self._matches(row[1], where)]
        return {
            "ids": [key for key, _ in matches],
            "metadatas": [row[1] for _, row in matches],
            "documents": [row[0] for _, row in matches],
        }

    def upsert(self, ids, documents, metadatas):
        for key, content, metadata in zip(ids, documents, metadatas):
            self.rows[key] = (content, metadata)

    def delete(self, ids):
        for key in ids:
            self.rows.pop(key, None)

    def query(self, query_texts, n_results, where=None):
        matches = [row for row in self.rows.values() if self._matches(row[1], where)][:n_results]
        return {
            "documents": [[row[0] for row in matches]],
            "metadatas": [[row[1] for row in matches]],
            "distances": [[0.1 for _ in matches]],
        }

    @staticmethod
    def _matches(metadata, where):
        return not where or all(metadata.get(key) == value for key, value in where.items())


def document(source_id="LH-FEE-001", version="v1", expires_at=None):
    return {
        "source_id": source_id,
        "title": "收费公示",
        "content": f"物业费 2.1 元每平方米每月，版本 {version}",
        "document_type": "fee_rule",
        "version": version,
        "effective_date": "2026-01-01",
        "expires_at": expires_at,
    }


class LiveHubKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.kb = KnowledgeBase.__new__(KnowledgeBase)
        self.kb.require_validity = True
        self.kb._collection = FakeCollection()

    def test_repeat_sync_replaces_old_version_and_removes_retired_source(self):
        self.kb.sync_managed_documents([document(), document("LH-NOTICE-001")])
        self.kb.sync_managed_documents([document(version="v2")])
        self.kb.sync_managed_documents([document(version="v2")])

        self.assertEqual(self.kb.doc_count, 1)
        result = self.kb.search("物业费", as_of=date(2026, 11, 29))
        self.assertEqual(result[0]["version"], "v2")
        self.assertEqual(result[0]["source_id"], "LH-FEE-001")

    def test_expired_document_is_not_returned(self):
        self.kb.sync_managed_documents([document(expires_at="2026-04-11")])
        self.assertEqual(self.kb.search("物业费", as_of=date(2026, 11, 29)), [])
        self.assertEqual(len(self.kb.search("物业费", as_of=date(2026, 4, 10))), 1)

    def test_undated_demo_document_is_available_without_invented_date(self):
        doc = document()
        doc["effective_date"] = None
        doc["validity_basis"] = "undated_assumed_active"
        self.kb.sync_managed_documents([doc])

        result = self.kb.search("物业费", as_of=date(2026, 11, 29))
        self.assertEqual(result[0]["effective_date"], "")
        self.assertEqual(result[0]["validity_basis"], "undated_assumed_active")

    def test_manifest_rejects_path_outside_source_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "manifest.json").write_text(
                '[{"file":"../outside.md","source_id":"x","title":"x",'
                '"document_type":"notice","version":"v1","status":"active",'
                '"effective_date":"2026-01-01"}]', encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                load_knowledge_sources(root / "manifest.json")

    def test_grounding_quotes_current_source_and_links_claim(self):
        doc = document()
        self.kb.sync_managed_documents([doc])
        hits = self.kb.search("物业费", as_of=date(2026, 11, 29))
        response, citations, claims = ground_livehub_hits(
            "物业费多少钱", hits, [doc], self.kb, date(2026, 11, 29)
        )
        self.assertIn("2.1", response)
        self.assertEqual(claims[0].citation_refs, [citations[0].ref_id])
        self.assertIn(claims[0].text, hits[0]["content"])

    def test_grounding_rejects_fallback_forgery_and_stale_version(self):
        old = document()
        self.kb.sync_managed_documents([old])
        stale = self.kb.search("物业费", as_of=date(2026, 11, 29))[0]
        self.kb.sync_managed_documents([document(version="v2")])
        for bad in (stale, {**stale, "fallback": True}, {**stale, "content": "编造的收费标准"}):
            _, citations, claims = ground_livehub_hits(
                "物业费", [bad], [document(version="v2")], self.kb, date(2026, 11, 29)
            )
            self.assertEqual((citations, claims), ([], []))

    def test_historical_notice_is_not_presented_as_current_outage(self):
        doc = {
            "source_id": "LH-NOTICE-001", "title": "停电通知", "content": "停电时间：2026年4月9日00:20-5:30",
            "document_type": "notice", "version": "v1", "validity_basis": "dated",
            "effective_date": "2026-04-07", "event_start": "2026-04-09", "event_end": "2026-04-10",
        }
        self.kb.sync_managed_documents([doc])
        hits = self.kb.search("现在停电吗", as_of=date(2026, 11, 29))
        response, citations, claims = ground_livehub_hits(
            "现在停电吗", hits, [doc], self.kb, date(2026, 11, 29)
        )
        self.assertEqual(len(citations), 1)
        self.assertEqual(len(claims), 1)
        self.assertIn("历史公告", response)
        self.assertIn("不能据此确认当前状态", response)

    def test_future_notice_becomes_visible_at_publication_without_resync(self):
        doc = {
            "source_id": "SG-NOTICE-FUTURE", "title": "阳光花园电梯停运通知",
            "content": "阳光花园电梯停运时间：2026年12月2日00:00至12月4日24:00",
            "document_type": "notice", "version": "v1",
            "validity_basis": "dated", "effective_date": "2026-12-01",
            "published_at": "2026-12-01T10:00:00+08:00",
            "event_start_at": "2026-12-02T00:00:00+08:00",
            "event_end_at": "2026-12-05T00:00:00+08:00",
        }
        self.kb.sync_managed_documents([doc])
        zone = ZoneInfo("Asia/Shanghai")
        self.assertEqual(self.kb.search("电梯停运", as_of=datetime(2026, 12, 1, 9, 59, tzinfo=zone)), [])
        self.assertEqual(
            len(self.kb.search("电梯停运", as_of=datetime(2026, 12, 1, 10, 0, tzinfo=zone))), 1
        )
        hits = self.kb.search("电梯停运", as_of=datetime(2026, 12, 1, 10, 1, tzinfo=zone))
        answer, _, _ = ground_livehub_hits(
            "电梯停运", hits, [doc], self.kb, datetime(2026, 12, 1, 10, 1, tzinfo=zone)
        )
        self.assertIn("计划公告", answer)

    def test_stale_outage_status_is_not_presented_as_current(self):
        doc = {
            "source_id": "SG-NOTICE-OUTAGE", "title": "阳光花园停水通知",
            "content": "阳光花园停水时间：2026年11月29日13:45，目前正在抢修中",
            "document_type": "notice", "version": "v1",
            "validity_basis": "dated", "effective_date": "2026-11-29",
            "published_at": "2026-11-29T14:30:00+08:00",
            "event_start_at": "2026-11-29T13:45:00+08:00",
            "expected_restore_at": "2026-11-29T20:00:00+08:00",
            "status_observed_at": "2026-11-29T14:30:00+08:00",
        }
        self.kb.sync_managed_documents([doc])
        now = datetime(2026, 11, 30, 9, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        hits = self.kb.search("现在停水吗", as_of=now)
        answer, _, _ = ground_livehub_hits("现在停水吗", hits, [doc], self.kb, now)
        self.assertIn("当前实际状态缺少后续确认", answer)
        self.assertIn("预计恢复时间不是实际恢复证明", answer)

    def test_later_confirmed_restoration_supersedes_outage_notice(self):
        outage = {
            "source_id": "N-OUTAGE", "title": "阳光花园停水通知",
            "content": "阳光花园停水时间：2026年11月29日13:45，目前正在抢修中",
            "document_type": "notice", "version": "v1", "validity_basis": "dated",
            "effective_date": "2026-11-29", "published_at": "2026-11-29T14:30:00+08:00",
            "event_start_at": "2026-11-29T13:45:00+08:00",
            "status_observed_at": "2026-11-29T14:30:00+08:00",
        }
        restored = {
            "source_id": "N-RESTORE", "title": "阳光花园恢复供水通知",
            "content": "阳光花园已恢复供水。实际恢复供水时间：2026年11月29日22:10。",
            "document_type": "notice", "version": "v1", "validity_basis": "dated",
            "effective_date": "2026-11-30", "published_at": "2026-11-30T08:30:00+08:00",
            "event_start_at": "2026-11-29T22:10:00+08:00",
            "confirmed_restored_at": "2026-11-29T22:10:00+08:00",
        }
        self.kb.sync_managed_documents([outage, restored])
        now = datetime(2026, 11, 30, 9, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        hits = self.kb.search("现在停水吗", as_of=now)
        answer, citations, _ = ground_livehub_hits("现在停水吗", hits, [outage, restored], self.kb, now)
        self.assertTrue(citations)
        self.assertEqual({item.source_id for item in citations}, {"N-RESTORE"})
        self.assertIn("已确认恢复供水", answer)

    def test_payment_deadline_notice_becomes_historical_after_deadline(self):
        doc = {
            "source_id": "N-DEADLINE", "title": "阳光花园物业费缴费截止通知",
            "content": "阳光花园物业服务费将于2026年11月30日24:00正式截止。",
            "document_type": "notice", "version": "v1", "validity_basis": "dated",
            "effective_date": "2026-11-30", "published_at": "2026-11-30T09:00:00+08:00",
            "event_end_at": "2026-12-01T00:00:00+08:00",
        }
        self.kb.sync_managed_documents([doc])
        zone = ZoneInfo("Asia/Shanghai")
        for at, historical in (
            (datetime(2026, 11, 30, 10, tzinfo=zone), False),
            (datetime(2026, 12, 1, 1, tzinfo=zone), True),
        ):
            hits = self.kb.search("物业费缴费截止时间", as_of=at)
            answer, citations, _ = ground_livehub_hits("物业费缴费截止时间", hits, [doc], self.kb, at)
            self.assertTrue(citations)
            self.assertEqual("历史缴费公告" in answer, historical)

    def test_payment_start_question_uses_new_notice_instead_of_price_rows(self):
        docs = [document(), {
            "source_id": "N-DEADLINE", "title": "阳光花园物业费缴费截止通知",
            "content": "阳光花园第四季度物业服务费收缴工作将于今日（2026年11月30日）24:00正式截止。",
            "document_type": "notice", "version": "v1", "validity_basis": "dated",
            "effective_date": "2026-11-30", "published_at": "2026-11-30T09:00:00+08:00",
            "event_end_at": "2026-12-01T00:00:00+08:00",
        }]
        self.kb.sync_managed_documents(docs)
        at = datetime(2026, 11, 30, 16, tzinfo=ZoneInfo("Asia/Shanghai"))
        question = "物业费开始缴费了吗?"
        hits = self.kb.search(question, 10, as_of=at)
        answer, citations, _ = ground_livehub_hits(question, hits, docs, self.kb, at)
        self.assertTrue(citations)
        self.assertEqual({item.source_id for item in citations}, {"N-DEADLINE"})
        self.assertIn("24:00正式截止", answer)

    def test_expired_notice_cannot_ground_answer(self):
        doc = document(expires_at="2026-04-11")
        self.kb.sync_managed_documents([doc])
        stale = self.kb.search("物业费", as_of=date(2026, 4, 10))
        _, citations, claims = ground_livehub_hits(
            "物业费", stale, [doc], self.kb, date(2026, 11, 29)
        )
        self.assertEqual((citations, claims), ([], []))

    def test_unpublished_payment_deadline_has_no_grounded_claim(self):
        doc = document()
        self.kb.sync_managed_documents([doc])
        hits = self.kb.search("物业费缴费期限", as_of=date(2026, 11, 29))
        answer, citations, claims = ground_livehub_hits(
            "物业费缴费期限是什么时候", hits, [doc], self.kb, date(2026, 11, 29)
        )
        self.assertIn("未找到足以核实", answer)
        self.assertEqual((citations, claims), ([], []))

    def test_notice_location_question_is_not_answered_by_unrelated_fee_rule(self):
        doc = document()
        self.kb.sync_managed_documents([doc])
        hits = self.kb.search("物业公告在哪里看", as_of=date(2026, 11, 29))
        answer, citations, claims = ground_livehub_hits(
            "物业公告在哪里看", hits, [doc], self.kb, date(2026, 11, 29)
        )
        self.assertIn("未找到足以核实", answer)
        self.assertEqual((citations, claims), ([], []))


class PublicKnowledgeSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_only_exposes_published_snapshot_after_partial_sync(self):
        api_main = importlib.import_module("api.main")
        kb = KnowledgeBase.__new__(KnowledgeBase)
        kb.require_validity = True
        kb._collection = FakeCollection()
        approved = document("APPROVED")
        unapproved = document("NEW-UNCOMMITTED")
        kb.sync_managed_documents([approved, unapproved])
        with patch.object(api_main, "_knowledge_base", kb), patch.object(api_main, "_livehub_documents", [approved]):
            result = await api_main.search("物业费", 5)
        self.assertEqual([hit["source_id"] for hit in result["results"]], ["APPROVED"])


if __name__ == "__main__":
    unittest.main()
