"""Tests for the AdGuard Home transform.

Run with: python3 tests/test_adguard_transform.py
"""

import importlib.util
import json
import os
import unittest
from unittest.mock import patch

_DIR = os.path.join(os.path.dirname(__file__), "..", "plugins", "adguard-home", "src")
_spec = importlib.util.spec_from_file_location("adguard_transform", os.path.join(_DIR, "transform.py"))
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


def _fake_urlopen(req, timeout=None):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    if url.endswith("/control/stats"):
        return _Resp({
            "num_dns_queries": 10000,
            "num_blocked_filtering": 1500,
            "dns_queries": [10, 20, 30],
            "blocked_filtering": [1, 2, 3],
            "replaced_safebrowsing": [0, 1, 0],
            "replaced_parental": [0, 0, 1],
            "top_blocked_domains": [
                {"ads.example.com": 500},
                {"tracker.net": 300},
                {"spam.com": 100},
            ],
        })
    return _Resp({})


def _input(url="https://adguard.example.com", username="u", password="p"):
    return {
        "trmnl": {
            "plugin_settings": {
                "custom_fields_values": {
                    "url": url,
                    "username": username,
                    "password": password,
                }
            }
        }
    }


class TransformTest(unittest.TestCase):
    @patch("urllib.request.urlopen", _fake_urlopen)
    def test_missing_url(self, *_):
        out = transform.run({"trmnl": {"plugin_settings": {"custom_fields_values": {"url": ""}}}})
        self.assertIn("error", out)

    @patch("urllib.request.urlopen", _fake_urlopen)
    def test_stats_reshaped(self, *_):
        out = transform.run(_input())
        self.assertEqual(out["queries"], 10000)
        self.assertEqual(out["blocked"], 1500)
        self.assertEqual(out["blocked_pct"], 15)
        self.assertEqual(len(out["top_blocked"]), 3)
        self.assertEqual(out["top_blocked_domain"], "ads.example.com")
        self.assertEqual(out["top_blocked"][1]["domain"], "tracker.net")

    @patch("urllib.request.urlopen", _fake_urlopen)
    def test_hourly_series_and_compact_counts(self, *_):
        out = transform.run(_input())
        self.assertEqual(len(out["queries_series"]), 3)
        self.assertEqual(out["queries_series"][1]["y"], 20)
        self.assertEqual(out["blocked_series"][1]["y"], 3)
        self.assertEqual(out["queries_display"], "10k")
        self.assertEqual(out["top_blocked"][0]["domain"], "ads.example.com")
        self.assertEqual(out["top_blocked"][0]["count"], 500)
        self.assertEqual(out["span_hours"], 3)

    @patch("urllib.request.urlopen", _fake_urlopen)
    def test_day_units_span(self, *_):
        with patch.object(transform, "_http") as http:
            http.return_value = {
                "time_units": "days",
                "dns_queries": [1, 2, 3, 4, 5, 6, 7],
                "blocked_filtering": [0, 0, 0, 0, 0, 0, 0],
            }
            out = transform.run(_input())
        self.assertEqual(out["span_hours"], 7 * 24)
        self.assertEqual(len(out["queries_series"]), 7)
        self.assertEqual(out["queries_series"][1]["ts"] - out["queries_series"][0]["ts"], 86400)


if __name__ == "__main__":
    unittest.main()
