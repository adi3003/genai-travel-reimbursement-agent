"""
Offline test harness.

Validates the deterministic core -- policy tools, guardrails, and the
Pydantic output schema -- against the 5 sample claims, WITHOUT calling the
Groq API (no network, no API key, no cost). This is the part of the system
that must be exactly right regardless of what the LLM does, so it's what
gets checked automatically.

It does NOT test the LLM's own reasoning/tool-choice quality -- that needs
a live GROQ_API_KEY and is inherently non-deterministic, so it's out of
scope for an automated pass/fail script. Run the notebook itself to see the
live agent in action.

Run (from the project root):  python tests/run_tests.py
Output: outputs/test_report.json + a console summary
Exit code: 0 if everything passed, 1 if anything failed (CI-friendly).
"""

import json
import os
import sys

# tests/run_tests.py -> project root is one directory up. Adding it to
# sys.path is what makes `from src import tools` etc. resolve, regardless
# of the working directory the script is invoked from.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from pydantic import ValidationError

from src import tools
from src.claims import SAMPLE_CLAIMS, total_claimed
from src.guardrails import apply_guardrails
from src.schemas import ClaimDecision

RESULTS = []


def check(name: str, passed: bool, expected, actual, detail: str = ""):
    RESULTS.append({
        "test": name, "passed": bool(passed),
        "expected": expected, "actual": actual, "detail": detail,
    })


def run():
    claims_by_id = {c["claim_id"]: c for c in SAMPLE_CLAIMS}

    # 1. Tool registry / schema stay in sync (catches a forgotten schema entry
    #    when a new tool function is added).
    check("tool_schema_count_is_7", len(tools.TOOL_SCHEMAS) == 7, 7, len(tools.TOOL_SCHEMAS))
    schema_names = sorted(t["function"]["name"] for t in tools.TOOL_SCHEMAS)
    registry_names = sorted(tools.TOOL_REGISTRY.keys())
    check("tool_schema_matches_registry", schema_names == registry_names, registry_names, schema_names)

    # 2. Claim totals sanity (catches a typo in claims.py amounts).
    expected_totals = {"CLM-001": 1110.00, "CLM-002": 380.00, "CLM-003": 940.00,
                        "CLM-004": 3000.00, "CLM-005": 220.00}
    for cid, expected in expected_totals.items():
        actual = total_claimed(claims_by_id[cid])
        check(f"{cid}_total_claimed_matches_appendix_b", abs(actual - expected) < 0.01, expected, actual)

    # 3. Category eligibility (POL-CAT-01 / 02).
    check("category_spa_ineligible", tools.check_category_eligibility("spa")["eligible"] is False,
          False, tools.check_category_eligibility("spa")["eligible"])
    check("category_minibar_ineligible", tools.check_category_eligibility("minibar")["eligible"] is False,
          False, tools.check_category_eligibility("minibar")["eligible"])
    check("category_airfare_eligible", tools.check_category_eligibility("airfare")["eligible"] is True,
          True, tools.check_category_eligibility("airfare")["eligible"])
    check("category_meals_eligible", tools.check_category_eligibility("meals")["eligible"] is True,
          True, tools.check_category_eligibility("meals")["eligible"])

    # 4. Per-diem cap (POL-PD-02): CLM-003 lodging is $500 for 2 nights vs $200/night cap -> $100 excess.
    pd = tools.check_per_diem_limit("lodging", 500.0, 2)
    check("clm003_lodging_excess_is_100", pd["excess_amount"] == 100.0, 100.0, pd["excess_amount"])
    check("clm003_lodging_over_cap", pd["within_limit"] is False, False, pd["within_limit"])

    # 5. Receipt requirement (POL-RCT-01/02): CLM-005 meals >$25, no receipt.
    rct = tools.check_receipt_requirement("meals", 220.0, receipt_attached=False)
    check("clm005_receipt_required", rct["receipt_required"] is True, True, rct["receipt_required"])
    check("clm005_missing_receipt_flagged", rct["requires_manual_review"] is True, True, rct["requires_manual_review"])

    # 6. Airfare class inference (POL-AIR-01).
    air_biz = tools.check_airfare_class("Business-class international airfare")
    check("clm004_business_airfare_detected", air_biz["requires_manual_review"] is True,
          True, air_biz["requires_manual_review"])
    air_econ = tools.check_airfare_class("Round-trip economy airfare")
    check("clm001_economy_airfare_clear", air_econ["requires_manual_review"] is False,
          False, air_econ["requires_manual_review"])

    # 7. Approval tier (POL-APR-01/02/03).
    tier_high = tools.check_approval_tier(3000.0)
    check("clm004_total_forces_manual_review", tier_high["requires_manual_review"] is True,
          True, tier_high["requires_manual_review"])
    tier_mid = tools.check_approval_tier(1110.0)
    check("clm001_total_manager_tier_no_forced_review", tier_mid["requires_manual_review"] is False,
          False, tier_mid["requires_manual_review"])

    # 8. Submission window (POL-TIME-01) -- CLM-001 is on time; a synthetic 44-day gap is late.
    window_ok = tools.check_submission_window("2026-06-12", "2026-06-20")
    check("clm001_submitted_within_window", window_ok["within_window"] is True, True, window_ok["within_window"])
    window_late = tools.check_submission_window("2026-06-01", "2026-07-15")
    check("synthetic_late_submission_flagged", window_late["requires_manual_review"] is True,
          True, window_late["requires_manual_review"])

    # 9. Guardrails end-to-end: feed every claim a deliberately-wrong "always APPROVE"
    #    LLM decision and confirm the guardrail layer forces exactly the right claims to review.
    expected_forced_review = {"CLM-001": False, "CLM-002": False, "CLM-003": False,
                               "CLM-004": True, "CLM-005": True}
    for cid, should_force in expected_forced_review.items():
        claim = claims_by_id[cid]
        fake_decision = {"decision": "APPROVE", "approved_amount": total_claimed(claim),
                          "deducted_amount": 0.0, "missing_docs": [], "policy_refs": [],
                          "confidence": 0.95, "explanation": "deliberately wrong test input"}
        guarded = apply_guardrails(claim, fake_decision)
        actually_forced = guarded["decision"] == "MANUAL_REVIEW"
        check(f"{cid}_guardrail_override_correct", actually_forced == should_force,
              should_force, actually_forced, detail="; ".join(guarded["guardrail_overrides"]))

    # 10. Pydantic output schema.
    clamped = ClaimDecision(claim_id="X", decision="APPROVE", approved_amount=10,
                             deducted_amount=0, confidence=1.4, explanation="t")
    check("schema_confidence_clamps_above_1", clamped.confidence == 1.0, 1.0, clamped.confidence)

    rejected_invalid_enum = False
    try:
        ClaimDecision(claim_id="X", decision="NOT_A_REAL_DECISION", approved_amount=0,
                      deducted_amount=0, confidence=0.5, explanation="t")
    except ValidationError:
        rejected_invalid_enum = True
    check("schema_rejects_invalid_decision_value", rejected_invalid_enum, True, rejected_invalid_enum)


if __name__ == "__main__":
    run()
    passed = sum(1 for r in RESULTS if r["passed"])
    failed = len(RESULTS) - passed

    report = {"summary": {"total": len(RESULTS), "passed": passed, "failed": failed}, "results": RESULTS}

    outputs_dir = os.path.join(PROJECT_ROOT, "outputs")
    os.makedirs(outputs_dir, exist_ok=True)
    out_path = os.path.join(outputs_dir, "test_report.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)

    print(f"{passed}/{len(RESULTS)} tests passed.\n")
    if failed:
        print("FAILED:")
        for r in RESULTS:
            if not r["passed"]:
                extra = f" ({r['detail']})" if r["detail"] else ""
                print(f"  - {r['test']}: expected {r['expected']!r}, got {r['actual']!r}{extra}")
        print()
    print(f"Full report written to {out_path}")
    sys.exit(1 if failed else 0)
