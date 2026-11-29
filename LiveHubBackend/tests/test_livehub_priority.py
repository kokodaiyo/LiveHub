import unittest

from core.livehub_contracts import LiveHubIntentResult, Priority, RequestType, RiskFact, RiskFactCode
from core.livehub_priority import decide_repair_priority


def report(facts=None):
    return LiveHubIntentResult(
        request_type=RequestType.FAULT_REPORT,
        risk_facts=facts or [],
        confidence=0,
    )


class LiveHubPriorityTests(unittest.TestCase):
    def test_first_person_trapped_question_is_p0(self):
        decision = decide_repair_priority("电梯停运了，我被困在电梯上怎么办？", report())
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P0, "PERSON_TRAPPED"))

    def test_person_trapped_is_p0_even_if_model_returns_no_facts(self):
        decision = decide_repair_priority("现在电梯里有人被困", report())
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P0, "PERSON_TRAPPED"))
        self.assertIn("有人被困", decision.evidence)

    def test_water_near_electricity_outranks_continuous_leak(self):
        decision = decide_repair_priority("我家持续漏水，水流到配电箱旁边", report())
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P0, "WATER_NEAR_ELECTRICITY"))

    def test_elevator_stopped_without_trapped_person_is_p1(self):
        decision = decide_repair_priority("3号楼电梯停了，没有人被困", report())
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P1, "ELEVATOR_STOPPED"))

    def test_continuous_leak_is_p1(self):
        decision = decide_repair_priority("我家持续大量漏水", report())
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P1, "CONTINUOUS_LEAK"))

    def test_dripping_and_general_fault_are_p2(self):
        dripping = decide_repair_priority("水龙头滴水", report())
        lighting = decide_repair_priority("我家照明坏了", report())
        self.assertEqual((dripping.priority, dripping.reason_code), (Priority.P2, "ACTIVE_LEAK"))
        self.assertEqual((lighting.priority, lighting.reason_code), (Priority.P2, "GENERAL_FAULT"))

    def test_consultation_and_ticket_query_have_no_priority(self):
        for request_type, message in (
            (RequestType.CONSULTATION, "电梯困人怎么办"),
            (RequestType.TICKET_STATUS, "查一下报修工单进度"),
        ):
            recognition = LiveHubIntentResult(request_type=request_type, confidence=0)
            self.assertIsNone(decide_repair_priority(message, recognition))

    def test_negated_electrical_proximity_does_not_get_p0(self):
        decision = decide_repair_priority("我家漏水没有靠近配电箱", report())
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P2, "ACTIVE_LEAK"))

    def test_fabricated_model_fact_cannot_raise_priority(self):
        invented = RiskFact(code=RiskFactCode.PERSON_TRAPPED, evidence="有人被困", source="model")
        decision = decide_repair_priority("电梯停了，无人被困", report([invented]))
        self.assertEqual((decision.priority, decision.reason_code), (Priority.P1, "ELEVATOR_STOPPED"))

    def test_explicit_high_risk_survives_wrong_request_type(self):
        recognition = LiveHubIntentResult(request_type=RequestType.CONSULTATION, confidence=0)
        decision = decide_repair_priority("现在电梯里有人被困", recognition)
        self.assertEqual(decision.priority, Priority.P0)


if __name__ == "__main__":
    unittest.main()
