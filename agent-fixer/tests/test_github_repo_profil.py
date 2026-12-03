"""Felfixarens repo kommer bara från .env (paketeringen fas 1b, 2026-12-03).

Förr stod vårt privata repo som standard. Utan GITHUB_OWNER_REPO ska felfixaren varken
hämta, pusha eller öppna PR:er – och aldrig gissa ett repo.
"""
import pytest

from app import git_ops, github_pr


@pytest.fixture()
def utan_repo(monkeypatch):
    monkeypatch.setattr(git_ops, "GITHUB_TOKEN", "t")
    monkeypatch.setattr(git_ops, "GITHUB_OWNER_REPO", "")
    monkeypatch.setattr(github_pr, "GITHUB_TOKEN", "t")
    monkeypatch.setattr(github_pr, "GITHUB_OWNER_REPO", "")


def test_inget_repo_som_standard(monkeypatch):
    monkeypatch.delenv("GITHUB_OWNER_REPO", raising=False)
    import importlib
    try:
        assert importlib.reload(github_pr).GITHUB_OWNER_REPO == ""
        assert importlib.reload(git_ops).GITHUB_OWNER_REPO == ""
    finally:
        monkeypatch.undo()
        importlib.reload(github_pr)
        importlib.reload(git_ops)


def test_utan_repo_ingen_push_och_ingen_pr(utan_repo):
    with pytest.raises(git_ops.GitError, match="GITHUB_OWNER_REPO"):
        git_ops._https_url()
    assert github_pr.merge_pr("https://github.com/x/y/pull/1", "t") is None
