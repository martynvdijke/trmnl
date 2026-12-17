#!/usr/bin/env python3
"""Uptime Kuma status transform for trmnl-uptime-kuma.

Uptime Kuma exposes a public Status Page API at
GET /api/status-page/{slug} and monitor heartbeats at
GET /api/status-page/heartbeat/{slug}. This transform reads both, flattens
the public groups, and derives up/down/pending monitor state.
"""

import json
import sys
import urllib.request


def _http(url, timeout=10):
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _status_from_heartbeat(beats):
    if not isinstance(beats, list) or not beats:
        return "pending", ""
    last = beats[-1]
    if not isinstance(last, dict):
        return "pending", ""
    value = last.get("status")
    message = last.get("msg") or last.get("message") or ""
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = -1
    if value == 1:
        return "up", message
    if value == 0:
        return "down", message
    return "pending", message


def run(input):
    url = ""
    slug = ""
    try:
        fields = input["trmnl"]["plugin_settings"]["custom_fields_values"]
        url = fields.get("url") or ""
        slug = fields.get("slug") or ""
    except (KeyError, TypeError):
        pass
    if not url:
        return {"error": "Set the url custom field to your Uptime Kuma server address."}
    if not slug:
        return {"error": "Set the slug custom field to your Uptime Kuma status page slug."}

    base = url.rstrip("/")
    try:
        data = _http(base + "/api/status-page/" + slug) or {}
    except Exception:
        return {"error": "Could not fetch the Uptime Kuma status page. Check the url and slug custom fields."}

    monitors = []
    groups = data.get("publicGroupList") if isinstance(data, dict) else None
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            for m in group.get("monitorList") or []:
                if isinstance(m, dict):
                    monitors.append(m)
    if not monitors and isinstance(data, dict) and isinstance(data.get("monitors"), list):
        # Fallback for older/alternative status-page responses.
        monitors = [m for m in data["monitors"] if isinstance(m, dict)]

    beat_map = {}
    try:
        hb = _http(base + "/api/status-page/heartbeat/" + slug) or {}
        if isinstance(hb, dict) and isinstance(hb.get("heartbeatList"), dict):
            beat_map = hb["heartbeatList"]
    except Exception:
        beat_map = {}

    up = 0
    down = 0
    pending = 0
    rows = []
    down_monitors = []
    for m in monitors:
        mid = str(m.get("id") or "")
        beats = beat_map.get(mid) if mid else None
        status, message = _status_from_heartbeat(beats)
        name = m.get("name") or ""
        if status == "up":
            up += 1
        elif status == "down":
            down += 1
            down_monitors.append({"name": name, "message": message})
        else:
            pending += 1
        rows.append(
            {
                "id": mid,
                "name": name,
                "status": status,
                "message": message,
            }
        )

    order = {"down": 0, "pending": 1, "up": 2}
    rows.sort(key=lambda r: order.get(r["status"], 1))
    total = len(rows)
    return {
        "total": total,
        "up": up,
        "down": down,
        "pending": pending,
        "down_monitors": down_monitors,
        "monitors": rows,
        "all_up": total > 0 and down == 0 and pending == 0,
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
