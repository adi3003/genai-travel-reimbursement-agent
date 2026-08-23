"""
Agentic loop for a single claim: the LLM sees the claim, decides which
policy tools to call, sees the results, and eventually calls
`submit_decision` (itself a tool call, so its arguments are guaranteed to
be schema-valid JSON rather than a hand-formatted text blob).

Reliability layers, in the order they trigger:
  1. Tool-call argument errors            -> caught, error fed back to the LLM, retried
  2. Iteration cap                        -> forces MANUAL_REVIEW instead of looping forever
  3. Groq API errors (timeout/5xx/limit)  -> short retry with backoff, then MANUAL_REVIEW
  4. submit_decision args fail Pydantic   -> re-prompt once with the validation error, then MANUAL_REVIEW
  5. Deterministic guardrails (guardrails.py) -> re-checked no matter what the LLM decided
"""

import json
import os
import time

from groq import Groq
from pydantic import ValidationError

from .claims import total_claimed
from .policy import DECISION_GUIDANCE
from .schemas import ClaimDecision
from .tools import TOOL_REGISTRY, TOOL_SCHEMAS, SUBMIT_DECISION_SCHEMA
from .guardrails import apply_guardrails

MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
# A claim with N line items can need up to ~2N tool calls (one category check
# and one per-diem/receipt check per item) plus a final submit_decision call.
# The largest sample claim has 4 items, so give real headroom above that
# rather than tuning to the exact minimum -- claims added later may have more
# items than these 5 samples do.
MAX_TOOL_ITERATIONS = 14
MAX_API_RETRIES = 3

SYSTEM_PROMPT = f"""You are a travel reimbursement approval agent. You evaluate one claim \
at a time against company policy and must ground every decision in policy tool results, \
never in assumptions.

Decision guidance:
{DECISION_GUIDANCE}

Rules for how you work:
- Call tools to check category eligibility, per-diem limits, receipt requirements, \
airfare class, approval tier, and submission timing before deciding. Do not skip checks \
because a claim "looks" compliant.
- The claim may have several line items. When multiple independent checks are needed \
(e.g. category eligibility for every item), call all of those tools together in the \
same turn rather than one at a time across separate turns -- you have a limited number \
of turns, and batching independent checks saves that budget for claims with many items.
- If any tool result signals requires_manual_review, or if information is missing, \
ambiguous, or conflicting, prefer MANUAL_REVIEW over forcing a decision.
- When you are done gathering information, call submit_decision exactly once with your \
final structured answer. Do not include any other text in that turn.
- approved_amount + deducted_amount should reconcile against the claim total where possible.
- policy_refs should list every POL-* rule id that influenced your decision.
- confidence is your own calibrated 0.0-1.0 estimate -- be honest, do not default to 1.0."""


def _claim_to_prompt(claim: dict) -> str:
    lines = [
        f"claim_id: {claim['claim_id']}",
        f"employee: {claim['employee']}",
        f"purpose: {claim['purpose']}",
        f"trip_start: {claim['trip_start']}  trip_end: {claim['trip_end']}",
        f"submitted_date: {claim['submitted_date']}",
        f"total_claimed: {total_claimed(claim)}",
        "items:",
    ]
    for i, item in enumerate(claim["items"]):
        lines.append(
            f"  [{i}] category={item['category']} description={item['description']!r} "
            f"amount={item['amount']} receipt_attached={item.get('receipt_attached')}"
        )
    return "\n".join(lines)


def _call_groq_with_retry(client: Groq, messages: list, tools: list):
    last_err = None
    for attempt in range(1, MAX_API_RETRIES + 1):
        try:
            return client.chat.completions.create(
                model=MODEL, messages=messages, tools=tools,
                tool_choice="auto", temperature=0.1,
            )
        except Exception as e:  # noqa: BLE001 -- deliberately broad: network/rate-limit/5xx all land here
            last_err = e
            time.sleep(min(2 ** attempt, 8))
    raise RuntimeError(f"Groq API failed after {MAX_API_RETRIES} attempts: {last_err}")


def _fallback_decision(claim: dict, reason: str, tools_used: list) -> ClaimDecision:
    # This path means the LLM never produced a submit_decision call at all --
    # it is NOT the same as the LLM reasoning its way to MANUAL_REVIEW, and
    # should not be read as evidence the agent evaluated this claim correctly.
    # The "FALLBACK:" prefix makes that distinction visible in any report or
    # dashboard that surfaces `explanation`, instead of looking identical to
    # a genuine LLM-reasoned MANUAL_REVIEW like the ones guardrails produce.
    return ClaimDecision(
        claim_id=claim["claim_id"], decision="MANUAL_REVIEW",
        approved_amount=0.0, deducted_amount=0.0, missing_docs=[],
        policy_refs=[], confidence=0.0,
        explanation=f"FALLBACK (no LLM decision reached): {reason}",
        tools_used=tools_used,
    )


def evaluate_claim(claim: dict, client: Groq = None, verbose: bool = False) -> ClaimDecision:
    """Run the full agent loop for one claim and return a validated ClaimDecision."""
    client = client or Groq(api_key=os.environ["GROQ_API_KEY"])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _claim_to_prompt(claim)},
    ]
    all_tools = TOOL_SCHEMAS + [SUBMIT_DECISION_SCHEMA]
    tools_used = []

    for iteration in range(1, MAX_TOOL_ITERATIONS + 1):
        try:
            response = _call_groq_with_retry(client, messages, all_tools)
        except RuntimeError as e:
            return _fallback_decision(claim, str(e), tools_used)

        msg = response.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None)

        if not tool_calls:
            # Model responded with plain text instead of calling a tool -- nudge it back on track.
            messages.append({"role": "assistant", "content": msg.content or ""})
            messages.append({"role": "user", "content": (
                "Please continue by calling a policy tool, or call submit_decision "
                "if you have everything you need. Do not respond in plain text."
            )})
            continue

        messages.append({"role": "assistant", "content": msg.content, "tool_calls": tool_calls})

        submitted = None
        for call in tool_calls:
            name = call.function.name
            try:
                args = json.loads(call.function.arguments)
            except json.JSONDecodeError as e:
                messages.append({"role": "tool", "tool_call_id": call.id, "content":
                                  f"Error: could not parse arguments as JSON ({e}). Please retry with valid JSON."})
                continue

            if name == "submit_decision":
                submitted = args
                messages.append({"role": "tool", "tool_call_id": call.id, "content": "Decision received."})
                continue

            fn = TOOL_REGISTRY.get(name)
            tools_used.append(name)
            if fn is None:
                messages.append({"role": "tool", "tool_call_id": call.id,
                                  "content": f"Error: unknown tool '{name}'."})
                continue
            try:
                result = fn(**args)
            except Exception as e:  # noqa: BLE001 -- bad args from the model, feed the error back
                result = {"error": f"{type(e).__name__}: {e}"}
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})

        if submitted is not None:
            try:
                decision_dict = {**submitted, "claim_id": claim["claim_id"], "tools_used": tools_used}
                guarded = apply_guardrails(claim, decision_dict)
                guarded["tools_used"] = tools_used
                return ClaimDecision(**guarded)
            except ValidationError as e:
                messages.append({"role": "user", "content": (
                    f"Your submit_decision arguments failed validation: {e}. "
                    "Please call submit_decision again with corrected values."
                )})
                continue

    return _fallback_decision(claim, f"exceeded {MAX_TOOL_ITERATIONS} tool-call iterations without a valid decision", tools_used)


def evaluate_all(claims: list, client: Groq = None, verbose: bool = False) -> list:
    client = client or Groq(api_key=os.environ["GROQ_API_KEY"])
    results = []
    for claim in claims:
        if verbose:
            print(f"Evaluating {claim['claim_id']}...")
        results.append(evaluate_claim(claim, client=client, verbose=verbose))
    return results
