#!/usr/bin/env python3
"""Coming Soon transform for trmnl-coming-soon.

Works for both Sonarr and Radarr. The calendar endpoint returns episodes
(when an item has a "series" key) and movies (otherwise). This transform
fetches the next two weeks of releases, keeps only those still in the future,
sorts them, and uses the poster address supplied by Sonarr/Radarr so the TRMNL
device can fetch art without receiving the API key.
"""

import datetime
import json
import sys
import urllib.request


def _http(url, headers=None, timeout=10):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse(dt):
    if not dt:
        return None
    s = str(dt).replace("Z", "+00:00")
    try:
        return datetime.datetime.fromisoformat(s)
    except Exception:
        return None


def _poster(base, images, poster_id):
    if isinstance(images, list):
        for image in images:
            if not isinstance(image, dict):
                continue
            if image.get("coverType") == "poster":
                remote = image.get("remoteUrl") or image.get("url")
                if remote:
                    return remote
    if poster_id:
        return base + "/MediaCover/" + str(poster_id) + "/poster.jpg"
    return None


def run(input):
    url = ""
    api_key = ""
    utc_offset = 0
    try:
        fields = input["trmnl"]["plugin_settings"]["custom_fields_values"]
        url = fields.get("url") or ""
        api_key = fields.get("api_key") or ""
        utc_offset = int(input.get("trmnl", {}).get("user", {}).get("utc_offset") or 0)
    except (KeyError, TypeError, ValueError):
        pass
    if not url:
        return {"error": "Set the url custom field to your Sonarr/Radarr server address."}

    base = url.rstrip("/")
    now = datetime.datetime.now(datetime.timezone.utc)
    start = now.strftime("%Y-%m-%d")
    end = (now + datetime.timedelta(days=14)).strftime("%Y-%m-%d")
    cal_url = (
        base
        + "/api/v3/calendar?start="
        + start
        + "&end="
        + end
        + "&includeSeries=true"
    )

    try:
        items = _http(cal_url, {"X-Api-Key": api_key}) or []
    except Exception:
        return {"error": "Could not fetch the Sonarr/Radarr calendar. Check the url and api_key custom fields."}
    if not isinstance(items, list):
        items = []

    offset = datetime.timedelta(seconds=utc_offset)
    collected = []
    for it in items:
        if not isinstance(it, dict):
            continue

        series = it.get("series")
        if isinstance(series, dict):
            kind = "Episode"
            series_title = series.get("title") or ""
            poster_id = series.get("id")
            images = series.get("images") or it.get("images") or []
            air = _parse(it.get("airDateUtc"))
            title = it.get("title") or ""
            subtitle = series_title
        else:
            kind = "Movie"
            series_title = ""
            poster_id = it.get("id")
            images = it.get("images") or []
            air = _parse(
                it.get("airDateUtc")
                or it.get("digitalRelease")
                or it.get("physicalRelease")
                or it.get("inCinemas")
            )
            title = it.get("title") or ""
            subtitle = str(it.get("year") or "")

        if air is None or air < now:
            continue

        poster = _poster(base, images, poster_id)
        if not poster:
            continue

        collected.append(
            {
                "title": title,
                "series": series_title,
                "kind": kind,
                "subtitle": subtitle,
                "poster": poster,
                "_dt": air,
            }
        )

    collected.sort(key=lambda x: x["_dt"])
    out = []
    for c in collected:
        dt = c.pop("_dt")
        c["air"] = (dt + offset).strftime("%b %d %H:%M")
        out.append(c)

    movies = sum(1 for c in out if c["kind"] == "Movie")
    episodes = sum(1 for c in out if c["kind"] == "Episode")

    return {
        "count": len(out),
        "movies": movies,
        "episodes": episodes,
        "window_days": 14,
        "items": out,
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
