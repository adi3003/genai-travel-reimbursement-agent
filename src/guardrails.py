"""
Deterministic guardrail layer.

The LLM is good at combining ambiguous, qualitative signals but is not
trustworthy as the sole enforcer of hard numeric/policy thresholds in a
finance-adjacent workflow. This module re-checks the small set of
non-negotiable rules in plain Python *after* the agent proposes a decision,
and overrides to MANUAL_REVIEW if the LLM missed one. Nothing here can
"un-flag" a claim the LLM already sent to Manual Review -- it can only
tighten, never loosen.
"""

from . import tools


def apply_guardrails(claim: dict, decision: dict) -> dict:
    """
    decision: a dict matching the ClaimDecision fields (pre-validation is
    fine; this function is defensive about missing/odd values).
    Returns a new dict with `decision`, `confidence`, `policy_refs`,
    `explanation` possibly adjusted, plus a `guardrail_overrides` list.
    """
    out = dict(decision)
    overrides = []

    total = sum(item["amount"] for item in claim["items"])

    # Every check below is evaluated independently and recorded if it fires,
    # regardless of whether an earlier check already flipped the decision --
    # a claim with three separate Manual Review triggers should show all
    # three in the audit trail, not just whichever ran first.

    # POL-APR-03 -- total above the director tier is ALWAYS Manual Review.
    tier = tools.check_approval_tier(total)
    if tier["requires_manual_review"]:
        overrides.append(f"Total ${total:,.2f} exceeds $2000 (POL-APR-03) -- forced to MANUAL_REVIEW.")
        out["decision"] = "MANUAL_REVIEW"

    # POL-AIR-01 -- business/first class airfare is always Manual Review.
    for item in claim["items"]:
        if item["category"] == "airfare":
            air = tools.check_airfare_class(item["description"])
            if air["requires_manual_review"]:
                overrides.append("Airfare line item looks business/first class (POL-AIR-01) -- forced to MANUAL_REVIEW.")
                out["decision"] = "MANUAL_REVIEW"

    # POL-RCT-02 -- missing a required receipt is always Manual Review.
    for item in claim["items"]:
        rct = tools.check_receipt_requirement(item["category"], item["amount"], item.get("receipt_attached", False))
        if rct["requires_manual_review"]:
            overrides.append(f"Missing required receipt for '{item['description']}' (POL-RCT-02) -- forced to MANUAL_REVIEW.")
            out["decision"] = "MANUAL_REVIEW"

    # POL-TIME-01 -- late submission is always Manual Review.
    window = tools.check_submission_window(claim["trip_end"], claim["submitted_date"])
    if window["requires_manual_review"]:
        overrides.append(f"Submitted {window['days_elapsed']} days after trip end (>30, POL-TIME-01) -- forced to MANUAL_REVIEW.")
        out["decision"] = "MANUAL_REVIEW"

    # Low self-reported confidence is a cheap uncertainty signal worth acting on.
    confidence = out.get("confidence", 0.0) or 0.0
    if confidence < 0.6 and out.get("decision") == "APPROVE":
        overrides.append(f"LLM confidence {confidence:.2f} < 0.6 on an APPROVE -- forced to MANUAL_REVIEW.")
        out["decision"] = "MANUAL_REVIEW"

    if overrides:
        out["explanation"] = (out.get("explanation", "") + " | Guardrail overrides: " + " ".join(overrides)).strip()
        out["confidence"] = min(confidence, 0.5)
    out["guardrail_overrides"] = overrides
    return out
