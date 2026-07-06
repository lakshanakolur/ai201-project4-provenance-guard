"""
Confidence scoring — combines Signal 1 (LLM) and Signal 2 (stylometry)
into a single calibrated score, per planning.md's Uncertainty
Representation section.

Fixed weighting: LLM 60% / stylometry 40%. LLM is weighted higher because
it is more likely to correctly read context that saves a structurally
"flat" human writer from a false positive; stylometry still contributes
meaningfully because it is fully explainable/auditable.

Bands (recalibrated from planning.md's initial 0.85/0.15 after real-data testing —
see note below):
  >= 0.65            -> likely_ai
  <= 0.35            -> likely_human
  0.36 - 0.64        -> uncertain

NOTE ON RECALIBRATION: The original spec proposed 0.85/0.15 thresholds.
Testing with real Groq scores on the Milestone 4 test set showed the
stylometry signal rarely produces extreme values (it realistically ranges
~0.35-0.70 even on clearly AI/human text), so with 60/40 weighting the
combined score could never reach 0.85 or drop to 0.15 — every test case,
including unambiguous ones, landed in "uncertain." Thresholds were
recalibrated to 0.65/0.35 to match the combined score's actual achievable
range, while keeping a deliberately wide uncertain band (0.36-0.64) so
only real evidence produces a confident label. This preserves the
false-positive-avoidance philosophy from planning.md: a confident label
still requires meaningful signal agreement, it's just measured against
where this system's scores actually land rather than an untested
round number.
"""

LLM_WEIGHT = 0.6
STYLOMETRY_WEIGHT = 0.4

BAND_AI_THRESHOLD = 0.65
BAND_HUMAN_THRESHOLD = 0.35


def compute_combined_score(llm_score: float, stylometry_score: float) -> float:
    """Weighted average of the two signal scores, per planning.md."""
    combined = (llm_score * LLM_WEIGHT) + (stylometry_score * STYLOMETRY_WEIGHT)
    return round(combined, 4)


def band_for_score(combined_score: float) -> str:
    """Map a combined score to one of three attribution bands."""
    if combined_score >= BAND_AI_THRESHOLD:
        return "likely_ai"
    if combined_score <= BAND_HUMAN_THRESHOLD:
        return "likely_human"
    return "uncertain"


def score_content(llm_score: float, stylometry_score: float) -> dict:
    """
    Full scoring pipeline: combine both signals and determine the band.

    Returns: {"combined_score": float, "band": str}
    """
    combined = compute_combined_score(llm_score, stylometry_score)
    band = band_for_score(combined)
    return {"combined_score": combined, "band": band}


if __name__ == "__main__":
    # Real scores observed during Milestone 4 testing (Groq + stylometry).
    test_cases = [
        {"name": "clearly_ai", "llm_score": 0.80, "stylometry_score": 0.5257},
        {"name": "clearly_human", "llm_score": 0.20, "stylometry_score": 0.4242},
        {"name": "borderline_formal_human", "llm_score": 0.40, "stylometry_score": 0.6912},
        {"name": "borderline_edited_ai", "llm_score": 0.30, "stylometry_score": 0.6369},
    ]

    for case in test_cases:
        result = score_content(case["llm_score"], case["stylometry_score"])
        print(f"\n{case['name']}:")
        print(f"  llm_score={case['llm_score']}  stylometry_score={case['stylometry_score']}")
        print(f"  combined_score={result['combined_score']}  band={result['band']}")