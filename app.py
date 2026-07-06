"""
Provenance Guard — Flask app.

POST /submit  — runs both detection signals, combines into a confidence
                score, returns a transparency label. Rate limited.
POST /appeal  — contests a classification; updates status to
                under_review and logs the appeal.
GET  /log     — returns structured audit log entries.
"""

import uuid
from datetime import datetime, timezone

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from audit_log import get_entry_by_content_id, get_log, update_submission_status, write_entry
from confidence_scorer import score_content
from label import get_label
from signals.llm_signal import get_llm_score
from signals.stylometry_signal import get_stylometry_score

app = Flask(__name__)

# Rate limiting on /submit: 10 per minute, 100 per day.
# Reasoning (documented fully in README): a legitimate creator submitting
# their own work a handful of times a day falls well under this. 10/minute
# is generous for manual/interactive use but blocks a script flooding the
# endpoint; 100/day caps sustained abuse (and Groq API cost) from a single
# source without blocking a writer submitting many pieces over a day.
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@app.route("/submit", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def submit():
    data = request.get_json(silent=True) or {}

    text = data.get("text")
    creator_id = data.get("creator_id")

    if not text or not isinstance(text, str) or not text.strip():
        return jsonify({"error": "field 'text' is required and must be a non-empty string"}), 400

    content_id = str(uuid.uuid4())
    timestamp = _now_iso()

    # --- Signal 1: LLM-based classification ---
    try:
        llm_result = get_llm_score(text)
        llm_score = llm_result["score"]
    except Exception as e:
        return jsonify({"error": f"signal 1 (LLM) failed: {str(e)}"}), 502

    # --- Signal 2: Stylometric heuristics ---
    try:
        stylometry_result = get_stylometry_score(text)
        stylometry_score = stylometry_result["score"]
    except Exception as e:
        return jsonify({"error": f"signal 2 (stylometry) failed: {str(e)}"}), 500

    # --- Combine into a single confidence score + band ---
    scoring = score_content(llm_score, stylometry_score)
    combined_score = scoring["combined_score"]
    band = scoring["band"]  # "likely_ai" | "likely_human" | "uncertain"

    # Real transparency label, per planning.md.
    attribution = band
    label_text = get_label(band)

    log_entry = {
        "type": "submission",
        "content_id": content_id,
        "creator_id": creator_id,
        "timestamp": timestamp,
        "attribution": attribution,
        "confidence": combined_score,
        "llm_score": llm_score,
        "stylometry_score": stylometry_score,
        "stylometry_detail": stylometry_result,
        "status": "classified",
        "appeal_filed": False,
    }
    write_entry(log_entry)

    return jsonify(
        {
            "content_id": content_id,
            "attribution": attribution,
            "confidence": combined_score,
            "label": label_text,
            "signals": {
                "llm_score": llm_score,
                "stylometry_score": stylometry_score,
            },
        }
    )


@app.route("/appeal", methods=["POST"])
def appeal():
    data = request.get_json(silent=True) or {}

    content_id = data.get("content_id")
    creator_reasoning = data.get("creator_reasoning")
    identifier = data.get("identifier")  # per planning.md: anyone can appeal, but must be identifiable

    if not content_id or not isinstance(content_id, str):
        return jsonify({"error": "field 'content_id' is required"}), 400
    if not creator_reasoning or not isinstance(creator_reasoning, str) or not creator_reasoning.strip():
        return jsonify({"error": "field 'creator_reasoning' is required and must be non-empty"}), 400
    if not identifier or not isinstance(identifier, str) or not identifier.strip():
        identifier = "anonymous"  # per planning.md, appeals don't require auth — but should be attributable when possible

    original = get_entry_by_content_id(content_id)
    if original is None:
        return jsonify({"error": f"no submission found with content_id '{content_id}'"}), 404

    appeal_id = str(uuid.uuid4())
    timestamp = _now_iso()
    new_status = "under_review"

    updated = update_submission_status(content_id, new_status)
    if not updated:
        return jsonify({"error": "failed to update submission status"}), 500

    appeal_entry = {
        "type": "appeal",
        "appeal_id": appeal_id,
        "content_id": content_id,
        "identifier": identifier,
        "appeal_reasoning": creator_reasoning,
        "timestamp": timestamp,
        "status": new_status,
        "original_decision": {
            "attribution": original.get("attribution"),
            "confidence": original.get("confidence"),
            "llm_score": original.get("llm_score"),
            "stylometry_score": original.get("stylometry_score"),
            "original_timestamp": original.get("timestamp"),
        },
    }
    write_entry(appeal_entry)

    return jsonify({"appeal_id": appeal_id, "status": new_status})


@app.route("/log", methods=["GET"])
def log():
    return jsonify({"entries": get_log()})


if __name__ == "__main__":
    app.run(debug=True, port=5001)