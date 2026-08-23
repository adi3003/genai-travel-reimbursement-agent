"""Travel Reimbursement Approval Agent -- supporting modules.

policy.py      Appendix A policy, structured + get_policy_rule()
claims.py      Appendix B sample claims
tools.py       7 deterministic tool functions + Groq function-calling schemas
schemas.py     Pydantic output contract (ClaimDecision)
guardrails.py  post-LLM deterministic rule enforcement (can only tighten, never loosen)
agent.py       the agent loop: Groq + tool-calling + retries + fallbacks
dashboard.py   results table + charts
"""
