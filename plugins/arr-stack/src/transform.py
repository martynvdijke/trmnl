#!/usr/bin/env python3
"""Arr Stack transform for trmnl-arr-stack.

One e-ink view over Prowlarr, Sonarr and Radarr. Any subset of the three
services can be configured with its own URL and API key; services left blank
are skipped. The poller cannot attach three different API keys to three
servers, so this transform performs the reads itself (stdlib urllib only) and
reshapes them for the Liquid views.

Endpoints used:
  * Prowlarr: GET /api/v1/health, /api/v1/indexer, /api/v1/indexerstatus
  * Sonarr / Radarr: GET /api/v3/health, /api/v3/queue, /api/v3/wanted/missing

Network requests are wrapped in try/except per service so one unreachable
server still leaves the others readable.
"""

import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# TRMNL stops a transform after 5 seconds, so requests run in parallel and
# each one is kept short.
_TIMEOUT = 3
_MAX_LISTED_ISSUES = 5
_MAX_MESSAGE = 140

# key, display name, API version, kind
_SERVICES = (
    ("prowlarr", "Prowlarr", "v1", "indexers"),
    ("sonarr", "Sonarr", "v3", "library"),
    ("radarr", "Radarr", "v3", "library"),
)


def _get(url, api_key):
    req = urllib.request.Request(url, headers={"X-Api-Key": api_key})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _num(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _trim(text):
    text = " ".join(str(text or "").split())
    if len(text) <= _MAX_MESSAGE:
        return text
    return text[: _MAX_MESSAGE - 3].rstrip() + "..."


def _issues_from_health(health):
    warnings = 0
    errors = 0
    messages = []
    if isinstance(health, list):
        for item in health:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type") or "warning").lower()
            if kind == "error":
                errors += 1
            else:
                warnings += 1
            message = _trim(item.get("message") or item.get("source") or "Health warning")
            if message:
                messages.append({"type": kind, "message": message})
    return warnings, errors, messages


def _fetch(service, base, api_key):
    key, name, api, kind = service
    out = {
        "key": key,
        "name": name,
        "ok": False,
        "queue": 0,
        "missing": 0,
        "warnings": 0,
        "errors": 0,
        "issue_count": 0,
        "indexers": 0,
        "indexers_total": 0,
        "indexers_failed": 0,
        "detail": "offline",
        "issues": [],
    }
    root = base + "/api/" + api
    paths = {"health": "/health"}
    if kind == "indexers":
        paths["indexer"] = "/indexer"
        paths["indexerstatus"] = "/indexerstatus"
    else:
        paths["queue"] = "/queue?page=1&pageSize=1"
        paths["missing"] = "/wanted/missing?page=1&pageSize=1"

    results = {}
    with ThreadPoolExecutor(max_workers=len(paths)) as pool:
        pending = [
            (name_, pool.submit(_get, root + path, api_key))
            for name_, path in paths.items()
        ]
        for name_, future in pending:
            try:
                results[name_] = future.result()
            except Exception:
                results[name_] = None

    if results.get("health") is None:
        return out

    out["ok"] = True
    warnings, errors, messages = _issues_from_health(results["health"])
    out["warnings"] = warnings
    out["errors"] = errors
    out["issue_count"] = warnings + errors
    out["issues"] = messages

    if kind == "indexers":
        indexers = results.get("indexer")
        if isinstance(indexers, list):
            out["indexers_total"] = len(indexers)
            out["indexers"] = sum(1 for i in indexers if isinstance(i, dict) and i.get("enable"))
        failing = results.get("indexerstatus")
        if isinstance(failing, list):
            ids = set()
            for entry in failing:
                if isinstance(entry, dict) and entry.get("indexerId") is not None:
                    ids.add(entry.get("indexerId"))
            out["indexers_failed"] = len(ids) if ids else len(failing)
        parts = []
        if out["indexers_total"]:
            parts.append("%d/%d indexers" % (out["indexers"], out["indexers_total"]))
        if out["indexers_failed"]:
            parts.append("%d failing" % out["indexers_failed"])
        out["detail"] = " · ".join(parts) if parts else "ok"
    else:
        queue = results.get("queue")
        missing = results.get("missing")
        if isinstance(queue, dict):
            out["queue"] = _num(queue.get("totalRecords"))
        if isinstance(missing, dict):
            out["missing"] = _num(missing.get("totalRecords"))
        out["detail"] = "%d queued · %d missing" % (out["queue"], out["missing"])
    return out


def run(input):
    try:
        fields = input["trmnl"]["plugin_settings"]["custom_fields_values"] or {}
    except (KeyError, TypeError):
        fields = {}

    configured = []
    for service in _SERVICES:
        key = service[0]
        url = str(fields.get(key + "_url") or "").strip().rstrip("/")
        if not url:
            continue
        api_key = str(fields.get(key + "_api_key") or "").strip()
        configured.append((service, url, api_key))

    if not configured:
        return {"error": "Add a Prowlarr, Sonarr or Radarr URL in this plugin's settings."}

    with ThreadPoolExecutor(max_workers=len(configured)) as pool:
        services = list(pool.map(lambda item: _fetch(*item), configured))

    reachable = sum(1 for s in services if s["ok"])
    all_issues = []
    for s in services:
        for item in s["issues"]:
            all_issues.append(
                {"service": s["name"], "type": item["type"], "message": item["message"]}
            )
    all_issues.sort(key=lambda i: 0 if i["type"] == "error" else 1)

    return {
        "configured": len(services),
        "reachable": reachable,
        "offline": len(services) - reachable,
        "queue": sum(s["queue"] for s in services),
        "missing": sum(s["missing"] for s in services),
        "warnings": sum(s["warnings"] for s in services),
        "errors": sum(s["errors"] for s in services),
        "issue_count": sum(s["issue_count"] for s in services),
        "indexers": sum(s["indexers"] for s in services),
        "indexers_total": sum(s["indexers_total"] for s in services),
        "indexers_failed": sum(s["indexers_failed"] for s in services),
        "services": services,
        "issues": all_issues[:_MAX_LISTED_ISSUES],
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
