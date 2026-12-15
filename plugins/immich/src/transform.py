#!/usr/bin/env python3
"""Reshapes the Immich random-search response for the TRMNL Liquid templates.

The plugin polls POST /api/search/random with an x-api-key header. Immich
returns an array of assets, which the poller wraps as {"data": [...]}. On a
failed request (e.g. a 422 from an invalid filter) the poller hands this
script an empty object.

run(input) returns a single-photo payload:

    { id, title, date, make, model, lens_model, focal_length, iso,
      exposure_time, f_number, width, height, file_size, city, state,
      country, album_ids, person_ids, image: "/api/trmnl/photo/<id>" }

or an error card when nothing could be fetched.

album_id / person_id are accepted as JSON arrays or as comma/newline-separated
IDs; normalize_ids() turns either form into a JSON array string. When a
proxy_url is configured the image points at the TRMNL photo proxy instead of
embedding the Immich API key in the image URL.
"""

import json
import re
import sys
from urllib.parse import quote, urlsplit, urlunsplit


def _split_id_text(text):
    """Split comma/newline/whitespace-separated IDs into a clean list."""
    tokens = []
    for chunk in re.split(r"[,\s]+", text.strip()):
        token = chunk.strip().strip("[]\"'")
        if token:
            tokens.append(token)
    return tokens


def normalize_ids(value):
    """Normalize a JSON array or comma/newline-separated string to JSON array string."""
    if isinstance(value, (list, tuple)):
        items = value
    else:
        text = str(value or "").strip()
        if not text:
            return "[]"
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, list):
            items = parsed
        else:
            items = _split_id_text(text)
    ids = [str(item).strip() for item in items]
    ids = [item for item in ids if item]
    return json.dumps(ids)


def _exif(asset):
    return asset.get("exifInfo") or {}


def _num(d, key):
    try:
        return int(d.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _proxy_image(proxy_url, asset_id):
    """Build a proxy photo URL, preserving any query (e.g. ?token=...)."""
    if not proxy_url or not asset_id:
        return ""
    parts = urlsplit(proxy_url)
    path = parts.path.rstrip("/") + "/api/trmnl/photo/" + quote(asset_id, safe="")
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def run(input):
    data = input.get("data") if isinstance(input, dict) else input
    assets = data if isinstance(data, list) else []
    assets = [a for a in assets if (a.get("type") or "IMAGE") == "IMAGE"]
    if not assets:
        return {
            "error": "No photos found. Check that album_id and person_id contain valid UUIDs (comma or newline separated, or a JSON array), and that the URL and API key are correct."
        }

    settings = {}
    try:
        settings = input["trmnl"]["plugin_settings"]["custom_fields_values"]
    except (KeyError, TypeError):
        pass
    base_url = (settings.get("url") or "").rstrip("/")
    api_key = settings.get("api_key") or ""
    proxy_url = (settings.get("proxy_url") or "").strip()

    # Normalize filters for validation/reflection even though the request body
    # is rendered by TRMNL with the same comma/newline-friendly Liquid filters.
    album_ids = normalize_ids(settings.get("album_id"))
    person_ids = normalize_ids(settings.get("person_id"))

    asset = assets[0]
    asset_id = asset.get("id") or ""
    exif = _exif(asset)
    title = exif.get("description") or asset.get("originalFileName") or ""

    if proxy_url and asset_id:
        image = _proxy_image(proxy_url, asset_id)
    elif base_url and api_key and asset_id:
        image = (
            base_url
            + "/api/assets/"
            + asset_id
            + "/thumbnail?size=preview&apiKey="
            + api_key
        )
    else:
        image = ""

    return {
        "id": asset_id,
        "title": title,
        "date": asset.get("fileCreatedAt") or "",
        "make": exif.get("make") or "",
        "model": exif.get("model") or "",
        "lens_model": exif.get("lensModel") or "",
        "focal_length": exif.get("focalLength") or 0,
        "iso": _num(exif, "iso"),
        "exposure_time": exif.get("exposureTime") or "",
        "f_number": exif.get("fNumber") or 0,
        "width": _num(asset, "width"),
        "height": _num(asset, "height"),
        "file_size": _num(exif, "fileSizeInByte"),
        "city": exif.get("city") or "",
        "state": exif.get("state") or "",
        "country": exif.get("country") or "",
        "album_ids": album_ids,
        "person_ids": person_ids,
        "image": image,
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
