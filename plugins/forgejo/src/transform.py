#!/usr/bin/env python3
"""Forgejo PRs/issues/CI transform for trmnl-forgejo.

Forgejo requires a token. This transform reads the authenticated user's open
issues (which include pull requests) and splits them by the presence of the
``pull_request`` field, then best-effort checks the CI (Forgejo Actions) runs
across the user's repositories to surface running workflows and the latest run
result.

Network is attempted but wrapped in try/except so a missing server or an
offline sandbox degrades to a clear error rather than a crash.
"""

import json
import sys
import urllib.request


def _http(method, url, headers=None, data=None, timeout=10):
    req = urllib.request.Request(
        url, data=data, headers=headers or {}, method=method
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _as_list(payload, key):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get(key, [])
    return []


def run(input):
    url = ""
    api_key = ""
    try:
        fields = input["trmnl"]["plugin_settings"]["custom_fields_values"]
        url = fields.get("url") or ""
        api_key = fields.get("api_key") or ""
    except (KeyError, TypeError):
        pass
    if not url:
        return {"error": "Set the url custom field to your Forgejo instance address."}

    base = url.rstrip("/")
    headers = {
        "Authorization": "token " + api_key,
        "Content-Type": "application/json",
    }

    # Search issues assigned to or created by the user; PRs carry a pull_request field.
    try:
        items = _as_list(
            _http("GET", base + "/api/v1/repos/issues/search?state=open&limit=50", headers),
            "data",
        ) or []
    except Exception:
        return {"error": "Could not reach Forgejo at " + base + "/api/v1/repos/issues/search"}

    pr_list = []
    open_issues = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        if it.get("pull_request"):
            repo = (it.get("repository") or {}).get("full_name", "")
            pr_list.append({"title": it.get("title", ""), "repo": repo})
        else:
            open_issues += 1

    ci_running = 0
    last_ci = ""
    latest_key = ""
    try:
        repos = _as_list(_http("GET", base + "/api/v1/user/repos?limit=20", headers), "data") or []
    except Exception:
        repos = []
    for repo in repos[:20]:
        if not isinstance(repo, dict):
            continue
        full = repo.get("full_name", "")
        if not full:
            continue
        try:
            runs = _as_list(
                _http("GET", base + "/api/v1/repos/" + full + "/actions/runs?limit=10", headers),
                "workflow_runs",
            ) or []
        except Exception:
            # Repositories without Actions enabled answer 404; skip them.
            continue
        for r in runs:
            if not isinstance(r, dict):
                continue
            if r.get("status") == "running":
                ci_running += 1
                continue
            conclusion = r.get("conclusion") or r.get("status") or ""
            if not conclusion:
                continue
            key = str(r.get("updated_at") or r.get("created_at") or "")
            if not last_ci or (key and key >= latest_key):
                last_ci = conclusion
                latest_key = key

    return {
        "open_prs": len(pr_list),
        "prs": pr_list[:10],
        "open_issues": open_issues,
        "ci_running": ci_running,
        "last_ci": last_ci,
    }


if __name__ == "__main__":
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    print(json.dumps(run(payload)))
