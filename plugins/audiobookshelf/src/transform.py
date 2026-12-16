#!/usr/bin/env python3
"""Audiobookshelf currently-listening transform for trmnl-audiobookshelf.

Audiobookshelf requires a bearer token. This transform fetches the token
owner's recent listening sessions and picks the most recently updated
in-progress session, then reshapes it into a cover + progress summary for the
Liquid templates. Sessions expose currentTime/duration in seconds rather than
a precomputed progress percentage, and the author is in displayAuthor.

Network is attempted but wrapped in try/except so a missing server or an
offline sandbox degrades to a clear error rather than a crash.
"""

import json
import sys
import urllib.request


def _http(method, url, headers=None, data=None, timeout=10):
    req = urllib.request.Request(
        url, data=data, headers=headers or {}, method=method
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _num(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _float(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _cover_exists(url, headers):
    """Return True only when the cover URL actually serves an image."""
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=5) as resp:
                status = getattr(resp, "status", None) or (
                    resp.getcode() if hasattr(resp, "getcode") else 200
                )
                if 200 <= int(status or 200) < 400:
                    return True
        except Exception as e:
            if method == "HEAD" and getattr(e, "code", None) in (405, 501):
                continue
            return False
    return False


def _author(session, meta):
    author = (session.get("displayAuthor") or "").strip()
    if author:
        return author
    if isinstance(meta.get("author"), str) and meta["author"].strip():
        return meta["author"].strip()
    authors = meta.get("authors") or []
    if isinstance(authors, list):
        for item in authors:
            if isinstance(item, dict) and item.get("name"):
                return str(item["name"]).strip()
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""


def run(input):
    url = ""
    api_key = ""
    try:
        fields = input["trmnl"]["plugin_settings"]["custom_fields_values"]
        url = fields.get("url") or ""
        api_key = fields.get("api_key") or ""
    except (KeyError, TypeError):
        pass
    if not url:
        return {"error": "Set the url custom field to your Audiobookshelf server address."}

    base = url.rstrip("/")
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
    }

    try:
        data = _http(
            "GET",
            base + "/api/me/listening-sessions?sort=updatedAt&itemsPerPage=20",
            headers,
        ) or {}
    except Exception:
        return {
            "error": "Could not reach Audiobookshelf at "
            + base
            + "/api/me/listening-sessions"
        }

    sessions = data.get("sessions", data) if isinstance(data, dict) else data
    if not isinstance(sessions, list):
        sessions = []

    def updated(s):
        return _num(s.get("updatedAt") or 0)

    def started(s):
        return _num(s.get("startedAt") or 0)

    def in_progress(s):
        duration = _float(s.get("duration") or 0)
        current = _float(s.get("currentTime") or 0)
        return duration > 0 and 0 < current < duration

    candidates = [
        s for s in sessions if isinstance(s, dict) and in_progress(s)
    ]
    if not candidates:
        candidates = [
            s
            for s in sessions
            if isinstance(s, dict) and _float(s.get("currentTime") or 0) > 0
        ]
    if not candidates:
        candidates = [s for s in sessions if isinstance(s, dict)]
    candidates.sort(key=lambda s: (updated(s), started(s)), reverse=True)
    current = candidates[0] if candidates else None

    if current is None:
        return {
            "has_session": False,
            "title": "",
            "author": "",
            "progress": 0,
            "current_time": 0,
            "duration": 0,
            "current_hours": "0.0",
            "duration_hours": "0.0",
            "cover": "",
            "is_active": False,
        }

    meta = current.get("mediaMetadata", {}) or {}
    title = current.get("displayTitle") or meta.get("title") or ""
    author = _author(current, meta)
    current_seconds = _float(current.get("currentTime") or 0)
    duration_seconds = _float(current.get("duration") or 0)
    progress = 0
    if duration_seconds > 0:
        progress = int(round(max(0.0, min(1.0, current_seconds / duration_seconds)) * 100))
    library_item_id = current.get("libraryItemId") or ""
    cover = ""
    if library_item_id:
        candidate = base + "/api/items/" + library_item_id + "/cover"
        if _cover_exists(candidate, headers):
            cover = candidate

    return {
        "has_session": True,
        "title": title,
        "author": author,
        "progress": progress,
        "current_time": _num(current_seconds),
        "duration": _num(duration_seconds),
        "current_hours": "%.1f" % (current_seconds / 3600.0),
        "duration_hours": "%.1f" % (duration_seconds / 3600.0),
        "cover": cover,
        "is_active": False,
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
