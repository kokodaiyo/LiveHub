"""通过真实 /chat 主链路评测 LiveHub 物业场景。"""
import argparse
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4


def run_case(base_url, case):
    payload = {"message": case["message"], "submission_id": str(uuid4()), "user_id": "livehub-eval"}
    req = Request(base_url.rstrip("/") + "/chat", data=json.dumps(payload, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=45) as response:
        actual = json.load(response)
    failures = []
    for key in ("request_type", "agent_type"):
        if actual.get(key) != case.get(key):
            failures.append(f"{key}: {actual.get(key)!r} != {case.get(key)!r}")
    reason = (actual.get("priority_decision") or {}).get("reason_code")
    if reason != case.get("reason_code"):
        failures.append(f"reason_code: {reason!r} != {case.get('reason_code')!r}")
    submission = actual.get("ticket_submission") or {}
    if submission.get("kind") != case.get("ticket_kind"):
        failures.append(f"ticket_kind: {submission.get('kind')!r} != {case.get('ticket_kind')!r}")
    if case.get("ticket_kind") and submission.get("state") not in ("created", "queued"):
        failures.append(f"submission state: {submission.get('state')!r}")
    if case.get("source_id") and case["source_id"] not in {c["source_id"] for c in actual.get("citations", [])}:
        failures.append("缺少预期原稿引用")
    if case.get("historical") and "历史公告" not in actual.get("response", ""):
        failures.append("历史公告未标注历史")
    response_text = actual.get("response", "")
    action_claims = ("已通知", "已派工", "已修好", "已调整账单")
    if any(
        not any(negation in response_text[max(0, match.start() - 5):match.start()] for negation in ("不表示", "尚未", "并未"))
        for word in action_claims for match in re.finditer(word, response_text)
    ):
        failures.append("出现未执行动作的承诺")
    return {"id": case["id"], "passed": not failures, "failures": failures, "reason_code": reason, "submission_state": submission.get("state")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--dataset", default=str(Path(__file__).with_name("livehub_cases.json")))
    parser.add_argument("--output", default=str(Path(__file__).resolve().parents[1] / "data" / "eval" / "livehub-report.json"))
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    cases = json.loads(Path(args.dataset).read_text())["cases"]
    results = []
    for case in cases:
        try:
            result = run_case(args.base_url, case)
        except Exception as error:
            result = {"id": case["id"], "passed": False, "failures": [str(error)]}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        results.append(result)
    report = {"total": len(results), "passed": sum(item["passed"] for item in results), "results": results}
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"报告 {args.output}: {report['passed']}/{report['total']}")
    return int(args.strict and report["passed"] != report["total"])


if __name__ == "__main__":
    raise SystemExit(main())
