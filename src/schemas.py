"""Structured output contract for every claim decision."""

from typing import List, Literal
from pydantic import BaseModel, Field


class ClaimDecision(BaseModel):
    claim_id: str
    decision: Literal["APPROVE", "PARTIAL_APPROVE", "REJECT", "MANUAL_REVIEW"]
    approved_amount: float
    deducted_amount: float
    missing_docs: List[str] = Field(default_factory=list)
    policy_refs: List[str] = Field(default_factory=list)
    confidence: float
    explanation: str
    tools_used: List[str] = Field(default_factory=list)

    def model_post_init(self, __context) -> None:
        # Clamp confidence defensively -- an LLM can return 1.2 or -0.1.
        object.__setattr__(self, "confidence", max(0.0, min(1.0, self.confidence)))
