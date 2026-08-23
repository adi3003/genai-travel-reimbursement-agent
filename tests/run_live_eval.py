"""
Live evaluation script -- the counterpart to tests/run_tests.py.

run_tests.py checks the deterministic core (tools/guardrails/schema) with
NO network calls. This script does the opposite: it calls the real Groq
agent on all 5 sample claims and checks the LLM's actual decisions against
the expected outcome for each claim (per Appendix B), plus reports exactly
which tools the LLM chose to call.

This is what proves the "agentic" part of the assignment actually works --
not just the guardrail net underneath it.

Requires a real GROQ_API_KEY in .env. Costs a handful of free-tier API calls.

Run (from the project root):  python tests/run_live_eval.py
Output: outputs/live_eval_report.json + a console summary
Exit code: 0 if every claim landed on its expected decision, 1 otherwise.
"""

import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

if not os.environ.get("GROQ_API_KEY"):
    raise SystemExit(
        "GROQ_API_KEY not set. Copy .env.example to .env and add your key "
        "(free tier: https://console.groq.com)."
    )

from groq import Groq
from src.agent import evaluate_all
from src.claims import SAMPLE_CLAIMS, total_claimed

# Expected decision per claim, per Appendix B (see the assignment PDF).
# approved_amount/deducted_amount are checked with tolerance, not exact
# equality -- the LLM's arithmetic phrasing can legitimately vary by a
# few cents depending on rounding order, and MANUAL_REVIEW claims often
# report 0 approved until a human resolves them, which is correct behavior,
# not a bug.
EXPECTED = {
    "CLM-001": {"decision": "APPROVE"},
    "CLM-002": {"decision": "REJECT", "approved_amount": 0.0},
    "CLM-003": {"decision": "PARTIAL_APPROVE", "deducted_amount": 100.0},
    "CLM-004": {"decision": "MANUAL_REVIEW"},
    "CLM-005": {"decision": "MANUAL_REVIEW"},
}


def run():
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    print(f"Calling Groq for {len(SAMPLE_CLAIMS)} claims (model: "
          f"{os.environ.get('GROQ_MODEL', 'openai/gpt-oss-120b')})...\n")
    results = evaluate_all(SAMPLE_CLAIMS, client=client, verbose=True)

    rows = []
    all_ok = True
    for r in results:
        d = r.model_dump()
        expected = EXPECTED.get(d["claim_id"], {})
        # A FALLBACK explanation means the LLM never called submit_decision --
        # the loop ran out of turns and defaulted to MANUAL_REVIEW. That is
        # not the agent reasoning correctly, even when it happens to match
        # the expected decision, so it must never count as a pass.
        is_fallback = d["explanation"].startswith("FALLBACK")
        decision_ok = (d["decision"] == expected.get("decision")) and not is_fallback
        amount_ok = True
        if "approved_amount" in expected:
            amount_ok = abs(d["approved_amount"] - expected["approved_amount"]) < 1.0
        if "deducted_amount" in expected:
            amount_ok = amount_ok and abs(d["deducted_amount"] - expected["deducted_amount"]) < 1.0
        ok = decision_ok and amount_ok and not is_fallback
        all_ok = all_ok and ok

        rows.append({
            "claim_id": d["claim_id"],
            "expected_decision": expected.get("decision"),
            "actual_decision": d["decision"],
            "decision_match": decision_ok,
            "amounts_match": amount_ok,
            "is_fallback": is_fallback,
            "approved_amount": d["approved_amount"],
            "deducted_amount": d["deducted_amount"],
            "confidence": d["confidence"],
            "tools_used": d["tools_used"],
            "policy_refs": d["policy_refs"],
            "explanation": d["explanation"],
        })

    report = {
        "summary": {
            "total_claims": len(rows),
            "matched_expected_decision": sum(1 for r in rows if r["decision_match"]),
            "all_passed": all_ok,
        },
        "results": rows,
    }

    outputs_dir = os.path.join(PROJECT_ROOT, "outputs")
    os.makedirs(outputs_dir, exist_ok=True)
    out_path = os.path.join(outputs_dir, "live_eval_report.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)

    print("\n" + "=" * 70)
    for r in rows:
        if r["is_fallback"]:
            mark = "FAIL (fallback, no real decision)"
        else:
            mark = "PASS" if r["decision_match"] and r["amounts_match"] else "FAIL"
        print(f"[{mark}] {r['claim_id']}: expected={r['expected_decision']:<16} "
              f"actual={r['actual_decision']:<16} tools_used={r['tools_used']}")
    print("=" * 70)
    print(f"\n{report['summary']['matched_expected_decision']}/{len(rows)} claims "
          f"landed on the expected decision.")
    print(f"Full report written to {out_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(run())
