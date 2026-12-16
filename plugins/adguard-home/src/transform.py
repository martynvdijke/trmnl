#!/usr/bin/env python3
"""AdGuard Home stats transform for trmnl-adguard-home.

AdGuard Home exposes unauthenticated-by-default control endpoints that require
HTTP Basic auth. The poller cannot attach Basic credentials to the control
routes, so this transform performs the GETs itself (stdlib urllib only) and
reshapes the result for the Liquid templates.
"""

import base64
import json
import sys
import urllib.request


def _http(url, headers, timeout=10):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _num(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _normalize_blocked(entry):
    if isinstance(entry, dict):
        if "domain" in entry or "count" in entry:
            return {
                "domain": entry.get("domain") or "",
                "count": _num(entry.get("count")),
            }
        # AdGuard Home returns top_blocked_domains as {"example.com": 123}.
        if len(entry) == 1:
            domain, count = next(iter(entry.items()))
            return {"domain": str(domain), "count": _num(count)}
    if isinstance(entry, (list, tuple)) and len(entry) >= 2:
        return {"domain": str(entry[0]), "count": _num(entry[1])}
    return {"domain": "", "count": 0}


def _compact(value):
    """Compact large counts so they fit narrow TRMNL grid tiles."""
    if value >= 1_000_000:
        out = f"{value / 1_000_000:.2f}".rstrip("0").rstrip(".")
        return out + "M"
    if value >= 10_000:
        out = f"{value / 1_000:.1f}".rstrip("0").rstrip(".")
        return out + "k"
    return str(value)


def _hourly_series(stats):
    """Per-hour [{ts, y}] points for DNS queries and blocked requests.

    /control/stats returns parallel arrays of hourly values, oldest first,
    covering roughly the last 24 hours (the newest bucket is the current
    partial hour). Timestamps are reconstructed backwards from the current
    hour so the chart's x axis lines up with wall-clock time even though
    AdGuard does not send them.
    """
    def arr(key):
        v = stats.get(key)
        return v if isinstance(v, list) else []

    query_counts = arr("dns_queries")
    n = len(query_counts)
    if n == 0:
        return [], [], 0

    import datetime

    time_units = str(stats.get("time_units") or "hours").lower()
    is_days = time_units.startswith("day")
    step = 86400 if is_days else 3600
    midnight = datetime.datetime.now(datetime.timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    base = int(midnight.timestamp()) if is_days else int(
        datetime.datetime.now(datetime.timezone.utc).replace(
            minute=0, second=0, microsecond=0
        ).timestamp()
    )
    ts = [base - (n - 1 - i) * step for i in range(n)]

    blocked_per_hour = []
    raw_blocked = [
        arr("blocked_filtering"),
        arr("replaced_safebrowsing"),
        arr("replaced_parental"),
        arr("replaced_safesearch"),
    ]
    for i in range(n):
        total = 0
        for source in raw_blocked:
            if len(source) == n:
                total += _num(source[i])
        blocked_per_hour.append(total)

    queries_series = [{"ts": ts[i], "y": _num(query_counts[i])} for i in range(n)]
    blocked_series = [{"ts": ts[i], "y": blocked_per_hour[i]} for i in range(n)]
    span_hours = n * (24 if is_days else 1)
    return queries_series, blocked_series, span_hours


def run(input):
    url = ""
    username = ""
    password = ""
    try:
        fields = input["trmnl"]["plugin_settings"]["custom_fields_values"]
        url = fields.get("url") or ""
        username = fields.get("username") or ""
        password = fields.get("password") or ""
    except (KeyError, TypeError):
        pass
    if not url:
        return {"error": "Set the url custom field to your AdGuard Home server address."}

    base = url.rstrip("/")
    raw = "%s:%s" % (username, password)
    token = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    headers = {"Authorization": "Basic " + token}

    try:
        stats = _http(base + "/control/stats", headers) or {}
    except Exception:
        return {"error": "Could not fetch AdGuard stats. Check the url, username and password custom fields."}

    top_raw = stats.get("top_blocked_domains")
    if not isinstance(top_raw, list):
        top_raw = []

    blocked = (
        _num(stats.get("num_blocked_filtering"))
        + _num(stats.get("num_replaced_safebrowsing"))
        + _num(stats.get("num_replaced_parental"))
        + _num(stats.get("num_replaced_safesearch"))
    )
    queries = _num(stats.get("num_dns_queries"))
    blocked_pct = round(blocked / queries * 100) if queries else 0

    top_blocked = [_normalize_blocked(e) for e in top_raw[:3]]
    top_blocked_domain = top_blocked[0]["domain"] if top_blocked else ""

    queries_series, blocked_series, span_hours = _hourly_series(stats)

    return {
        "queries": queries,
        "blocked": blocked,
        "blocked_pct": blocked_pct,
        "queries_display": _compact(queries),
        "blocked_display": _compact(blocked),
        "top_blocked": top_blocked,
        "top_blocked_domain": top_blocked_domain,
        "queries_series": queries_series,
        "blocked_series": blocked_series,
        "span_hours": span_hours,
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
