"""Favourites transform for trmnl-mealie-favourites.

The polled payload is Mealie's favourites response (recipe ratings) plus the
`trmnl` namespace. This transform filters the favourites, picks one
deterministically per day, and enriches it with full details from Mealie.
"""

import datetime
import json
import sys
import urllib.parse
import urllib.request


def _esc(s):
    return urllib.parse.quote(s, safe="")


def _text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _format_ingredient(ing):
    """Render an ingredient as 'qty unit food — note', skipping empties."""
    qty = _text(ing.get("quantity", "")).strip()
    unit = (ing.get("unit") or {}).get("name", "")
    food = (ing.get("food") or {}).get("name", "")
    note = _text(ing.get("note", "")).strip()
    display = _text(ing.get("display", "")).strip()
    if display:
        return display
    parts = [p for p in (qty, unit, food) if p]
    text = " ".join(parts).strip()
    if note:
        text = f"{text} — {note}"
    return text


def _day_index():
    """Stable within a day, rotates daily."""
    return datetime.date.today().toordinal()


def _fetch_detail(url, api_key, recipe_id):
    """Fetch full recipe details. Returns dict or None on any failure."""
    try:
        target = f"{url}/api/recipes/{_esc(recipe_id)}"
        req = urllib.request.Request(target, headers={"Authorization": f"Bearer {api_key}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _names(entries):
    out = []
    for entry in entries or []:
        if isinstance(entry, dict):
            out.append(_text(entry.get("name", "")))
        else:
            out.append(_text(entry))
    return out


def _summary_card(recipe, url, detail):
    image = ""
    if recipe.get("image"):
        image = (
            f"{url}/api/media/recipes/{recipe.get('id', '')}/images/original.webp"
        )

    card = {
        "name": recipe.get("name", ""),
        "slug": recipe.get("slug", ""),
        "description": recipe.get("description", "") or "",
        "image": image,
        "servings": recipe.get("recipeServings"),
        "yield": recipe.get("recipeYield", ""),
        "prep_time": recipe.get("prepTime", ""),
        "cook_time": recipe.get("cookTime", ""),
        "total_time": recipe.get("totalTime", ""),
        "rating": recipe.get("rating"),
        "categories": _names(recipe.get("recipeCategory")),
        "tags": _names(recipe.get("tags")),
        "url": f"{url}/recipe/{recipe.get('slug', '')}",
    }

    if detail:
        ingredients = []
        for item in detail.get("recipeIngredient") or []:
            text = _format_ingredient(item).strip()
            if text and text not in ("0", "0.0"):
                ingredients.append(text)
        card["ingredients"] = ingredients
        card["instructions"] = [
            _text(i.get("text", "")).strip()
            for i in (detail.get("recipeInstructions") or [])
            if _text(i.get("text", "")).strip()
        ]
    else:
        card["ingredients"] = []
        card["instructions"] = []
    return card


def run(input_data):
    url = ""
    api_key = ""
    try:
        url = input_data["trmnl"]["plugin_settings"]["custom_fields_values"]["url"]
        api_key = input_data["trmnl"]["plugin_settings"]["custom_fields_values"]["api_key"]
    except (KeyError, TypeError):
        pass
    if not url:
        return {"error": "Set the url custom field to your Mealie instance address."}
    if not api_key:
        return {"error": "Set the api_key custom field to your Mealie API token."}

    ratings = (input_data.get("ratings") or []) if isinstance(input_data, dict) else []
    favorites = [
        r for r in ratings if isinstance(r, dict) and r.get("isFavorite")
    ]
    if not favorites:
        return {"error": "No favourite recipes found in Mealie."}

    favorites.sort(key=lambda r: str(r.get("recipeId", "")))
    entry = favorites[_day_index() % len(favorites)]
    recipe_id = entry.get("recipeId", "")

    base_url = url.rstrip("/")
    detail = _fetch_detail(base_url, api_key, recipe_id)
    if not detail:
        return {"error": "Could not load favourite recipe details."}

    recipe = dict(detail)
    if recipe.get("rating") is None:
        recipe["rating"] = entry.get("rating")

    card = _summary_card(recipe, base_url, detail)
    card["favorite_count"] = len(favorites)
    return card


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
