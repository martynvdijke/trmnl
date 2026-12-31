import datetime
import importlib.util
import json
import os
import urllib.request
from unittest import mock
import unittest

SPEC = importlib.util.spec_from_file_location(
    "mealie_favourites_transform",
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "plugins",
        "mealie-favourites",
        "src",
        "transform.py",
    ),
)
transform = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transform)


class _Resp:
    def __init__(self, obj):
        self._o = obj

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        if isinstance(self._o, (dict, list)):
            return json.dumps(self._o).encode()
        return self._o.encode()


def _url_of(url):
    return getattr(url, "full_url", str(url))


def _input(url=None, api_key=None, ratings=None):
    d = {"trmnl": {"plugin_settings": {"custom_fields_values": {}}}}
    if url is not None:
        d["trmnl"]["plugin_settings"]["custom_fields_values"]["url"] = url
    if api_key is not None:
        d["trmnl"]["plugin_settings"]["custom_fields_values"]["api_key"] = api_key
    if ratings is not None:
        d["ratings"] = ratings
    return d


def _ratings():
    return [
        {"recipeId": "r2", "isFavorite": True, "rating": 3},
        {"recipeId": "r1", "isFavorite": True, "rating": 5},
        {"recipeId": "r3", "isFavorite": False, "rating": 4},
    ]


def _detail(recipe_id, rating=None):
    return {
        "id": recipe_id,
        "slug": "slug-" + recipe_id,
        "name": "Dish " + recipe_id,
        "description": "Tasty",
        "image": "image.jpg",
        "recipeServings": 4,
        "recipeYield": "4 servings",
        "prepTime": "PT10M",
        "cookTime": "PT20M",
        "totalTime": "PT30M",
        "rating": rating,
        "recipeCategory": [{"name": "Dinner"}],
        "tags": [{"name": "comfort"}],
        "recipeIngredient": [
            {"quantity": "2", "unit": {"name": "cups"}, "food": {"name": "flour"}, "note": "", "display": ""},
            {"quantity": "", "unit": {}, "food": {}, "note": "", "display": "salt to taste"},
        ],
        "recipeInstructions": [{"text": "Mix"}, {"text": "Bake"}],
    }


class TransformTest(unittest.TestCase):
    def test_missing_url_returns_error(self):
        out = transform.run(_input(api_key="secret", ratings=_ratings()))
        self.assertIn("error", out)
        out2 = transform.run({"ratings": _ratings()})
        self.assertIn("error", out2)

    def test_missing_api_key_returns_error(self):
        out = transform.run(_input(url="https://mealie.local", api_key="", ratings=_ratings()))
        self.assertIn("error", out)
        self.assertIn("api_key", out["error"])

    def test_empty_favorites_returns_error(self):
        ratings = [{"recipeId": "r1", "isFavorite": False}]
        out = transform.run(_input(url="https://mealie.local", api_key="secret", ratings=ratings))
        self.assertIn("error", out)
        out2 = transform.run(_input(url="https://mealie.local", api_key="secret", ratings=[]))
        self.assertIn("error", out2)

    def test_filters_and_selects_favorite(self):
        favorites = sorted(
            [r for r in _ratings() if r.get("isFavorite")],
            key=lambda r: str(r.get("recipeId", "")),
        )
        expected = favorites[datetime.date.today().toordinal() % len(favorites)]
        captured = {}

        def fake_open(req, *a, **k):
            u = _url_of(req)
            captured["url"] = u
            captured["headers"] = getattr(req, "headers", {})
            return _Resp(_detail(expected["recipeId"], rating=None))

        with mock.patch.object(urllib.request, "urlopen", fake_open):
            out = transform.run(
                _input(url="https://mealie.local/", api_key="secret", ratings=_ratings())
            )

        self.assertNotIn("error", out)
        self.assertIn(f"/api/recipes/{expected['recipeId']}", captured["url"])
        self.assertNotIn("//api", captured["url"])
        self.assertEqual(out["slug"], "slug-" + expected["recipeId"])
        self.assertEqual(out["name"], "Dish " + expected["recipeId"])
        self.assertEqual(out["favorite_count"], 2)
        # fallback to favorite entry rating when detail rating is None
        self.assertEqual(out["rating"], expected["rating"])
        self.assertEqual(out["ingredients"], ["2 cups flour", "salt to taste"])
        self.assertEqual(out["instructions"], ["Mix", "Bake"])
        self.assertEqual(
            out["image"],
            f"https://mealie.local/api/media/recipes/{expected['recipeId']}/images/original.webp",
        )
        self.assertEqual(out["url"], f"https://mealie.local/recipe/slug-{expected['recipeId']}")

    def test_detail_rating_preserved_when_present(self):
        favorites = sorted(
            [r for r in _ratings() if r.get("isFavorite")],
            key=lambda r: str(r.get("recipeId", "")),
        )
        expected = favorites[datetime.date.today().toordinal() % len(favorites)]

        def fake_open(req, *a, **k):
            return _Resp(_detail(expected["recipeId"], rating=9))

        with mock.patch.object(urllib.request, "urlopen", fake_open):
            out = transform.run(
                _input(url="https://mealie.local", api_key="secret", ratings=_ratings())
            )
        self.assertNotIn("error", out)
        self.assertEqual(out["rating"], 9)

    def test_detail_fetch_failure_returns_error(self):
        def failing(url, *a, **k):
            raise Exception("network fail")

        with mock.patch.object(urllib.request, "urlopen", failing):
            out = transform.run(
                _input(url="https://mealie.local", api_key="secret", ratings=_ratings())
            )
        self.assertIn("error", out)
        self.assertIn("Could not load", out["error"])


if __name__ == "__main__":
    unittest.main()
