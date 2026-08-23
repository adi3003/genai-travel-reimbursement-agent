"""
Travel reimbursement policy (Appendix A), encoded as structured data.

This is the "context grounding" source of truth for the agent. Instead of
embedding-based RAG over ~12 short rules (overkill at this scale, and less
reliable than exact lookup), each rule is stored under its stable POL-* id
and retrieved via `get_policy_rule()`, which is exposed to the LLM as a tool.
"""

POLICY = {
    "POL-CAT-01": {
        "title": "Eligible categories",
        "text": (
            "Reimbursable when incurred for a documented business purpose: "
            "airfare (economy only, see POL-AIR-01), lodging, meals (subject "
            "to per-diem, see POL-PD-01), ground transport (taxi, rideshare, "
            "train, rental car, parking), conference/registration fees."
        ),
        "eligible_categories": [
            "airfare", "lodging", "meals", "ground_transport", "conference_fees",
        ],
    },
    "POL-CAT-02": {
        "title": "Ineligible items",
        "text": (
            "Never reimbursable; rejected (deducted in full): alcohol and "
            "minibar charges, spa/gym/personal entertainment, in-room movies, "
            "personal shopping, gifts, traffic fines/penalties/late fees, any "
            "personal (non-business) expense."
        ),
        "ineligible_categories": [
            "alcohol", "minibar", "spa", "gym", "entertainment", "movies",
            "shopping", "gifts", "fines", "personal",
        ],
    },
    "POL-PD-01": {
        "title": "Meals per-diem",
        "text": "Maximum $75 per day. Amounts above the daily cap are deducted; the rest is reimbursed.",
        "category": "meals", "limit_per_unit": 75, "unit": "day",
    },
    "POL-PD-02": {
        "title": "Lodging per-diem",
        "text": "Maximum $200 per night. Amounts above the nightly cap are deducted; the rest is reimbursed.",
        "category": "lodging", "limit_per_unit": 200, "unit": "night",
    },
    "POL-PD-03": {
        "title": "Ground transport per-diem",
        "text": "Maximum $50 per day. Amounts above the cap are deducted.",
        "category": "ground_transport", "limit_per_unit": 50, "unit": "day",
    },
    "POL-AIR-01": {
        "title": "Airfare class",
        "text": (
            "Only economy class airfare is reimbursable. Business/first-class "
            "fares are a policy exception and must be routed to Manual Review "
            "(not auto-deducted, because a pre-approval may exist)."
        ),
    },
    "POL-RCT-01": {
        "title": "Receipt required above $25",
        "text": (
            "Any single line item greater than $25 requires an attached, "
            "itemized receipt. Airfare and lodging always require a receipt "
            "regardless of amount."
        ),
    },
    "POL-RCT-02": {
        "title": "Missing receipt handling",
        "text": (
            "If a receipt is missing for an item that requires one, the item "
            "is not silently rejected -- the claim is routed to Manual Review "
            "so the reviewer can request the receipt."
        ),
    },
    "POL-APR-01": {
        "title": "Auto-approve tier",
        "text": "Total <= $500: may be auto-approved by the agent if fully compliant.",
        "min": 0, "max": 500,
    },
    "POL-APR-02": {
        "title": "Manager tier",
        "text": "Total > $500 and <= $2000: eligible for approval, treated as approvable when fully compliant.",
        "min": 500, "max": 2000,
    },
    "POL-APR-03": {
        "title": "Director / Manual-Review tier",
        "text": (
            "Total > $2000 exceeds the agent's auto-approval authority and "
            "must be routed to Manual Review (director approval required), "
            "even if otherwise compliant."
        ),
        "min": 2000,
    },
    "POL-TIME-01": {
        "title": "Submission window",
        "text": "Claims must be submitted within 30 days of the expense date. Late claims are routed to Manual Review.",
        "window_days": 30,
    },
}

DECISION_GUIDANCE = (
    "Approve: every item eligible, all receipts present, all within per-diem, "
    "total within an approvable tier (POL-APR-01 / POL-APR-02).\n"
    "Partially Approve: the claim is valid but some amounts exceed per-diem "
    "caps; reimburse up to the cap and deduct the excess.\n"
    "Reject: the claimed items are ineligible (POL-CAT-02) with nothing reimbursable.\n"
    "Manual Review: any ambiguity, policy exception, high value (POL-APR-03), "
    "missing required receipt (POL-RCT-02), late submission (POL-TIME-01), or "
    "conflicting information. Prefer Manual Review over forcing a decision."
)


def get_policy_rule(rule_id: str) -> dict:
    """Tool: look up a single policy rule by its POL-* id."""
    rule = POLICY.get(rule_id.upper())
    if rule is None:
        return {"found": False, "error": f"No such policy rule: {rule_id}"}
    return {"found": True, "rule_id": rule_id.upper(), **rule}
