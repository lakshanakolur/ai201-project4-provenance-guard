"""
Structured audit log for Provenance Guard.

Every attribution decision and appeal gets written here as a JSON line
(JSONL format: one JSON object per line, appended). This keeps entries
structured (never print statements) and easy to read back for GET /log.
"""

import json
import os
import threading

LOG_PATH = os.path.join(os.path.dirname(__file__), "audit_log.jsonl")

_lock = threading.Lock()


def write_entry(entry: dict) -> None:
    """Append a single structured entry to the audit log."""
    with _lock:
        with open(LOG_PATH, "a") as f:
            f.write(json.dumps(entry) + "\n")


def get_entry_by_content_id(content_id: str) -> dict | None:
    """Return the most recent submission-type entry for a given content_id, or None."""
    if not os.path.exists(LOG_PATH):
        return None

    with _lock:
        with open(LOG_PATH, "r") as f:
            lines = f.readlines()

    for line in reversed(lines):
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("type") == "submission" and entry.get("content_id") == content_id:
            return entry
    return None


def update_submission_status(content_id: str, status: str) -> bool:
    """
    Update the status (and appeal_filed flag) of the submission entry
    matching content_id, in place. Returns True if a matching entry was
    found and updated, False otherwise.

    JSONL is append-only by nature, so this rewrites the file with the
    matching line modified — acceptable at this project's scale.
    """
    if not os.path.exists(LOG_PATH):
        return False

    with _lock:
        with open(LOG_PATH, "r") as f:
            lines = f.readlines()

        updated = False
        new_lines = []
        for line in lines:
            if not line.strip():
                continue
            entry = json.loads(line)
            if (
                entry.get("type") == "submission"
                and entry.get("content_id") == content_id
                and not updated  # only update the first/most-recent match
            ):
                entry["status"] = status
                entry["appeal_filed"] = True
                updated = True
            new_lines.append(json.dumps(entry))

        if updated:
            with open(LOG_PATH, "w") as f:
                f.write("\n".join(new_lines) + "\n")

    return updated


def get_log(limit: int = 50) -> list:
    """Return the most recent `limit` audit log entries, newest first."""
    if not os.path.exists(LOG_PATH):
        return []

    with _lock:
        with open(LOG_PATH, "r") as f:
            lines = f.readlines()

    entries = [json.loads(line) for line in lines if line.strip()]
    entries.reverse()  # newest first
    return entries[:limit]