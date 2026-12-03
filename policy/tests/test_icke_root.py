"""Policy utan root (F-SAK-12, 2026-11-21).

Policy kör som uid 10003 med app-sandboxens grupp (1000) som tilläggsgrupp. Då går
chown till 1000 inte, men en katalog som policy skapar åt en app måste ändå gå att
skriva för app-sandbox (bygget lägger <id>/_build där). Reservvägen: chgrp till 1000,
gruppskriv och setgid."""
import os

from app import project_md


def test_som_root_chownas_till_appsandbox(monkeypatch, tmp_path):
    anrop = []
    monkeypatch.setattr(os, "chown", lambda p, u, g: anrop.append((u, g)))
    project_md._chown_appuser(str(tmp_path))
    assert anrop == [(1000, 1000)]


def test_utan_root_far_katalogen_gruppen_och_gruppskriv(monkeypatch, tmp_path):
    anrop, lagen = [], []

    def _chown(p, u, g):
        anrop.append((u, g))
        if u != -1:
            raise PermissionError("inte root")
    monkeypatch.setattr(os, "chown", _chown)
    monkeypatch.setattr(os, "chmod", lambda p, m: lagen.append(m))
    project_md._chown_appuser(str(tmp_path))
    assert anrop == [(1000, 1000), (-1, 1000)]
    assert lagen == [0o2775]


def test_ny_project_md_blir_gruppskrivbar(monkeypatch, tmp_path):
    monkeypatch.setattr(project_md.settings, "projects_dir", str(tmp_path))
    p = project_md.write_project_md("ny-app", "# Ny\n")
    assert os.stat(p).st_mode & 0o777 == 0o664
