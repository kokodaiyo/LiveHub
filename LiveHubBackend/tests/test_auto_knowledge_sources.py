import io
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from mcp.auto_knowledge_sources import discover_sources


class AutoKnowledgeSourcesTests(unittest.TestCase):
    def test_discovers_changes_and_removals_without_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "收费规则.md"
            source.write_text("# 阳光花园收费规则\n**公示编号**：SF-001\n**生效日期**：2026年1月1日\n物业费 2.8 元。")
            first, errors, signature = discover_sources(root)
            self.assertFalse(errors)
            self.assertEqual(first[0]["source_id"], "SF-001")
            self.assertEqual(first[0]["document_type"], "fee_rule")
            source.write_text(source.read_text().replace("2.8", "3.0"))
            second, _, changed = discover_sources(root)
            self.assertNotEqual(signature, changed)
            self.assertNotEqual(first[0]["version"], second[0]["version"])
            source.unlink()
            removed, _, _ = discover_sources(root)
            self.assertEqual(removed, [])

    def test_future_notice_and_unconfirmed_outage_are_distinct(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "notice_02.md").write_text(
                "# 阳光花园停水通知\n**公告编号**：N-02\n**发布日期**：2026年11月29日 14:30\n"
                "**当前状态**：正在抢修中\n自 2026年11月29日 13:45 起，截至目前（14:30）仍在停水。\n"
                "## 抢修进展与预计恢复时间\n"
                "预计恢复供水时间：2026年11月29日 20:00。"
            )
            (root / "notice_03.md").write_text(
                "# 阳光花园电梯停运通知\n**公告编号**：N-03\n**发布日期**：2026年12月1日 10:00\n"
                "停梯时间：自 2026年12月2日 00:00 起，至 2026年12月4日 24:00 止。"
            )
            docs, errors, _ = discover_sources(root)
            self.assertFalse(errors)
            by_id = {doc["source_id"]: doc for doc in docs}
            self.assertIsNone(by_id["N-02"]["event_end_at"])
            self.assertEqual(by_id["N-02"]["expected_restore_at"], "2026-11-29T20:00:00+08:00")
            self.assertEqual(by_id["N-03"]["published_at"], "2026-12-01T10:00:00+08:00")
            self.assertEqual(by_id["N-03"]["event_end_at"], "2026-12-05T00:00:00+08:00")

    def test_reads_docx_text_and_rejects_wrong_community(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "服务指引.docx"
            xml = (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>阳光花园服务指引</w:t></w:r></w:p>'
                '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>物业电话 010-12345678</w:t></w:r></w:p>'
                '</w:tc></w:tr></w:tbl></w:body></w:document>'
            )
            with ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", xml)
            docs, errors, _ = discover_sources(root)
            self.assertFalse(errors)
            self.assertIn("物业电话", docs[0]["content"])
            (root / "其他服务.md").write_text("# 其他小区服务指引\n电话 010-12345678")
            _, errors, _ = discover_sources(root)
            self.assertIn("其他服务.md", errors)

    def test_confirmed_restoration_is_distinct_from_estimate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "notice_restore.md").write_text(
                "# 阳光花园恢复供水通知\n**公告编号**：N-RESTORE\n"
                "**发布日期**：2026年11月30日 08:30\n"
                "实际恢复供水时间：2026年11月29日 22:10。\n"
                "阳光花园已恢复供水。"
            )
            docs, errors, _ = discover_sources(root)
            self.assertFalse(errors)
            self.assertEqual(docs[0]["confirmed_restored_at"], "2026-11-29T22:10:00+08:00")
            self.assertIsNone(docs[0]["expected_restore_at"])

    def test_payment_deadline_notice_is_accepted_without_outage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "notice_04.md").write_text(
                "# 阳光花园物业费缴费截止通知\n"
                "**公告编号**：N-DEADLINE\n**发布日期**：2026年11月30日 09:00\n"
                "阳光花园物业费将于今日（2026年11月30日）24:00正式截止。"
            )
            docs, errors, _ = discover_sources(root)
            self.assertFalse(errors)
            self.assertEqual(docs[0]["published_at"], "2026-11-30T09:00:00+08:00")
            self.assertIsNone(docs[0]["event_start_at"])
            self.assertEqual(docs[0]["event_end_at"], "2026-12-01T00:00:00+08:00")

    def test_duplicate_number_quarantines_both_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("收费规则.md", "收费标准.md"):
                (root / name).write_text(
                    "# 阳光花园收费规则\n**公示编号**：SAME-01\n"
                    "**生效日期**：2026年1月1日\n物业费 2.8 元。"
                )
            docs, errors, _ = discover_sources(root)
            self.assertEqual(docs, [])
            self.assertEqual(set(errors), {"收费规则.md", "收费标准.md"})


if __name__ == "__main__":
    unittest.main()
