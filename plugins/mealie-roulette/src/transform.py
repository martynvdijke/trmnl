"""Recipe Roulette transform for trmnl-mealie-roulette.

The polled payload is Mealie's recipe list (pagination object) plus the
`trmnl` namespace. This transform optionally filters by category or tag, picks
a random recipe, and enriches it with full details from Mealie when available.
"""

import json
import random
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


def _fetch_detail(url, api_key, slug):
    """Fetch full recipe details. Returns dict or None on any failure."""
    try:
        target = f"{url}/api/recipes/{_esc(slug)}"
        req = urllib.request.Request(target, headers={"Authorization": f"Bearer {api_key}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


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


def _names(entries):
    out = []
    for entry in entries or []:
        if isinstance(entry, dict):
            out.append(_text(entry.get("name", "")))
        else:
            out.append(_text(entry))
    return out


def _matches_category(recipe, category):
    needle = category.strip().lower()
    if not needle:
        return True
    names = _names(recipe.get("recipeCategory")) + _names(recipe.get("tags"))
    return any(name.strip().lower() == needle for name in names)


def run(input_data):
    url = ""
    api_key = ""
    category = ""
    try:
        fields = input_data["trmnl"]["plugin_settings"]["custom_fields_values"]
        url = fields.get("url") or ""
        api_key = fields.get("api_key") or ""
        category = fields.get("category") or ""
    except (KeyError, TypeError):
        pass
    if not url:
        return {"error": "Set the url custom field to your Mealie instance address."}

    category = _text(category).strip()
    items = (input_data.get("items") or []) if isinstance(input_data, dict) else []
    if not items:
        return {
            "error": "No recipes found in this Mealie instance. Check the url and api_key custom fields."
        }

    pool = [r for r in items if _matches_category(r, category)] if category else items
    if not pool:
        return {"error": "No recipes found for that category or tag."}

    recipe = pool[random.randrange(len(pool))]
    base_url = url.rstrip("/")
    detail = (
        _fetch_detail(base_url, api_key, recipe.get("slug", "")) if api_key else None
    )
    card = _summary_card(recipe, base_url, detail)
    card["category_filter"] = category
    return card


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
