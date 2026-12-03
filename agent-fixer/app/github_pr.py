"""PR-skapande via GitHub REST API (kräver GITHUB_TOKEN — Contents RW + Pull requests RW)."""
from __future__ import annotations

import os

import httpx

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
# "ägare/repo" för felfixarens PR:er, bara från .env (paketeringen 2026-12-03). Tom = av.
GITHUB_OWNER_REPO = os.environ.get("GITHUB_OWNER_REPO", "").strip()
API_BASE = "https://api.github.com"


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def create_pr(branch: str, title: str, body: str, draft: bool = False) -> str | None:
    """Returnerar PR-URL, eller None om token saknas/anropet misslyckas (fallback:
    anroparen visar compare-länken i stället — PR ska ALLTID gå att nå på något sätt).

    Draft-PR:er stöds INTE på privata repon utan betalplan (GitHub svarar 422). Vi
    försöker därför draft först (om begärt) men faller AUTOMATISKT tillbaka till en
    vanlig PR om draft nekas — bättre en riktig PR än ingen alls."""
    if not GITHUB_TOKEN or not GITHUB_OWNER_REPO:
        return None
    url = f"{API_BASE}/repos/{GITHUB_OWNER_REPO}/pulls"
    # Prova begärt draft-läge först; vid 422 (t.ex. draft ej tillåtet) prova utan draft.
    draft_attempts = [True, False] if draft else [False]
    try:
        with httpx.Client(timeout=30.0) as c:
            for use_draft in draft_attempts:
                payload = {"title": title, "body": body, "head": branch, "base": "main", "draft": use_draft}
                r = c.post(url, json=payload, headers=_headers())
                if r.status_code == 201:
                    return r.json().get("html_url")
                if r.status_code == 422:
                    # Kan vara "PR finns redan för branchen" ELLER "draft ej tillåtet".
                    existing = _find_existing_pr(branch)
                    if existing:
                        return existing
                    continue  # prova nästa draft-läge (t.ex. utan draft)
                return None
        return None
    except httpx.HTTPError:
        return None


def merge_pr(pr_url: str, title: str) -> str | None:
    """Merga en PR via GitHub (merge-commit, så att `git pull --ff-only` på servern går).
    Returnerar merge-commitens sha, eller None om GitHub vägrade (konflikt, ej mergebar…)."""
    if not GITHUB_TOKEN or not GITHUB_OWNER_REPO or "/pull/" not in pr_url:
        return None
    nummer = pr_url.rstrip("/").rsplit("/", 1)[-1]
    if not nummer.isdigit():
        return None
    url = f"{API_BASE}/repos/{GITHUB_OWNER_REPO}/pulls/{nummer}/merge"
    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.put(url, json={"merge_method": "merge", "commit_title": title}, headers=_headers())
        if r.status_code == 200 and r.json().get("merged"):
            return r.json().get("sha")
    except httpx.HTTPError:
        pass
    return None


def _find_existing_pr(branch: str) -> str | None:
    owner = GITHUB_OWNER_REPO.split("/")[0]
    url = f"{API_BASE}/repos/{GITHUB_OWNER_REPO}/pulls"
    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.get(url, params={"head": f"{owner}:{branch}", "state": "all"}, headers=_headers())
        if r.status_code == 200 and r.json():
            return r.json()[0].get("html_url")
    except httpx.HTTPError:
        pass
    return None
