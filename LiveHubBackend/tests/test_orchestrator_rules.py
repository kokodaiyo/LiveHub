import unittest

from agents.agent_orchestrator import AgentOrchestrator, QuestionCode, _PROMPTS
from core.livehub_contracts import AgentAction, AgentType, LiveHubIntentResult, Priority, PriorityDecision, RequestType


def recognition(request_type, *, clarify=False):
    return LiveHubIntentResult(request_type=request_type, confidence=1, needs_clarification=clarify)


class LiveHubOrchestratorRoutingTests(unittest.TestCase):
    def test_routes_three_property_agents(self):
        cases = (
            ("物业公告在哪里看", RequestType.CONSULTATION, AgentType.GENERAL),
            ("物业费每平方米多少", RequestType.CONSULTATION, AgentType.BILLING),
            ("电梯故障怎么报修", RequestType.CONSULTATION, AgentType.FAULT),
            ("我家电梯停了，物业费也有问题", RequestType.FAULT_REPORT, AgentType.FAULT),
            ("帮我查工单", RequestType.TICKET_STATUS, AgentType.GENERAL),
            ("电梯维修收费怎么定", RequestType.CONSULTATION, AgentType.GENERAL),
        )
        for message, request_type, expected in cases:
            self.assertEqual(AgentOrchestrator.route(message, recognition(request_type)), expected, message)

    def test_fault_policy_requests_missing_location_and_contact(self):
        action, question, missing, reason = AgentOrchestrator._policy(
            "电梯停了", recognition(RequestType.FAULT_REPORT), AgentType.FAULT
        )
        self.assertEqual(action, AgentAction.REPAIR_INTAKE)
        self.assertEqual(question, QuestionCode.LOCATION)
        self.assertEqual(missing, ["location", "contact"])
        self.assertIsNone(reason)

    def test_billing_rule_question_stays_answer_but_dispute_recommends_handoff(self):
        rule = AgentOrchestrator._policy("我家物业费怎么算", recognition(RequestType.CONSULTATION), AgentType.BILLING)
        dispute = AgentOrchestrator._policy("我家物业费为什么多收200元", recognition(RequestType.CONSULTATION), AgentType.BILLING)
        self.assertEqual(rule[0], AgentAction.ANSWER)
        self.assertEqual((dispute[0], dispute[3]), (AgentAction.HUMAN_HANDOFF, "BILLING_DISPUTE"))

    def test_explicit_human_request_recommends_handoff_without_creating_it(self):
        action, _, _, reason = AgentOrchestrator._policy(
            "我要转人工", recognition(RequestType.CONSULTATION), AgentType.GENERAL
        )
        self.assertEqual((action, reason), (AgentAction.HUMAN_HANDOFF, "USER_REQUESTED_HUMAN"))

    def test_prompts_have_property_boundary_and_no_saas_topics(self):
        for prompt in _PROMPTS.values():
            self.assertIn("LiveHub", prompt)
            self.assertNotIn("订阅", prompt)
            self.assertNotIn("API Key", prompt)
        self.assertIn("不能查询或猜测某户", _PROMPTS[AgentType.BILLING])


class LiveHubOrchestratorAdviceTests(unittest.IsolatedAsyncioTestCase):
    async def test_p0_does_not_wait_for_agent_model(self):
        class Agent:
            async def suggest(self, *args):
                raise AssertionError("P0 不应等待模型")

        orchestrator = AgentOrchestrator.__new__(AgentOrchestrator)
        orchestrator._skill_manager = None
        orchestrator._agents = {AgentType.FAULT: Agent()}
        decision = PriorityDecision(priority=Priority.P0, reason_code="PERSON_TRAPPED", reason="有人被困")
        advice = await orchestrator.run("现在电梯里有人被困", recognition(RequestType.FAULT_REPORT), decision)
        self.assertEqual((advice.agent_type, advice.action), (AgentType.FAULT, AgentAction.REPAIR_INTAKE))
        self.assertFalse(advice.model_available)

    async def test_model_cannot_turn_rule_answer_into_handoff(self):
        class Agent:
            async def suggest(self, *args):
                return AgentAction.HUMAN_HANDOFF, QuestionCode.NONE

        orchestrator = AgentOrchestrator.__new__(AgentOrchestrator)
        orchestrator._skill_manager = None
        orchestrator._agents = {AgentType.BILLING: Agent()}
        advice = await orchestrator.run("物业费怎么算", recognition(RequestType.CONSULTATION))
        self.assertEqual(advice.action, AgentAction.ANSWER)
        self.assertIsNone(advice.handoff_reason_code)


if __name__ == "__main__":
    unittest.main()
