"""
Signal 2: Stylometric heuristics (pure Python).

Per planning.md: computes structural/statistical properties of text that
differ between human and AI writing. AI text tends toward uniformity
(consistent sentence lengths, repeated vocabulary, "correct"/formal
punctuation); human text tends to be more variable (mixed sentence
lengths, more diverse vocabulary, informal markers like contractions,
ALL CAPS, multiple punctuation).

Three metrics, each normalized to a 0-1 "AI-likelihood" sub-score, then
averaged into a single stylometry_score. 0 = confidently human-like,
1 = confidently AI-like.
"""

import re
import statistics

# --- Tunable thresholds -----------------------------------------------
# These define what counts as "high variability" / "high diversity" /
# "informal" for a general-purpose creative-writing context. They are
# heuristic, not statistically derived — documented here so they can be
# revisited if real test data suggests better cutoffs.

CV_HIGH = 0.6          # sentence-length coefficient of variation considered "very human-variable"
TTR_LOW = 0.40         # type-token ratio at/below this reads as "AI-repetitive"
TTR_HIGH = 0.75        # type-token ratio at/above this reads as "human-diverse"
INFORMAL_SCALE = 8.0   # informal markers per 100 words that would fully zero out the punctuation sub-score
TTR_MIN_WORDS = 80     # below this word count, TTR is unreliable — see note below


def _split_sentences(text: str) -> list:
    # Simple sentence splitter on ./!/? followed by whitespace or end of string.
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [s for s in sentences if s.strip()]


def _split_words(text: str) -> list:
    return re.findall(r"[A-Za-z']+", text)


def sentence_length_variance_score(text: str) -> float:
    """
    Measures uniformity of sentence length via coefficient of variation
    (std / mean word count per sentence). Low variability -> AI-like
    (score near 1). High variability -> human-like (score near 0).
    """
    sentences = _split_sentences(text)
    lengths = [len(_split_words(s)) for s in sentences if _split_words(s)]

    if len(lengths) < 2:
        # Not enough sentences to measure variance meaningfully — treat
        # as neutral rather than guessing.
        return 0.5

    mean_len = statistics.mean(lengths)
    if mean_len == 0:
        return 0.5

    std_len = statistics.pstdev(lengths)
    cv = std_len / mean_len

    score = 1.0 - min(cv / CV_HIGH, 1.0)
    return round(score, 4)


def type_token_ratio_score(text: str) -> float:
    """
    Measures vocabulary diversity: unique words / total words. Low
    diversity (repetitive vocabulary) -> AI-like (score near 1). High
    diversity -> human-like (score near 0).

    KNOWN LIMITATION: TTR is highly sensitive to text length — short
    passages naturally have few repeated words regardless of who wrote
    them, which inflates TTR toward "human-like" for everyone. Below
    TTR_MIN_WORDS, there isn't enough text for this metric to be
    meaningful, so it returns a neutral 0.5 rather than a misleading
    reading. This is a deliberate honesty tradeoff, not a bug — see
    planning.md's discussion of signal blind spots.
    """
    words = [w.lower() for w in _split_words(text)]
    if len(words) < TTR_MIN_WORDS:
        return 0.5

    ttr = len(set(words)) / len(words)

    if ttr <= TTR_LOW:
        score = 1.0
    elif ttr >= TTR_HIGH:
        score = 0.0
    else:
        score = 1.0 - ((ttr - TTR_LOW) / (TTR_HIGH - TTR_LOW))

    return round(score, 4)


def punctuation_informality_score(text: str) -> float:
    """
    Measures informal punctuation/register markers per 100 words:
    contractions, repeated punctuation (!!, ??), ellipses, and ALL-CAPS
    words. More informal markers -> human-like (score near 0). Few/no
    informal markers with otherwise "clean" punctuation -> AI-like
    (score near 1).
    """
    words = _split_words(text)
    word_count = len(words) or 1

    contractions = len(re.findall(r"\b\w+'\w+\b", text))
    repeated_punct = len(re.findall(r"[!?]{2,}", text))
    ellipses = len(re.findall(r"\.\.\.|…", text))
    all_caps_words = len(re.findall(r"\b[A-Z]{2,}\b", text))

    informal_count = contractions + repeated_punct + ellipses + all_caps_words
    informal_per_100 = (informal_count / word_count) * 100

    score = 1.0 - min(informal_per_100 / INFORMAL_SCALE, 1.0)
    return round(score, 4)


def get_stylometry_score(text: str) -> dict:
    """
    Combine the three stylometric sub-scores into a single 0-1
    "AI-likelihood" score via simple average.

    Returns a dict with the combined score and each sub-metric, so the
    audit log and debugging can see which sub-signal drove the result.
    """
    if not text or not text.strip():
        raise ValueError("text must be a non-empty string")

    sentence_score = sentence_length_variance_score(text)
    ttr_score = type_token_ratio_score(text)
    punct_score = punctuation_informality_score(text)

    combined = round((sentence_score + ttr_score + punct_score) / 3, 4)

    return {
        "score": combined,
        "sentence_length_variance_score": sentence_score,
        "type_token_ratio_score": ttr_score,
        "punctuation_informality_score": punct_score,
    }


if __name__ == "__main__":
    test_texts = {
        "clearly_ai": (
            "Artificial intelligence represents a transformative paradigm shift in "
            "modern society. It is important to note that while the benefits of AI "
            "are numerous, it is equally essential to consider the ethical "
            "implications. Furthermore, stakeholders across various sectors must "
            "collaborate to ensure responsible deployment."
        ),
        "clearly_human": (
            "ok so i finally tried that new ramen place downtown and honestly? "
            "underwhelming. the broth was fine but they put WAY too much sodium in "
            "it and i was thirsty for like three hours after. my friend got the "
            "spicy version and said it was better. probably won't go back unless "
            "someone drags me there"
        ),
        "borderline_formal_human": (
            "The relationship between monetary policy and asset price inflation "
            "has been extensively studied in the literature. Central banks face a "
            "fundamental tension between their mandate for price stability and the "
            "unintended consequences of prolonged low interest rates on equity and "
            "real estate valuations."
        ),
        "borderline_edited_ai": (
            "I've been thinking a lot about remote work lately. There are genuine "
            "tradeoffs — flexibility and no commute on one side, isolation and "
            "blurred work-life boundaries on the other. Studies show productivity "
            "varies widely by individual and role type."
        ),
    }

    for name, t in test_texts.items():
        result = get_stylometry_score(t)
        print(f"\n{name}: {result}")