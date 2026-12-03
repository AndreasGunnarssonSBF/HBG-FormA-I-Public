"""Git-operationer: isolerad worktree per jobb, commit, push (HTTPS+token),
och (för gated deploy) ff-only-merge till main + rollback.

Agenten rör ALDRIG huvudkopian direkt — allt arbete sker i en `git worktree`
skapad från senaste `origin/main`. Push sker över HTTPS med GITHUB_TOKEN
(oberoende av vilken remote-URL huvudrepot råkar ha, t.ex. en SSH-alias).
"""
from __future__ import annotations

import os
import subprocess

REPO_DIR = os.environ.get("FIXER_REPO_DIR", "/repo")
WORKTREES_DIR = os.environ.get("FIXER_WORKTREES_DIR", "/data/worktrees")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
# "ägare/repo" för felfixarens PR:er, bara från .env (paketeringen 2026-12-03). Tom = av.
GITHUB_OWNER_REPO = os.environ.get("GITHUB_OWNER_REPO", "").strip()

os.makedirs(WORKTREES_DIR, exist_ok=True)


class GitError(RuntimeError):
    pass


def _dolj(text: str) -> str:
    """Ta bort token ur allt som kan hamna i en logg. URL:en med token står i argv, och
    git upprepar den i stderr — utan detta hamnade den i ärendeloggen på sidan (2026-11-09)."""
    if GITHUB_TOKEN:
        text = text.replace(GITHUB_TOKEN, "«token»")
    return text


def _run(args: list[str], cwd: str, timeout: int = 120) -> str:
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise GitError(_dolj(f"{' '.join(args)} -> exit {proc.returncode}\n{proc.stderr}"))
    return proc.stdout.strip()


def branch_name(rid: str) -> str:
    return f"fix/{rid}"


def worktree_path(rid: str) -> str:
    return os.path.join(WORKTREES_DIR, rid)


def _https_url() -> str:
    if not GITHUB_TOKEN:
        raise GitError("GITHUB_TOKEN saknas — kan inte hämta/pusha")
    if not GITHUB_OWNER_REPO:
        raise GitError("GITHUB_OWNER_REPO saknas — kan inte hämta/pusha")
    return f"https://x-access-token:{GITHUB_TOKEN}@github.com/{GITHUB_OWNER_REPO}.git"


def fetch_main() -> None:
    """Hämtar main via en explicit HTTPS+token-URL — INTE via remote-namnet
    `origin`, vars konfigurerade URL på servern kan vara en SSH-alias
    (t.ex. `git@github-formai:...`) som bara finns i host-användarens
    `~/.ssh/config`. Containern har den aliasen, så `git fetch origin` ger
    "Could not resolve hostname". Skriver explicit till `refs/remotes/origin/main`
    så all annan kod som refererar `origin/main` fungerar oförändrat."""
    _run(["git", "fetch", _https_url(), "main:refs/remotes/origin/main"], cwd=REPO_DIR)


def create_worktree(rid: str) -> str:
    """git fetch origin main + git worktree add -B fix/<rid> <path> origin/main.

    Robusthet: om en tidigare körning kraschade och worktree-katalogen städades
    bort UTAN `git worktree remove` (t.ex. extern rensning), blir branchen kvar
    "låst" i gitets admin-data (`.git/worktrees/<id>`) även om katalogen är
    borta — `worktree add -B` på samma id ger då "already used by worktree"
    trots att inget syns på disk. Rensa alltid admin-data (prune + explicit
    remove) INNAN add, och försök en gång till om det ändå strular.
    """
    fetch_main()
    wt = worktree_path(rid)
    remove_worktree(rid)
    try:
        _run(["git", "worktree", "add", "-B", branch_name(rid), wt, "origin/main"], cwd=REPO_DIR)
    except GitError:
        remove_worktree(rid)
        _run(["git", "worktree", "add", "-B", branch_name(rid), wt, "origin/main"], cwd=REPO_DIR)
    return wt


def remove_worktree(rid: str) -> None:
    wt = worktree_path(rid)
    try:
        _run(["git", "worktree", "remove", "--force", wt], cwd=REPO_DIR)
    except GitError:
        pass  # redan borta / aldrig skapad
    try:
        _run(["git", "worktree", "prune", "--expire=now"], cwd=REPO_DIR)
    except GitError:
        pass
    # Sista utväg: worktree-katalogen borta men grenen fortfarande "in use"
    # (staliga admin-filer prune inte städade). Radera branchen om den inte
    # längre är kopplad till en levande worktree, så nästa create_worktree
    # kan återanvända samma id utan att krascha.
    try:
        _run(["git", "branch", "-D", branch_name(rid)], cwd=REPO_DIR)
    except GitError:
        pass


def changed_files(wt: str) -> list[str]:
    out = _run(["git", "status", "--porcelain"], cwd=wt)
    files = []
    for line in out.splitlines():
        if not line.strip():
            continue
        files.append(line[3:].strip())
    return files


def has_changes(wt: str) -> bool:
    return bool(changed_files(wt))


def commit_all(wt: str, message: str) -> str:
    _run(["git", "add", "-A"], cwd=wt)
    _run(["git", "-c", "user.email=agent-fixer@formai.example", "-c", "user.name=AI-felfixare",
          "commit", "-m", message], cwd=wt)
    return _run(["git", "rev-parse", "HEAD"], cwd=wt)


def push_branch(rid: str, wt: str) -> None:
    _run(["git", "push", "--force", _https_url(), f"{branch_name(rid)}:{branch_name(rid)}"], cwd=wt, timeout=120)


def compare_url(rid: str) -> str:
    return f"https://github.com/{GITHUB_OWNER_REPO}/compare/main...{branch_name(rid)}?expand=1"


def main_head() -> str:
    return _run(["git", "rev-parse", "origin/main"], cwd=REPO_DIR)


def revert_on_main(rid: str, merge_sha: str) -> str:
    """Återställ en mergad fix: `git revert -m 1 <merge>` i en EGEN worktree från
    origin/main, pushad till main över HTTPS. Rör aldrig huvudkopian i /repo direkt
    (den delas med människor och andra sessioner — `reset --hard` där vore farligt).
    Driftsättningen efteråt gör `git pull --ff-only`, och reverten är rakt framför."""
    fetch_main()
    wt = os.path.join(WORKTREES_DIR, f"revert-{rid}")
    try:
        _run(["git", "worktree", "remove", "--force", wt], cwd=REPO_DIR)
    except GitError:
        pass
    _run(["git", "worktree", "add", "--detach", wt, "origin/main"], cwd=REPO_DIR)
    try:
        _run(["git", "-c", "user.email=agent-fixer@formai.example", "-c", "user.name=AI-felfixare",
              "revert", "--no-edit", "-m", "1", merge_sha], cwd=wt)
        sha = _run(["git", "rev-parse", "HEAD"], cwd=wt)
        _run(["git", "push", _https_url(), "HEAD:main"], cwd=wt, timeout=120)
        return sha
    finally:
        try:
            _run(["git", "worktree", "remove", "--force", wt], cwd=REPO_DIR)
        except GitError:
            pass
