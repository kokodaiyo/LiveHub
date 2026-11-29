import json
import unittest
from pathlib import Path


class LiveHubEvalDatasetTests(unittest.TestCase):
    def test_covers_routing_risk_billing_history_and_ticket_outcomes(self):
        path = Path(__file__).resolve().parents[1] / "evaluation" / "livehub_cases.json"
        cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
        self.assertEqual(len(cases), len({case["id"] for case in cases}))
        self.assertTrue({"general", "fault", "billing"} <= {case["agent_type"] for case in cases})
        self.assertTrue({"P0", "P1", "P2"} <= {
            {"PERSON_TRAPPED": "P0", "WATER_NEAR_ELECTRICITY": "P0", "ELEVATOR_STOPPED": "P1", "ACTIVE_LEAK": "P2"}.get(case.get("reason_code"))
            for case in cases
        })
        self.assertTrue({"repair", "human_handoff"} <= {case.get("ticket_kind") for case in cases})
        self.assertTrue(any(case.get("historical") for case in cases))
        self.assertTrue(any("如果" in case["message"] for case in cases))


if __name__ == "__main__":
    unittest.main()
