import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agents.agent_orchestrator import AgentAdvice
from api import main
from core.livehub_contracts import AgentAction, AgentType, LiveHubIntentResult, Priority, RequestType, RiskFact, RiskFactCode


class LiveHubChatGroundingTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_recognizes_before_search_and_passes_recent_history(self):
        events = []

        class Recognizer:
            async def recognize(self, message, history=None):
                events.append(("recognize", history))
                return LiveHubIntentResult(request_type=RequestType.CONSULTATION, confidence=1)

        class KnowledgeBase:
            def search(self, message, top_k):
                events.append(("search", message))
                return []

        class Orchestrator:
            async def run(self, message, recognition, priority_decision):
                events.append(("agent", recognition.request_type.value))
                return AgentAdvice(agent_type=AgentType.BILLING, action=AgentAction.ANSWER)

        request = main.ChatRequest(
            message="物业费怎么收", submission_id=uuid.uuid4(), history=[{"role": "user", "content": "你好"}]
        )
        with patch.object(main, "_livehub_recognizer", Recognizer()), patch.object(main, "_orchestrator", Orchestrator()), patch.object(main, "_knowledge_base", KnowledgeBase()), patch.object(main, "_livehub_documents", []), patch.object(main, "_ticket_store", Mock()):
            result = await main.chat(request, SimpleNamespace(state=SimpleNamespace(trace_id="trace")))
        self.assertEqual([event[0] for event in events], ["recognize", "agent", "search"])
        self.assertEqual(events[0][1], [{"role": "user", "content": "你好"}])
        self.assertEqual(result.request_type, RequestType.CONSULTATION)
        self.assertEqual(result.agent_type, "billing")

    async def test_retrieval_failure_has_no_citation_or_claim(self):
        broken_kb = Mock()
        broken_kb.search.side_effect = RuntimeError("ChromaDB unavailable")
        with patch.object(main, "_knowledge_base", broken_kb), patch.object(main, "_livehub_documents", []):
            result = await main._livehub_knowledge_chat(
                "物业费多少钱", "conv", "trace", time.monotonic(),
                LiveHubIntentResult(request_type=RequestType.CONSULTATION, confidence=1),
            )
        self.assertIn("知识检索暂时失败", result.response)
        self.assertFalse(result.knowledge_used)
        self.assertEqual(result.citations, [])
        self.assertEqual(result.grounded_claims, [])

    async def test_chat_revalidates_facts_before_priority_and_does_not_claim_ticket(self):
        class Recognizer:
            async def recognize(self, message, history=None):
                return LiveHubIntentResult(
                    request_type=RequestType.FAULT_REPORT,
                    risk_facts=[RiskFact(code=RiskFactCode.PERSON_TRAPPED, evidence="有人被困", source="model")],
                    confidence=1,
                )

        class KnowledgeBase:
            def search(self, message, top_k):
                return []

        class Orchestrator:
            async def run(self, message, recognition, priority_decision):
                return AgentAdvice(agent_type=AgentType.FAULT, action=AgentAction.REPAIR_INTAKE)

        request = main.ChatRequest(message="电梯停了，没有人被困", submission_id=uuid.uuid4())
        with patch.object(main, "_livehub_recognizer", Recognizer()), patch.object(main, "_orchestrator", Orchestrator()), patch.object(main, "_knowledge_base", KnowledgeBase()), patch.object(main, "_livehub_documents", []), patch.object(main, "_ticket_store", Mock()):
            result = await main.chat(request, SimpleNamespace(state=SimpleNamespace(trace_id="trace")))
        self.assertEqual(result.priority_decision.priority, Priority.P1)
        self.assertEqual(result.priority_decision.reason_code, "ELEVATOR_STOPPED")
        self.assertNotIn(RiskFactCode.PERSON_TRAPPED, {fact.code for fact in result.risk_facts})
        self.assertNotIn("工单已创建", result.response)

    async def test_billing_agent_passes_fee_rules_and_payment_notices_to_grounding(self):
        kb = Mock()
        kb.search.return_value = [
            {"document_type": "service_guide", "source_id": "service"},
            {"document_type": "fee_rule", "source_id": "fee"},
            {"document_type": "notice", "source_id": "payment", "title": "物业费缴费截止通知"},
            {"document_type": "notice", "source_id": "water", "title": "停水通知"},
        ]
        observed = []

        def ground(query, hits, documents, knowledge_base, as_of):
            observed.extend(hits)
            return "收费资料不足", [], []

        advice = AgentAdvice(agent_type=AgentType.BILLING, action=AgentAction.ANSWER)
        with patch.object(main, "_knowledge_base", kb), patch.object(main, "_livehub_documents", []), patch.object(main, "ground_livehub_hits", ground):
            result = await main._livehub_knowledge_chat(
                "物业费开始缴费了吗?", "conv", "trace", time.monotonic(),
                LiveHubIntentResult(request_type=RequestType.CONSULTATION, confidence=1),
                advice=advice,
            )
        self.assertEqual([hit["source_id"] for hit in observed], ["fee", "payment"])
        kb.search.assert_called_once_with("物业费开始缴费了吗?", 10)
        self.assertEqual(result.agent_type, "billing")

    async def test_handoff_advice_does_not_claim_ticket_or_personal_balance(self):
        advice = AgentAdvice(
            agent_type=AgentType.BILLING,
            action=AgentAction.HUMAN_HANDOFF,
            handoff_reason_code="BILLING_DISPUTE",
        )
        kb = Mock()
        with patch.object(main, "_knowledge_base", kb), patch.object(main, "_livehub_documents", []):
            result = await main._livehub_knowledge_chat(
                "我家物业费为什么多收200元", "conv", "trace", time.monotonic(),
                LiveHubIntentResult(request_type=RequestType.CONSULTATION, confidence=1),
                advice=advice,
            )
        kb.search.assert_not_called()
        self.assertIn("尚未提交人工处理单", result.response)
        self.assertIsNone(result.handoff_ticket)
        self.assertEqual(result.citations, [])


if __name__ == "__main__":
    unittest.main()
