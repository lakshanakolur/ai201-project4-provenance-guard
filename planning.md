# Provenance Guard — Planning

## Overview

Provenance Guard is a backend system that classifies text-based creative
content (poems, short stories, blog posts) as likely AI-generated, likely
human-written, or uncertain — and surfaces that judgment to readers through
a plain-language transparency label rather than a blunt binary verdict.

The system combines two independent detection signals (an LLM-based semantic
read and a stylometric structural analysis) into a single confidence score,
maps that score to one of three label variants, and gives creators a way to
contest a classification they believe is wrong. Because perfect AI detection
is not possible, the system is designed around honest uncertainty and a
low-friction appeals path rather than false confidence — and it treats
false positives (flagging a human's work as AI) as the worse failure mode
to guard against, which shapes both the confidence thresholds and label
wording chosen below.

---

## Detection Signals

Provenance Guard uses two distinct signals to classify submitted content.
"Distinct" means each captures a genuinely different property of the text —
one semantic, one structural — so the combination is more informative than
either alone.

### Signal 1: LLM-based classification (Groq)

- **Measures:** Holistic semantic and stylistic coherence. The model reads
  the full passage and produces a judgment on whether it reads as
  human-written or AI-generated, based on patterns learned across large
  amounts of both human and AI text.
- **Why it differs from human writing:** LLMs pick up on subtle tells that
  are hard to quantify numerically — generic phrasing, overly smooth
  transitions, clichéd emotional beats — that correlate with machine
  generation.
- **Blind spot:** It's a black box — it returns a verdict, not a reason, so
  the decision isn't auditable. It can be fooled by AI text that has been
  heavily edited by a human, or by unusually clean/formal human writing. It
  also inherits biases from its training data — it may be less reliable on
  non-English text, poetry, translated work, or unconventional styles it
  hasn't seen much of.
- **Output:** A score between 0 and 1 (0 = confidently human, 1 =
  confidently AI).

### Signal 2: Stylometric heuristics (pure Python)

- **Measures:** Concrete, computable statistical properties of the text —
  sentence length variance, type-token ratio (vocabulary diversity),
  punctuation density, average sentence complexity, and frequency of
  certain punctuation (e.g. em dashes).
- **Why it differs from human writing:** AI-generated text tends to be
  statistically uniform — sentence lengths cluster tightly, vocabulary
  repeats more, punctuation is consistent. Human writing tends to be
  "messier" — more variable sentence length, more diverse vocabulary,
  informal/colloquial phrasing, less consistent punctuation. These are
  structural fingerprints, independent of what the text is actually about —
  which is what makes this signal genuinely distinct from the LLM signal.
- **Blind spot:** Purely structural, with no sense of meaning or context. A
  human writing in a flat or repetitive style (a technical manual, a
  non-native speaker, a translated work, a deliberately minimalist voice)
  can score as "AI-like" — a false positive. It will also erode over time
  as LLMs improve at varying sentence structure and vocabulary — it
  measures today's AI writing tendencies, not a fundamental property of
  machine generation.
- **Output:** A score between 0 and 1 (0 = confidently human, 1 =
  confidently AI).

### Combining the signals

```
combined_score = (llm_score * 0.6) + (stylometry_score * 0.4)
```

The LLM signal is weighted higher (60%) because it is more likely to
correctly read context that saves a structurally "flat" human writer from a
false positive — directly addressing the asymmetry described below.
Stylometry still contributes meaningfully (40%) because it is fully
explainable and auditable (a creator can be shown the exact numbers behind
it), unlike the LLM signal's black-box verdict. This is a **fixed** weighting,
not an adaptive one — the system does not retrain or reweight itself over
time.

---

## Uncertainty Representation

A raw combined score alone is not useful to a non-technical reader unless
it's mapped to a clear meaning. Provenance Guard defines three confidence
bands:

| Combined score | Band |
|---|---|
| ≥ 0.65 | High-confidence AI |
| ≤ 0.35 | High-confidence human |
| 0.36 – 0.64 | Uncertain |

**Recalibration note:** the original design (Milestone 1/2) proposed 0.85/0.15
thresholds. During Milestone 4 testing with real Groq scores, the
stylometry signal was found to realistically range only ~0.35–0.70 even
on unambiguous AI/human text — so with the 60/40 weighting, the combined
score could never reach 0.85 or drop to 0.15. Every test case, including
clearly-AI and clearly-human examples, landed in "uncertain." Thresholds
were recalibrated to 0.65/0.35 to match the combined score's actual
observed range on real test data, while still keeping a deliberately wide
uncertain middle band. This preserves the original false-positive-avoidance
philosophy — a confident label still requires real signal agreement — it's
now measured against where this system's scores actually land rather than
an untested round number.

**What 0.6 means:** a combined score of 0.6 falls in the uncertain band. It
does **not** mean "60% likely to be AI" in a strict statistical sense — it
means the two signals, taken together, did not produce strong enough
agreement in either direction to justify a confident claim. The system is
designed to prefer saying "we don't know" over forcing a binary call on
weak evidence.

**Why the bands are shaped this way:** A false positive (flagging a human's
work as AI) is more damaging to a creator's reputation than a false
negative (missing AI-generated content), so both thresholds are set
conservatively — a wide 0.16–0.84 "uncertain" middle band means only
strongly one-sided evidence produces a definitive-sounding label. (Design
note: because false positives are the worse failure mode, a future revision
could make the AI threshold even stricter than the human threshold — e.g.
≥0.90 for AI vs. ≤0.15 for human — rather than keeping them symmetric. This
is flagged as a considered tradeoff, not implemented in the current
version.)

**How raw signals map to a calibrated score:** both signals independently
output values on a 0–1 scale (see Detection Signals above), so no separate
calibration step is required beyond the weighted average — the two-signal
combination itself is the calibration mechanism, since it prevents either
signal's individual noise from dominating the result.

---

## Transparency Label Design

The exact label text shown to a reader, for each confidence band. Every
variant uses hedged language ("likely," "our system indicates") rather than
a flat assertion — the label describes the system's assessment, not an
absolute claim about the creator.

| Band | Label text |
|---|---|
| High-confidence AI (≥0.65) | "Our system indicates this content was likely generated by AI (high confidence)." |
| High-confidence human (≤0.35) | "Our system indicates this content was likely written by a human (high confidence)." |
| Uncertain (0.36–0.64) | "Our system could not confidently determine whether this content was written by a human or AI." |

Raw numeric confidence scores are intentionally **not** shown in the label —
a number like "0.87" requires interpretation a non-technical reader
shouldn't have to do (is that good? bad? how uncertain is 13%?). The label
is designed to be understood without any explanation.

---

## Appeals Workflow

- **Who can appeal:** Anyone — no account or login is required. The
  appellant must supply an identifier (a name, email, or generated ID)
  that gets logged with the appeal, so appeals are never fully anonymous
  in the audit trail, without requiring a full authentication system.
- **What they provide:** the `submission_id` being contested, their
  identifier, and free-text reasoning for why they believe the
  classification is wrong.
- **What happens on receipt:** the content's status is updated to
  `under_review`. The appeal is logged as a new audit entry that
  references the original submission's decision (score, signals, label)
  — it does not trigger automated re-classification.
- **Reviewer queue view:** when a human reviewer opens the appeal queue,
  they see, per appeal:
  - The `submission_id` / `appeal_id` pair, explicitly linked
  - The original text (or a reference to it)
  - The original signal scores, combined score, and label shown
  - The original decision timestamp vs. the appeal-filed timestamp
  - The appellant's reasoning
  - Current status (`under_review`)

---

## Anticipated Edge Cases

Provenance Guard's detection is not expected to be perfect. Three specific
scenarios where it is expected to perform poorly:

1. **Translated literary work.** A novel originally written in another
   language and professionally translated to English often has lower
   sentence-length variance and more repetitive vocabulary than typical
   native English prose — translators tend to normalize sentence structure
   and favor safe, consistent word choices. This trips the stylometry
   signal's "AI-like uniformity" heuristic directly, risking a false
   positive on legitimate human (translated) writing.

2. **AI-drafted, human-edited content.** Content that started as AI output
   but was substantially rewritten or polished by a human occupies a gray
   zone the system isn't designed to represent. Light edits may leave
   enough AI-typical phrasing for the LLM signal to still flag it as AI;
   heavier edits can push the score toward "human" or "uncertain," even
   though the origin is genuinely mixed. The system classifies by how much
   AI-like signal remains, not by tracing actual authorship history, so it
   risks both false positives and false negatives depending on edit depth.

3. **Minimalist or formulaic human writing style.** Some human writers
   deliberately use simple, repetitive, or highly structured prose as a
   stylistic choice (technical writers, children's book authors, writers
   imitating a spare style). Because the LLM signal associates
   "smooth, generic, low-variance" phrasing with AI generation, a
   deliberately plain human voice can read as statistically similar to AI
   output — a false positive against an authentic but simple style.

---

## Architecture

### Flow narrative

In the **submission flow**, a creator's raw text passes through a rate
limiter, then both detection signals independently (LLM classifier and
stylometric heuristics), which are combined into a weighted confidence
score, mapped to one of three transparency labels, logged to the audit
store, and returned to the creator. In the **appeal flow**, a creator (or
any identified party) submits reasoning against an existing submission,
which updates that content's status to `under_review` and writes a new
audit entry referencing the original decision — no re-scoring occurs.

### Diagram

```
=========================== SUBMISSION FLOW ===========================

  Creator
    |
    | POST /submit { text, creator_id? }
    v
+--------------------+
|   Rate Limiter     |----> if exceeded: 429 Too Many Requests
+--------------------+
    | (within limit)
    v
+--------------------+
|  Submission API    |
+--------------------+
    | raw text
    +------------------------------+
    v                              v
+-------------------+     +----------------------+
| Signal 1: LLM     |     | Signal 2: Stylometry  |
| (Groq classifier) |     | (Python heuristics)   |
+-------------------+     +----------------------+
    | llm_score (0-1)          | stylometry_score (0-1)
    +--------------+-----------+
                   v
        +------------------------+
        |   Confidence Scorer    |
        |  weighted avg:         |
        |  LLM 60% / Stylo 40%   |
        +------------------------+
                   | combined_score
                   v
        +------------------------+
        |   Label Generator      |
        |  >=0.65 -> AI          |
        |  <=0.35 -> Human       |
        |  else    -> Uncertain  |
        +------------------------+
                   | label text + band
                   v
        +------------------------+
        |    Audit Logger        |----> writes entry (type: submission)
        +------------------------+
                   |
                   v
        Response to Creator
        { submission_id, result, signals,
          combined_score, label }


============================ APPEAL FLOW ===============================

  Creator / Appellant
    |
    | POST /appeal { submission_id, identifier, reasoning }
    v
+--------------------+
|    Appeal API      |
+--------------------+
    | validate submission_id exists
    v
+--------------------+
|  Status Updater    |
|  status -> "under_review"
+--------------------+
    |
    v
+--------------------+
|   Audit Logger     |----> writes entry (type: appeal,
+--------------------+        references original submission_id)
    |
    v
  Response to Appellant
  { appeal_id, status: "under_review" }


======================= LOG RETRIEVAL (supporting) ======================

  Admin / Grader
    |
    | GET /log
    v
+--------------------+
|   Audit Store      |----> returns all entries
+--------------------+        (submission + appeal, chronological)
```

---

## AI Tool Plan

### M3 — Submission endpoint + first signal

- **Sections provided:** Detection Signals (LLM signal description) +
  Architecture diagram
- **What I'll ask for:** A Flask app skeleton with a `/submit` route, plus
  a standalone function that calls the Groq API and returns a 0–1
  "AI-likelihood" score
- **Verification:** Test the LLM signal function in isolation on 3–5 known
  texts (clearly AI, clearly human, ambiguous) before wiring it into the
  endpoint. Confirm scores point in the expected direction for each.

### M4 — Second signal + confidence scoring

- **Sections provided:** Detection Signals (stylometry description) +
  Uncertainty Representation + Architecture diagram
- **What I'll ask for:** A standalone Python function computing the
  stylometric heuristics (sentence length variance, type-token ratio,
  punctuation density) and returning a 0–1 score, plus a scoring function
  combining both signals using the LLM 60% / stylometry 40% weighting
- **Verification:** Run both signals on the same 3–5 test texts from M3,
  plus new ones covering the edge cases above (e.g. a repetitive/formulaic
  human passage). Confirm: (1) the two signals sometimes disagree, proving
  they capture different things; (2) the combined score moves meaningfully
  between clearly-AI and clearly-human inputs rather than clustering near
  0.5 for everything; (3) a deliberately borderline input lands in the
  0.16–0.84 uncertain band rather than snapping to a false binary.

### M5 — Production layer

- **Sections provided:** Transparency Label Design (all three exact label
  strings) + Appeals Workflow + Architecture diagram
- **What I'll ask for:** Label-generation logic mapping a combined score to
  one of the three exact label strings based on the 0.65/0.35 thresholds,
  plus a `/appeal` endpoint accepting `submission_id`, an identifier, and
  reasoning, setting status to `under_review`, and logging the appeal with
  a reference to the original submission
- **Verification:** Feed the label function scores from each of the three
  bands (e.g. 0.92, 0.08, 0.5) and confirm the exact label text matches
  this document word-for-word. Submit a test appeal against a real
  `submission_id` and confirm the response returns `appeal_id` +
  `under_review` status, and that `GET /log` shows the appeal entry
  correctly referencing the original submission's decision.