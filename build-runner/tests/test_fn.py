"""build-runner /fn (serverfunktioner, 2026-11-22): fast kommando, hård sanering av jobb-id:t,
tidsgräns och att containern ALLTID tas bort – även när den inte hann bli klar."""
import subprocess

import pytest
from fastapi.testclient import TestClient

import runner

JOB = "0123456789abcdef0123456789abcdef"
AUTH = {"Authorization": "Bearer test-token"}


class _R:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


@pytest.fixture()
def docker(monkeypatch):
    anrop, beteende = [], {}

    def _run(cmd, capture_output=True, text=True, timeout=None):
        anrop.append(cmd)
        steg = cmd[1]
        b = beteende.get(steg)
        if isinstance(b, Exception):
            raise b
        return b or _R(out="0\n" if steg == "wait" else "")
    monkeypatch.setattr(runner.subprocess, "run", _run)
    return anrop, beteende


def test_kommandot_ar_fast_och_hardat():
    k = runner.fn_kommando(JOB)
    assert k[:5] == ["docker", "run", "-d", "--name", f"forma-fn-{JOB}"]
    for f in ("--read-only", "--cap-drop", "--security-opt", "--pids-limit", "--memory"):
        assert f in k
    assert f"type=volume,src=formai_buildwork,dst=/work/{JOB},volume-subpath={JOB},readonly" in k
    assert [a for a in k if a.startswith("--allow")] == ["--allow-net=fn-gateway:8098"]
    assert k[-1] == f"/work/{JOB}/main.js"


def test_lyckad_korning(docker):
    anrop, beteende = docker
    beteende["logs"] = _R(out="\x1eFORMA_FN_SVAR {}\n", err="")
    r = TestClient(runner.app).post("/fn", json={"job_id": JOB}, headers=AUTH)
    assert r.status_code == 200
    d = r.json()
    assert d["stage"] == "ok" and d["rc"] == 0 and "FORMA_FN_SVAR" in d["stdout"]
    assert [a[1] for a in anrop] == ["run", "wait", "logs", "rm"]
    assert anrop[-1] == ["docker", "rm", "-f", f"forma-fn-{JOB}"]


def test_tidsgransen_tar_bort_containern(docker):
    anrop, beteende = docker
    beteende["wait"] = subprocess.TimeoutExpired("docker wait", 10)
    d = TestClient(runner.app).post("/fn", json={"job_id": JOB}, headers=AUTH).json()
    assert d["stage"] == "timeout" and d["rc"] == 124
    assert anrop[-1] == ["docker", "rm", "-f", f"forma-fn-{JOB}"]


def test_startfel(docker):
    anrop, beteende = docker
    beteende["run"] = _R(rc=125, err="docker-vakt: anropet är inte tillåtet")
    d = TestClient(runner.app).post("/fn", json={"job_id": JOB}, headers=AUTH).json()
    assert d["stage"] == "start-error" and "docker-vakt" in d["stderr"]
    assert anrop[-1][:3] == ["docker", "rm", "-f"]


@pytest.mark.parametrize("jobb", ["../../x", JOB + "0", JOB.upper(), "x; rm -rf /"])
def test_ogiltigt_jobbid(docker, jobb):
    anrop, _ = docker
    r = TestClient(runner.app).post("/fn", json={"job_id": jobb}, headers=AUTH)
    assert r.status_code == 400 and anrop == []


def test_fel_token(docker):
    anrop, _ = docker
    r = TestClient(runner.app).post("/fn", json={"job_id": JOB}, headers={"Authorization": "Bearer fel"})
    assert r.status_code == 401 and anrop == []
