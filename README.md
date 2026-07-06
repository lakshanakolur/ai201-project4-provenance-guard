# Provenance Guard

A backend system that classifies submitted text as likely AI-generated, likely
human-written, or uncertain — and surfaces that judgment through a
plain-language transparency label, with an appeals path for contested
classifications.

Full design rationale lives in [`planning.md`](./planning.md). This README
is the evidence record: exact label text, rate-limit configuration, audit
log samples, and appeal handling, as run against the live system.

---

## Setup

```bash
pip install -r requirements.txt
```

Add a `.env` file in the project root with:
```
GROQ_API_KEY=your_key_here
```

Then run:
```bash
python app.py
```

Server runs on `http://localhost:5000` by default (see note in
[Known Limitations](#known-limitations) about local port conflicts on macOS).

---

## Architecture

A submission passes through a rate limiter, then two independent detection
signals (LLM semantic read + stylometric structural analysis), a weighted
confidence scorer, a label generator, and an audit logger, before the
response goes back to the creator. An appeal updates the original
submission's status and writes a linked audit entry — it doesn't trigger
re-scoring.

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
        { content_id, attribution, signals,
          confidence, label }


============================ APPEAL FLOW ===============================

  Creator / Appellant
    |
    | POST /appeal { content_id, identifier, creator_reasoning }
    v
+--------------------+
|    Appeal API      |
+--------------------+
    | validate content_id exists
    v
+--------------------+
|  Status Updater    |
|  status -> "under_review"
+--------------------+
    |
    v
+--------------------+
|   Audit Logger     |----> writes entry (type: appeal,
+--------------------+        references original content_id)
    |
    v
  Response to Appellant
  { appeal_id, status: "under_review" }
```

The full version of this diagram, plus the reasoning behind every box, is
in `planning.md`'s `## Architecture` section.

---

## Detection signals — what and why

**Signal 1: LLM-based classification (Groq).** Sends the submitted text to
an LLM with a prompt asking it to assess AI-likelihood on a 0–1 scale. This
captures holistic semantic and stylistic coherence — the kind of "does this
read like AI" judgment that comes from pattern-matching across huge amounts
of text, not from any single countable feature.

**Signal 2: Stylometric heuristics (pure Python).** Computes three
structural metrics independently of what the text is about:
- **Sentence length variance** (coefficient of variation of words-per-sentence) — AI text tends toward uniform sentence length; human text varies more.
- **Type-token ratio** (vocabulary diversity) — gated to return a neutral 0.5 below 80 words, since TTR is unreliable on short text (see Known Limitations).
- **Punctuation/register informality** (contractions, ALL CAPS, repeated punctuation, ellipses) — informal markers correlate with human, casual writing; their absence with more "polished" AI-typical text.

**Why these two, and why this split:** they capture genuinely independent
properties — one semantic, one structural — which is what makes combining
them more informative than either alone. They're weighted **LLM 60% /
stylometry 40%**: the LLM is more likely to correctly read context that
saves a structurally "flat" human writer (e.g. a technical writer, a
non-native speaker) from a false positive, while stylometry still
contributes meaningfully because, unlike the LLM's black-box verdict, it's
fully auditable — a creator can be shown the exact numbers behind their
score.

**What I'd change for a real deployment:** the biggest gap is that both
signals are static — neither improves from feedback. In production, appeal
outcomes (once a human reviewer actually overturns or upholds a
classification) should feed back into recalibrating thresholds and signal
weights over time, instead of being logged and never revisited. I'd also
want a third, independent signal — ideally something that doesn't share
failure modes with either the LLM or stylometry (metadata like edit-history
or keystroke patterns from the platform itself, if available) to reduce
the two signals' correlated blind spot on formal/translated writing (see
Known Limitations).

---

## Confidence scoring — approach and evidence

The two signal scores are combined via a fixed weighted average
(`llm_score * 0.6 + stylometry_score * 0.4`) and mapped to one of three
bands. This was a deliberate decision, not an afterthought — what
"uncertain" should mean to a user (real ambiguity, not a rounding error)
got decided before the scoring code was written, following the project's
own guidance to design the score's meaning before implementing it.

**Bands:**

| Combined score | Band |
|---|---|
| ≥ 0.65 | likely_ai |
| ≤ 0.35 | likely_human |
| 0.36 – 0.64 | uncertain |

*(Originally 0.85/0.15 in early planning — see [Spec Reflection](#spec-reflection) for why these were recalibrated using real test data.)*

**Evidence of meaningful variation** (not a constant score), pulled directly
from testing:

**High-confidence case** — clearly AI-styled paragraph:
```json
{
  "attribution": "likely_ai",
  "confidence": 0.6903,
  "signals": { "llm_score": 0.8, "stylometry_score": 0.5257 },
  "label": "Our system indicates this content was likely generated by AI (high confidence)."
}
```

**Low-confidence (toward human) case** — casual, informal restaurant review:
```json
{
  "attribution": "likely_human",
  "confidence": 0.2897,
  "signals": { "llm_score": 0.2, "stylometry_score": 0.4242 },
  "label": "Our system indicates this content was likely written by a human (high confidence)."
}
```

These two cases sit at nearly opposite ends of the score range (0.69 vs.
0.29 — a 0.4 spread) and receive genuinely different labels, not a binary
flip around 0.5.

**How I tested whether the scores are meaningful:** I ran four deliberately
chosen inputs — clearly AI, clearly human, and two borderline cases (formal
academic human writing; lightly-edited AI text) — and checked that scores
moved in the expected direction and that borderline cases landed in the
uncertain band rather than snapping to a false binary. The formal-human
case (llm 0.4, stylometry 0.69, combined 0.5165) correctly stayed
"uncertain" rather than being wrongly flagged as AI, despite stylometry
alone reading it as fairly AI-like — that's the LLM signal doing exactly
the job it was weighted for.

---

## Transparency label — exact text

| Band | Label text |
|---|---|
| High-confidence AI (≥0.65) | **"Our system indicates this content was likely generated by AI (high confidence)."** |
| High-confidence human (≤0.35) | **"Our system indicates this content was likely written by a human (high confidence)."** |
| Uncertain (0.36–0.64) | **"Our system could not confidently determine whether this content was written by a human or AI."** |

Every variant uses hedged language ("likely," "our system indicates")
rather than a flat assertion, since even a "high confidence" score still
carries real error risk — the label describes the system's assessment, not
an absolute claim about the creator. Raw numeric scores are intentionally
not shown to the end user; a number like "0.69" requires interpretation a
non-technical reader shouldn't have to do.

---

## Appeals workflow

Anyone can file an appeal — no login required — but must supply an
identifier (defaults to `"anonymous"` if omitted) so appeals are never
fully unaccountable in the log. An appeal captures the creator's reasoning,
updates the original submission's status to `under_review`, and writes a
new audit entry that references the original decision. No automated
re-classification occurs.

**Request:**
```bash
curl -s -X POST http://localhost:5001/appeal \
  -H "Content-Type: application/json" \
  -d '{"content_id": "a5d6926f-5342-4359-bd20-e728710c805a", "creator_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical."}'
```

**Response:**
```json
{ "appeal_id": "7c93513a-bfd5-4553-8099-07fcb2369ef5", "status": "under_review" }
```

**Effect on the audit log** — the original submission entry is updated in
place, and a new linked entry is appended:
```json
{
  "type": "submission",
  "content_id": "a5d6926f-5342-4359-bd20-e728710c805a",
  "attribution": "likely_ai",
  "confidence": 0.6903,
  "status": "under_review",
  "appeal_filed": true
}
```
```json
{
  "type": "appeal",
  "appeal_id": "7c93513a-bfd5-4553-8099-07fcb2369ef5",
  "content_id": "a5d6926f-5342-4359-bd20-e728710c805a",
  "identifier": "anonymous",
  "appeal_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical.",
  "status": "under_review",
  "original_decision": {
    "attribution": "likely_ai",
    "confidence": 0.6903,
    "llm_score": 0.8,
    "stylometry_score": 0.5257
  }
}
```

A human reviewer opening the appeal queue would see, per appeal: the
`content_id`/`appeal_id` pair, the original text/scores/label, the original
decision timestamp vs. the appeal-filed timestamp, the appellant's
reasoning, and current status.

---

## Rate limiting

Applied to `POST /submit` via Flask-Limiter: **10 requests per minute, 100
per day**, per client IP.

**Reasoning:** a legitimate creator submitting their own work manually
would rarely exceed a handful of submissions in a sitting — 10/minute is
generous for normal interactive use while still blocking a script that
floods the endpoint. The 100/day ceiling caps sustained abuse (and
Groq API cost) from a single source over a full day without blocking a
writer submitting many pieces across a working session.

**Evidence** (12 rapid requests sent to `/submit`):
```
200
200
200
200
200
200
200
200
200
200
429
429
```
The first 10 succeed; requests 11 and 12 are correctly rejected with `429`.

---

## Audit log

Structured JSONL (one JSON object per line, `audit_log.py`), not console
output. Sample entries (trimmed to the required fields) from real testing:

```json
{
  "type": "submission",
  "content_id": "a5d6926f-5342-4359-bd20-e728710c805a",
  "creator_id": "test-ai",
  "timestamp": "2026-07-06T03:12:33.782842Z",
  "attribution": "likely_ai",
  "confidence": 0.6903,
  "llm_score": 0.8,
  "stylometry_score": 0.5257,
  "status": "under_review",
  "appeal_filed": true
}
```
```json
{
  "type": "submission",
  "content_id": "29c74b51-9319-488f-8818-a633a8ed7ad4",
  "creator_id": "test-human",
  "timestamp": "2026-07-06T03:12:40.678810Z",
  "attribution": "likely_human",
  "confidence": 0.2897,
  "llm_score": 0.2,
  "stylometry_score": 0.4242,
  "status": "classified",
  "appeal_filed": false
}
```
```json
{
  "type": "appeal",
  "appeal_id": "7c93513a-bfd5-4553-8099-07fcb2369ef5",
  "content_id": "a5d6926f-5342-4359-bd20-e728710c805a",
  "identifier": "anonymous",
  "appeal_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical.",
  "timestamp": "2026-07-06T03:13:57.782836Z",
  "status": "under_review",
  "original_decision": {
    "attribution": "likely_ai",
    "confidence": 0.6903,
    "llm_score": 0.8,
    "stylometry_score": 0.5257
  }
}
```

Full log accessible via `GET /log`.

---

## Known limitations

**1. Formal or translated human writing risks false-positive stylometry
readings.** This was tested directly: a formal academic paragraph about
monetary policy — genuinely human-written, just written in a dense,
uniform register — scored **0.6912** on stylometry alone (fairly AI-like),
driven mainly by its lack of informal punctuation markers and consistent
sentence structure. The combined score (0.5165) still correctly landed in
"uncertain" because the LLM signal pulled it back down, but a text with
slightly stronger AI-leaning LLM output could tip this into a false "likely
AI" call. This isn't a data problem — it's a structural property of
stylometry: it can't distinguish "written by AI" from "written by a human
in a plain, consistent register" (translators, technical writers,
non-native speakers, minimalist stylists all fall into this trap).

**2. Type-token ratio is unreliable on short submissions.** TTR naturally
inflates toward "diverse vocabulary" on short text regardless of authorship
— confirmed directly during testing (all four ~40-55 word milestone test
texts scored TTR between 0.86–0.90 with no meaningful separation by
origin). This is gated by returning a neutral 0.5 below 80 words rather
than letting a noisy metric silently distort the stylometry score, but
this means stylometry's real discriminating power comes mostly from the
other two sub-metrics on short creative excerpts (poems, short story
snippets) — a
real reduction in signal for exactly the kind of content this platform is
meant to handle.

**3. AI-drafted, human-edited content occupies a gray zone the system
cannot represent.** Mixed authorship isn't a third category the labels can
express — it will land somewhere in the score range depending on how much
AI-typical phrasing survives editing, with no way for the system to signal
"this might be mixed" rather than "this is uncertain."

---

## Spec reflection

**How the spec helped:** requiring a `planning.md` written *before* any code
forced real decisions — like picking a fixed 60/40 signal weighting and
explicitly ruling out "adaptive" weighting — before implementation could
make those choices implicitly instead. This also kept the appeals workflow
honest in scope: writing down "no automated re-classification" in the spec
first meant a re-scoring loop never accidentally got built once the appeal
endpoint started taking shape.

**Where implementation diverged from the plan, and why:** the original
`planning.md` proposed 0.85/0.15 confidence-band thresholds. Testing with
real Groq scores in Milestone 4 showed the stylometry signal realistically
only ranges ~0.35–0.70 even on unambiguous text, so with 60/40 weighting
the combined score could never reach 0.85 or drop to 0.15 — every test
case, including clearly-AI and clearly-human examples, landed in
"uncertain." The thresholds got recalibrated to 0.65/0.35 based on the
actual observed score range, with the change and reasoning documented
directly in `planning.md`, then all four test cases were re-verified to
confirm they produced the expected bands. This is exactly the kind of gap
the milestone structure was designed to surface before it reached
production.

---

## AI usage

**Instance 1 — Flask skeleton + LLM signal (Milestone 3).** I directed an
AI tool to generate a Flask app skeleton and a Groq-based classification
function from the Detection Signals section of `planning.md`. It produced a
working `/submit` route and a signal function, but the initial version
didn't validate or clamp the model's returned score, and had no way to test
the signal independently of the running Flask server. I added input
validation, defensive score clamping (`max(0.0, min(1.0, score))`), and a
standalone `if __name__ == "__main__"` test block so the signal could be
sanity-checked against known texts before being wired into the endpoint.

**Instance 2 — Stylometry signal and confidence scorer (Milestone 4).**
I directed an AI tool to implement the three stylometric metrics and the
weighted-average scorer from `planning.md`. The generated type-token-ratio
function worked correctly in isolation but, when tested against the actual
milestone test inputs, produced a flat 0.0 sub-score across every text —
traced back to TTR being structurally unreliable on short passages
(~40-55 words), not a coding bug. I overrode the generated version with a
length-gated implementation that returns a neutral 0.5 below 80 words
instead of a misleading reading, and documented this as a known limitation
rather than silently patching around it.

**Instance 3 — Confidence band thresholds (Milestones 4–5).** The
originally-generated scoring logic correctly implemented the 0.85/0.15
thresholds exactly as specified in the initial plan — but testing against
real data revealed those thresholds were unreachable given the signals'
actual score distributions. I overrode the AI-implemented thresholds after
running the four required test cases and seeing that even confident inputs
landed in "uncertain," recalibrating to 0.65/0.35 and updating
`planning.md` to match.

---
