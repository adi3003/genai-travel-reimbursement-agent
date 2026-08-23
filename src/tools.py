"""
Deterministic tool functions the LLM agent can call, plus the JSON-schema
definitions Groq's function-calling API needs to know they exist.

Each function is pure and independently testable (no LLM involved) -- this
is what "reliability" in the eval criteria is actually asking for: the
tools give ground truth, the LLM's job is to decide when to call them and
how to combine the results, not to compute limits from memory.
"""

import re
from datetime import date, datetime

from .policy import POLICY, get_policy_rule

BUSINESS_CLASS_KEYWORDS = ["business-class", "business class", "first-class", "first class"]


def lookup_policy_rule(rule_id: str) -> dict:
    """Retrieve the text of a specific POL-* policy rule."""
    return get_policy_rule(rule_id)


def check_category_eligibility(category: str) -> dict:
    """Check whether an expense category is reimbursable at all."""
    cat = category.strip().lower().replace(" ", "_")
    cat01 = POLICY["POL-CAT-01"]
    cat02 = POLICY["POL-CAT-02"]
    if cat in cat01["eligible_categories"]:
        return {"category": cat, "eligible": True, "policy_ref": "POL-CAT-01"}
    if cat in cat02["ineligible_categories"]:
        return {"category": cat, "eligible": False, "policy_ref": "POL-CAT-02"}
    return {"category": cat, "eligible": None, "policy_ref": None,
            "note": "Category not explicitly listed in policy; use judgement / Manual Review."}


def check_per_diem_limit(category: str, amount: float, units: float = 1) -> dict:
    """
    Check a category-capped amount (meals/day, lodging/night, ground
    transport/day) against its per-diem limit. `units` = number of
    days/nights the amount covers.
    """
    cat = category.strip().lower().replace(" ", "_")
    rule_map = {"meals": "POL-PD-01", "lodging": "POL-PD-02", "ground_transport": "POL-PD-03"}
    if cat not in rule_map:
        return {"category": cat, "applicable": False,
                "note": "No per-diem cap applies to this category."}
    rule_id = rule_map[cat]
    rule = POLICY[rule_id]
    cap_total = round(rule["limit_per_unit"] * max(units, 1), 2)
    excess = round(max(amount - cap_total, 0), 2)
    return {
        "category": cat, "applicable": True, "policy_ref": rule_id,
        "cap_per_unit": rule["limit_per_unit"], "units": units,
        "cap_total": cap_total, "claimed_amount": amount,
        "within_limit": amount <= cap_total, "excess_amount": excess,
    }


def check_receipt_requirement(category: str, amount: float, receipt_attached: bool) -> dict:
    """Check POL-RCT-01/02: is a receipt required, and if so, is it present?"""
    cat = category.strip().lower().replace(" ", "_")
    required = amount > 25 or cat in ("airfare", "lodging")
    violation = required and not receipt_attached
    return {
        "category": cat, "amount": amount, "receipt_required": required,
        "receipt_attached": receipt_attached,
        "policy_ref": "POL-RCT-02" if violation else "POL-RCT-01",
        "requires_manual_review": violation,
    }


def check_airfare_class(description: str) -> dict:
    """Check POL-AIR-01: does this airfare line item look like business/first class?"""
    desc = description.lower()
    is_premium = any(kw in desc for kw in BUSINESS_CLASS_KEYWORDS)
    return {
        "description": description,
        "inferred_class": "business_or_first" if is_premium else "economy",
        "policy_ref": "POL-AIR-01",
        "requires_manual_review": is_premium,
    }


def check_approval_tier(total_amount: float) -> dict:
    """Check POL-APR-01/02/03: which approval tier does the claim total fall into?"""
    if total_amount <= 500:
        tier, rule_id, manual_review = "auto_approve", "POL-APR-01", False
    elif total_amount <= 2000:
        tier, rule_id, manual_review = "manager_approvable", "POL-APR-02", False
    else:
        tier, rule_id, manual_review = "director_manual_review", "POL-APR-03", True
    return {
        "total_amount": total_amount, "tier": tier,
        "policy_ref": rule_id, "requires_manual_review": manual_review,
    }


def check_submission_window(trip_end_date: str, submitted_date: str) -> dict:
    """Check POL-TIME-01: was the claim submitted within 30 days of the trip end date?"""
    end = datetime.strptime(trip_end_date, "%Y-%m-%d").date()
    submitted = datetime.strptime(submitted_date, "%Y-%m-%d").date()
    days_elapsed = (submitted - end).days
    window = POLICY["POL-TIME-01"]["window_days"]
    return {
        "trip_end_date": trip_end_date, "submitted_date": submitted_date,
        "days_elapsed": days_elapsed, "window_days": window,
        "within_window": days_elapsed <= window,
        "policy_ref": "POL-TIME-01", "requires_manual_review": days_elapsed > window,
    }


# --- Python callable registry, keyed by the name the LLM will call ---
TOOL_REGISTRY = {
    "lookup_policy_rule": lookup_policy_rule,
    "check_category_eligibility": check_category_eligibility,
    "check_per_diem_limit": check_per_diem_limit,
    "check_receipt_requirement": check_receipt_requirement,
    "check_airfare_class": check_airfare_class,
    "check_approval_tier": check_approval_tier,
    "check_submission_window": check_submission_window,
}

# --- Groq / OpenAI-style function-calling schemas ---
TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "lookup_policy_rule",
        "description": "Retrieve the full text of a specific travel reimbursement policy rule by its POL-* id.",
        "parameters": {"type": "object", "properties": {
            "rule_id": {"type": "string", "description": "e.g. POL-PD-01, POL-APR-03"}},
            "required": ["rule_id"]},
    }},
    {"type": "function", "function": {
        "name": "check_category_eligibility",
        "description": "Check whether an expense category is reimbursable at all under POL-CAT-01/02.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string", "description": "e.g. airfare, meals, spa, minibar"}},
            "required": ["category"]},
    }},
    {"type": "function", "function": {
        "name": "check_per_diem_limit",
        "description": "Check a meals/lodging/ground_transport amount against its per-diem cap (POL-PD-01/02/03).",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string"},
            "amount": {"type": "number", "description": "Total claimed amount for this line item"},
            "units": {"type": "number", "description": "Number of days (meals/ground transport) or nights (lodging) the amount covers"},
        }, "required": ["category", "amount", "units"]},
    }},
    {"type": "function", "function": {
        "name": "check_receipt_requirement",
        "description": "Check whether a receipt was required for a line item and whether it's missing (POL-RCT-01/02).",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string"},
            "amount": {"type": "number"},
            "receipt_attached": {"type": "boolean"},
        }, "required": ["category", "amount", "receipt_attached"]},
    }},
    {"type": "function", "function": {
        "name": "check_airfare_class",
        "description": "Infer whether an airfare line item is economy vs business/first class from its description (POL-AIR-01).",
        "parameters": {"type": "object", "properties": {
            "description": {"type": "string"}}, "required": ["description"]},
    }},
    {"type": "function", "function": {
        "name": "check_approval_tier",
        "description": "Check which approval tier a claim's total falls into (POL-APR-01/02/03).",
        "parameters": {"type": "object", "properties": {
            "total_amount": {"type": "number"}}, "required": ["total_amount"]},
    }},
    {"type": "function", "function": {
        "name": "check_submission_window",
        "description": "Check whether the claim was submitted within the 30-day policy window (POL-TIME-01).",
        "parameters": {"type": "object", "properties": {
            "trip_end_date": {"type": "string", "description": "YYYY-MM-DD"},
            "submitted_date": {"type": "string", "description": "YYYY-MM-DD"},
        }, "required": ["trip_end_date", "submitted_date"]},
    }},
]

# The LLM's final answer is ALSO a tool call -- this guarantees schema-valid
# JSON arguments (Groq enforces the function's parameter schema) instead of
# trusting the model to hand-format a raw JSON blob in free text.
SUBMIT_DECISION_SCHEMA = {"type": "function", "function": {
    "name": "submit_decision",
    "description": "Submit your final structured decision for this claim. Call this exactly once, after you have gathered enough tool results to decide.",
    "parameters": {"type": "object", "properties": {
        "decision": {"type": "string", "enum": ["APPROVE", "PARTIAL_APPROVE", "REJECT", "MANUAL_REVIEW"]},
        "approved_amount": {"type": "number"},
        "deducted_amount": {"type": "number"},
        "missing_docs": {"type": "array", "items": {"type": "string"}},
        "policy_refs": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number", "description": "0.0 to 1.0"},
        "explanation": {"type": "string"},
    }, "required": ["decision", "approved_amount", "deducted_amount", "missing_docs",
                     "policy_refs", "confidence", "explanation"]},
}}
