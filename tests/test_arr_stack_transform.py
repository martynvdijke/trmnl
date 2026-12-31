"""Tests for the Arr Stack transform.

Run with: python3 tests/test_arr_stack_transform.py
"""

import importlib.util
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

_DIR = os.path.join(os.path.dirname(__file__), "..", "plugins", "arr-stack", "src")
_spec = importlib.util.spec_from_file_location("arr_stack_transform", os.path.join(_DIR, "transform.py"))
transform = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transform)


class _Resp:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._data


def _fixtures():
    return {
        "https://prowlarr.example.com/api/v1/health": [],
        "https://prowlarr.example.com/api/v1/indexer": [
            {"enable": True},
            {"enable": True},
            {"enable": True},
            {"enable": False},
        ],
        "https://prowlarr.example.com/api/v1/indexerstatus": [
            {"indexerId": 1, "mostRecentFailure": "2026-12-29T10:00:00Z"},
            {"indexerId": 1, "mostRecentFailure": "2026-12-30T10:00:00Z"},
            {"indexerId": 2, "mostRecentFailure": "2026-12-30T11:00:00Z"},
        ],
        "https://sonarr.example.com/api/v3/health": [
            {"type": "warning", "message": "Indexers unavailable due to failures"},
            {"type": "warning", "message": "Allowed Hosts is not configured"},
        ],
        "https://sonarr.example.com/api/v3/queue?page=1&pageSize=1": {"totalRecords": 4, "records": []},
        "https://sonarr.example.com/api/v3/wanted/missing?page=1&pageSize=1": {"totalRecords": 12, "records": []},
        "https://radarr.example.com/api/v3/health": [
            {"type": "error", "message": "Download client unreachable"},
        ],
        "https://radarr.example.com/api/v3/queue?page=1&pageSize=1": {"totalRecords": 2, "records": []},
        "https://radarr.example.com/api/v3/wanted/missing?page=1&pageSize=1": {"totalRecords": 5, "records": []},
    }


def _fields(**overrides):
    fields = {
        "prowlarr_url": "https://prowlarr.example.com",
        "prowlarr_api_key": "prowlarr-key",
        "sonarr_url": "https://sonarr.example.com",
        "sonarr_api_key": "sonarr-key",
        "radarr_url": "https://radarr.example.com",
        "radarr_api_key": "radarr-key",
    }
    fields.update(overrides)
    return fields


def _input(**overrides):
    return {"trmnl": {"plugin_settings": {"custom_fields_values": _fields(**overrides)}}}


def _fake_urlopen(fixtures, seen=None, fail_hosts=()):
    def opener(req, timeout=None):
        url = getattr(req, "full_url", str(req))
        if seen is not None:
            headers = {k.lower(): v for k, v in req.header_items()}
            seen.append({"url": url, "api_key": headers.get("x-api-key")})
        for host in fail_hosts:
            if host in url:
                raise urllib.error.URLError("connection refused")
        return _Resp(fixtures.get(url, {}))

    return opener


class TransformTest(unittest.TestCase):
    def test_missing_config(self):
        out = transform.run(_input(prowlarr_url="", sonarr_url="", radarr_url=""))
        self.assertIn("error", out)
        self.assertIn("Prowlarr", out["error"])

    @patch("urllib.request.urlopen")
    def test_merges_three_services(self, mocked):
        seen = []
        mocked.side_effect = _fake_urlopen(_fixtures(), seen=seen)
        out = transform.run(_input())
        self.assertEqual(out["configured"], 3)
        self.assertEqual(out["reachable"], 3)
        self.assertEqual(out["offline"], 0)
        self.assertEqual(out["queue"], 6)
        self.assertEqual(out["missing"], 17)
        self.assertEqual(out["issue_count"], 3)
        self.assertEqual(out["indexers"], 3)
        self.assertEqual(out["indexers_total"], 4)
        self.assertEqual(out["indexers_failed"], 2)
        self.assertEqual([s["name"] for s in out["services"]], ["Prowlarr", "Sonarr", "Radarr"])

        prowlarr = out["services"][0]
        self.assertIn("3/4 indexers", prowlarr["detail"])
        self.assertIn("2 failing", prowlarr["detail"])
        sonarr = out["services"][1]
        self.assertEqual(sonarr["queue"], 4)
        self.assertEqual(sonarr["missing"], 12)
        self.assertIn("4 queued", sonarr["detail"])

        # Errors sort before warnings across services.
        self.assertEqual(out["issues"][0]["type"], "error")
        self.assertEqual(out["issues"][0]["service"], "Radarr")
        self.assertEqual(out["issues"][1]["service"], "Sonarr")

        # API keys travel in headers, never in URLs.
        self.assertTrue(all("key" not in item["url"] for item in seen))
        self.assertEqual(
            {item["api_key"] for item in seen},
            {"prowlarr-key", "sonarr-key", "radarr-key"},
        )

    @patch("urllib.request.urlopen")
    def test_unreachable_service_still_shows_others(self, mocked):
        mocked.side_effect = _fake_urlopen(_fixtures(), fail_hosts=("sonarr.example.com",))
        out = transform.run(_input())
        self.assertEqual(out["configured"], 3)
        self.assertEqual(out["reachable"], 2)
        self.assertEqual(out["offline"], 1)
        sonarr = [s for s in out["services"] if s["key"] == "sonarr"][0]
        self.assertFalse(sonarr["ok"])
        self.assertEqual(sonarr["detail"], "offline")
        self.assertEqual(out["queue"], 2)
        self.assertEqual(out["missing"], 5)
        self.assertEqual(out["issue_count"], 1)

    @patch("urllib.request.urlopen")
    def test_only_configured_services_are_polled(self, mocked):
        seen = []
        mocked.side_effect = _fake_urlopen(_fixtures(), seen=seen)
        out = transform.run(
            _input(
                prowlarr_url="",
                prowlarr_api_key="",
                sonarr_url="",
                sonarr_api_key="",
            )
        )
        self.assertEqual(out["configured"], 1)
        self.assertEqual(out["reachable"], 1)
        self.assertEqual([s["key"] for s in out["services"]], ["radarr"])
        self.assertEqual(out["queue"], 2)
        self.assertEqual(out["indexers_total"], 0)
        self.assertTrue(all("radarr.example.com" in item["url"] for item in seen))

    @patch("urllib.request.urlopen")
    def test_missing_counts_default_to_zero(self, mocked):
        fixtures = _fixtures()
        del fixtures["https://sonarr.example.com/api/v3/queue?page=1&pageSize=1"]
        mocked.side_effect = _fake_urlopen(fixtures)
        out = transform.run(_input())
        sonarr = [s for s in out["services"] if s["key"] == "sonarr"][0]
        self.assertTrue(sonarr["ok"])
        self.assertEqual(sonarr["queue"], 0)
        self.assertEqual(sonarr["missing"], 12)
        self.assertIn("0 queued", sonarr["detail"])


if __name__ == "__main__":
    unittest.main()
