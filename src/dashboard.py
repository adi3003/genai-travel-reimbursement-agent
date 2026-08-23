"""Minimal, data-driven results dashboard: decision breakdown + $ chart + results table."""

from collections import Counter

import matplotlib.pyplot as plt
import pandas as pd


DECISION_COLORS = {
    "APPROVE": "#1D9E75", "PARTIAL_APPROVE": "#BA7517",
    "REJECT": "#A32D2D", "MANUAL_REVIEW": "#534AB7",
}


def results_to_dataframe(results: list) -> pd.DataFrame:
    rows = [r.model_dump() for r in results]
    df = pd.DataFrame(rows)
    cols = ["claim_id", "decision", "approved_amount", "deducted_amount",
            "confidence", "policy_refs", "missing_docs", "explanation", "tools_used"]
    return df[[c for c in cols if c in df.columns]]


def plot_dashboard(results: list):
    df = results_to_dataframe(results)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))

    # Decision breakdown
    counts = Counter(df["decision"])
    labels = list(counts.keys())
    values = [counts[l] for l in labels]
    colors = [DECISION_COLORS.get(l, "#888887") for l in labels]
    axes[0].bar(labels, values, color=colors)
    axes[0].set_title("Decision breakdown")
    axes[0].set_ylabel("Number of claims")
    for i, v in enumerate(values):
        axes[0].text(i, v + 0.03, str(v), ha="center")

    # Approved vs deducted amount per claim
    x = range(len(df))
    axes[1].bar(x, df["approved_amount"], label="Approved", color="#1D9E75")
    axes[1].bar(x, df["deducted_amount"], bottom=df["approved_amount"], label="Deducted", color="#A32D2D")
    axes[1].set_xticks(list(x))
    axes[1].set_xticklabels(df["claim_id"], rotation=0)
    axes[1].set_title("Approved vs deducted amount per claim")
    axes[1].set_ylabel("USD")
    axes[1].legend()

    plt.tight_layout()
    return fig


def render_results_table(results: list):
    """Styled HTML table -- doubles as the minimal results UI (screenshot this cell's output)."""
    df = results_to_dataframe(results)

    def _style_decision(val):
        color = DECISION_COLORS.get(val, "#444")
        return f"background-color: {color}22; color: {color}; font-weight: 600;"

    styler = df.style
    # Styler.applymap was removed in newer pandas -- use .map if available,
    # fall back to .applymap on older pandas so this works either way.
    apply_fn = getattr(styler, "map", None) or styler.applymap
    styled = (
        apply_fn(_style_decision, subset=["decision"])
        .format({"approved_amount": "${:,.2f}", "deducted_amount": "${:,.2f}", "confidence": "{:.2f}"})
        .set_properties(**{"text-align": "left"})
        .set_table_styles([{"selector": "th", "props": [("text-align", "left")]}])
    )
    return styled