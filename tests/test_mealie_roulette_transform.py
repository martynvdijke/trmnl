import importlib.util
import json
import os
import urllib.request
from unittest import mock
import unittest

SPEC = importlib.util.spec_from_file_location(
    "mealie_roulette_transform",
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "plugins",
        "mealie-roulette",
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


def _input(url=None, api_key=None, category=None, items=None):
    d = {"trmnl": {"plugin_settings": {"custom_fields_values": {}}}}
    if url is not None:
        d["trmnl"]["plugin_settings"]["custom_fields_values"]["url"] = url
    if api_key is not None:
        d["trmnl"]["plugin_settings"]["custom_fields_values"]["api_key"] = api_key
    if category is not None:
        d["trmnl"]["plugin_settings"]["custom_fields_values"]["category"] = category
    if items is not None:
        d["items"] = items
    return d


def _recipes():
    return [
        {
            "id": "r1",
            "slug": "pancakes",
            "name": "Pancakes",
            "description": "Fluffy",
            "image": "pancakes.jpg",
            "recipeServings": 4,
            "recipeYield": "4 servings",
            "prepTime": "PT10M",
            "cookTime": "PT20M",
            "totalTime": "PT30M",
            "rating": 5,
            "recipeCategory": [{"name": "Breakfast"}],
            "tags": [{"name": "easy"}],
        },
        {
            "id": "r2",
            "slug": "winter-stew",
            "name": "Winter Stew",
            "description": "Hot",
            "image": "stew.jpg",
            "recipeServings": 2,
            "recipeYield": "2 servings",
            "prepTime": "PT5M",
            "cookTime": "PT15M",
            "totalTime": "PT20M",
            "rating": 4,
            "recipeCategory": ["Dinner"],
            "tags": [{"name": "Winter"}],
        },
    ]


class TransformTest(unittest.TestCase):
    def test_missing_url_returns_error(self):
        out = transform.run(_input(api_key="secret", items=_recipes()))
        self.assertIn("error", out)
        out2 = transform.run({"items": _recipes()})
        self.assertIn("error", out2)

    def test_empty_items_returns_error(self):
        out = transform.run(_input(url="https://mealie.local", api_key="", items=[]))
        self.assertIn("error", out)

    def test_category_filter_matches_dict_category_case_insensitive(self):
        with mock.patch.object(transform.random, "randrange", return_value=0):
            out = transform.run(
                _input(
                    url="https://mealie.local",
                    api_key="",
                    category="  breakfast ",
                    items=_recipes(),
                )
            )
        self.assertNotIn("error", out)
        self.assertEqual(out["slug"], "pancakes")
        self.assertEqual(out["category_filter"], "breakfast")

    def test_category_filter_matches_tag_string_case_insensitive(self):
        with mock.patch.object(transform.random, "randrange", return_value=0):
            out = transform.run(
                _input(
                    url="https://mealie.local",
                    api_key="",
                    category="winter",
                    items=_recipes(),
                )
            )
        self.assertNotIn("error", out)
        self.assertEqual(out["slug"], "winter-stew")

    def test_category_no_match_returns_error(self):
        out = transform.run(
            _input(
                url="https://mealie.local",
                api_key="",
                category="dessert",
                items=_recipes(),
            )
        )
        self.assertIn("error", out)
        self.assertEqual(out["error"], "No recipes found for that category or tag.")

    def test_random_selection_uses_randrange(self):
        items = _recipes()
        with mock.patch.object(transform.random, "randrange", return_value=1) as rr:
            out = transform.run(_input(url="https://mealie.local", api_key="", items=items))
        rr.assert_called_once_with(len(items))
        self.assertNotIn("error", out)
        self.assertEqual(out["slug"], "winter-stew")
        self.assertEqual(out["category_filter"], "")
        self.assertEqual(out["ingredients"], [])
        self.assertEqual(out["instructions"], [])

    def test_detail_fetch_with_api_key(self):
        items = _recipes()
        detail = {
            "recipeIngredient": [
                {"quantity": "2", "unit": {"name": "cups"}, "food": {"name": "flour"}, "note": "", "display": ""},
                {"quantity": "", "unit": {}, "food": {}, "note": "", "display": "salt to taste"},
                {"quantity": "0.0", "unit": {}, "food": {}, "note": "", "display": "0.0"},
            ],
            "recipeInstructions": [{"text": "Mix flour"}, {"text": "Bake"}, {"text": "  "}],
        }
        captured = {}

        def fake_open(req, *a, **k):
            u = _url_of(req)
            captured["url"] = u
            self.assertIn("/api/recipes/winter-stew", u)
            return _Resp(detail)

        with mock.patch.object(transform.random, "randrange", return_value=1), mock.patch.object(
            urllib.request, "urlopen", fake_open
        ):
            out = transform.run(
                _input(url="https://mealie.local/", api_key="secret", items=items)
            )
        self.assertNotIn("error", out)
        self.assertNotIn("//api", captured["url"])
        self.assertEqual(captured["url"], "https://mealie.local/api/recipes/winter-stew")
        self.assertEqual(out["ingredients"], ["2 cups flour", "salt to taste"])
        self.assertEqual(out["instructions"], ["Mix flour", "Bake"])

    def test_detail_fetch_failure_falls_back_to_summary(self):
        items = _recipes()

        def failing(url, *a, **k):
            raise Exception("network fail")

        with mock.patch.object(transform.random, "randrange", return_value=1), mock.patch.object(
            urllib.request, "urlopen", failing
        ):
            out = transform.run(_input(url="https://mealie.local", api_key="secret", items=items))
        self.assertNotIn("error", out)
        self.assertEqual(out["slug"], "winter-stew")
        self.assertEqual(out["ingredients"], [])
        self.assertEqual(out["instructions"], [])


if __name__ == "__main__":
    unittest.main()
