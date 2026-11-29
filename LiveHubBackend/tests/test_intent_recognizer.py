import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from core.intent_recognizer import IntentRecognizer
from core.livehub_contracts import RequestType, RiskFactCode
from core.livehub_intent import scan_risk_facts


class LiveHubIntentRulesTests(unittest.TestCase):
    def test_first_person_trapped_question_is_current_emergency(self):
        for message in (
            "电梯停运了，我被困在电梯上怎么办？",
            "我被困在电梯里了，能帮我吗？",
            "我们现在被困在电梯里怎么办？",
        ):
            facts = scan_risk_facts(message)
            self.assertIn(RiskFactCode.PERSON_TRAPPED, {fact.code for fact in facts}, message)
            self.assertTrue(all(fact.evidence in message for fact in facts))

    def test_elevator_stopped_but_no_person_trapped(self):
        facts = scan_risk_facts("3号楼电梯停了，没有人被困")
        self.assertIn(RiskFactCode.ELEVATOR_STOPPED, {fact.code for fact in facts})
        self.assertNotIn(RiskFactCode.PERSON_TRAPPED, {fact.code for fact in facts})

    def test_hypothetical_and_how_to_have_no_current_risk_fact(self):
        for message in ("电梯困人怎么办", "如果有人被困在电梯里怎么办", "如果我被困在电梯里怎么办", "我没有被困在电梯里", "昨天我被困在电梯里", "以前电梯困过人", "昨天电梯停了", "电梯里有人被困吗", "现在电梯里有人被困吗"):
            self.assertEqual(scan_risk_facts(message), [], message)

    def test_electrical_water_risk_has_verbatim_evidence(self):
        message = "我家正在漏水，水流到配电箱旁边"
        facts = scan_risk_facts(message)
        self.assertIn(RiskFactCode.WATER_NEAR_ELECTRICITY, {fact.code for fact in facts})
        self.assertTrue(all(fact.evidence in message for fact in facts))

    def test_water_not_near_electricity_is_not_electrical_risk(self):
        facts = scan_risk_facts("我家漏水没有靠近配电箱")
        self.assertNotIn(RiskFactCode.WATER_NEAR_ELECTRICITY, {fact.code for fact in facts})


class LiveHubRecognizerTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_person_trapped_question_overrides_model_consultation(self):
        result = await self.recognizer({"request_type": "consultation", "confidence": 0.9, "facts": []}).recognize(
            "电梯停运了，我被困在电梯上怎么办？"
        )
        self.assertEqual(result.request_type, RequestType.FAULT_REPORT)
        self.assertIn(RiskFactCode.PERSON_TRAPPED, {fact.code for fact in result.risk_facts})
        self.assertFalse(result.needs_clarification)

    async def test_explicitly_not_trapped_does_not_ask_again(self):
        result = await self.recognizer(fail=True).recognize("我没有被困在电梯里")
        self.assertEqual(result.request_type, RequestType.CONSULTATION)
        self.assertEqual(result.risk_facts, [])
        self.assertFalse(result.needs_clarification)

    def recognizer(self, payload=None, fail=False):
        recognizer = IntentRecognizer.__new__(IntentRecognizer)
        recognizer.model = "test-model"
        recognizer.timeout_s = 0.1
        create = AsyncMock()
        if fail:
            create.side_effect = RuntimeError("LLM unavailable")
        else:
            create.return_value = SimpleNamespace(content=[{"type": "text", "text": json.dumps(payload or {})}])
        recognizer.client = SimpleNamespace(messages=SimpleNamespace(create=create))
        return recognizer

    async def test_model_failure_preserves_high_risk_rule(self):
        result = await self.recognizer(fail=True).recognize("现在电梯里有人被困")
        self.assertEqual(result.request_type, RequestType.FAULT_REPORT)
        self.assertIn(RiskFactCode.PERSON_TRAPPED, {fact.code for fact in result.risk_facts})
        self.assertEqual(result.reason, "rule_fallback")

    async def test_model_cannot_invent_or_negate_risk_fact(self):
        result = await self.recognizer({
            "request_type": "fault_report", "confidence": 0.9,
            "facts": [{"code": "PERSON_TRAPPED", "evidence": "有人被困"}],
        }).recognize("电梯停了，没有人被困")
        self.assertEqual(result.request_type, RequestType.FAULT_REPORT)
        self.assertNotIn(RiskFactCode.PERSON_TRAPPED, {fact.code for fact in result.risk_facts})

    async def test_how_to_question_needs_clarification_without_report(self):
        result = await self.recognizer({"request_type": "fault_report", "confidence": 0.9, "facts": []}).recognize("电梯困人怎么办")
        self.assertEqual(result.request_type, RequestType.CONSULTATION)
        self.assertTrue(result.needs_clarification)
        self.assertEqual(result.risk_facts, [])

    async def test_ticket_query_and_mixed_emergency(self):
        recognizer = self.recognizer(fail=True)
        query = await recognizer.recognize("帮我查一下报修工单的处理进度")
        self.assertEqual(query.request_type, RequestType.TICKET_STATUS)
        mixed = await recognizer.recognize("帮我查工单，现在电梯有人被困")
        self.assertEqual(mixed.request_type, RequestType.FAULT_REPORT)

    async def test_current_outage_question_is_consultation(self):
        result = await self.recognizer(fail=True).recognize("现在停电吗")
        self.assertEqual(result.request_type, RequestType.CONSULTATION)


if __name__ == "__main__":
    unittest.main()
