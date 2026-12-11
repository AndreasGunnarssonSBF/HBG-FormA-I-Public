"""build-runner — startar slängbara, hårdade byggcontainrar (F-40).

Enda tjänsten med docker-socket. app-sandbox POST:ar ett job_id; vi kör en FAST
`docker run`-mall mot host-daemonen (DooD). Inget appinnehåll når någonsin docker-
flaggorna: job_id saneras hårt till hex FÖRE interpolering i argv.

INGA plattformshemligheter finns i denna container — det ÄR "tom env" för bygget.
Byggcontainern körs på `build-net` (internal: ingen route till litellm/postgres/formai-data
och inget internet; npm når registret bara via npm-proxy), non-root, read-only rootfs,
cap-drop ALL, mem/cpu/pids-tak, --rm.
"""
import os
import re
import subprocess
import time

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
TOKEN = os.environ["BUILD_RUNNER_TOKEN"]
VOL = os.environ["BUILDWORK_VOLUME"]
IMAGE = os.environ["BUILDBOX_IMAGE"]
NET = os.environ["BUILD_NET"]
MEM = os.environ.get("BUILD_MEM", "4g")
CPUS = os.environ.get("BUILD_CPUS", "2")
TMO = int(os.environ.get("BUILD_TIMEOUT_SEC", "600"))
# Kör buildbox som SAMMA uid som app-sandbox (1000). Annars kan buildbox varken skriva
# i den jobbkatalog app-sandbox skapade ELLER städas bort av app-sandbox (uid-krock).
# Fortfarande non-root → samma härdning. Se Plan_F40 Fynd #2.
BUILD_UID = os.environ.get("BUILD_UID", "1000")
# HOST-sökväg till de delade biblioteken (app/vendor.py). Måste vara hostens sökväg —
# byggcontainern skapas via host-daemonen, inte inifrån den här containern. Tom = ingen
# mount, och då beter sig bygget precis som före funktionen fanns.
VENDOR_HOST_DIR = os.environ.get("VENDOR_HOST_DIR", "").strip()
NPM_PROXY = os.environ.get("NPM_PROXY", "http://npm-proxy:3128")

# Serverfunktioner per app (2026-11-22, app-sandbox/app/serverfn.py). Varje anrop är en egen
# container: Deno på fn-net (internal, värden spärrad), read-only, inga capabilities, små tak.
# Vakten (docker-vakt/vakt.py) bygger den riktiga konfigurationen ur sin mall; flaggorna här
# speglar den. Jobbkatalogen monteras READ-ONLY: en funktion sparar inget mellan anropen.
FN_IMAGE = os.environ.get("FN_IMAGE", "forma-fnbox:local")
FN_NET = os.environ.get("FN_NET", "formai_fn-net")
FN_MEM = os.environ.get("FN_MEM", "128m")
FN_CPUS = os.environ.get("FN_CPUS", "0.5")
FN_TMO = float(os.environ.get("FN_TIMEOUT_SEC", "10"))
FN_GATEWAY = os.environ.get("FN_GATEWAY", "fn-gateway:8098")
MAX_STDOUT = 1_200_000


class Req(BaseModel):
    job_id: str          # app-sandbox genererar uuid4().hex


@app.post("/build")
def build(req: Req, authorization: str = Header("")):
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401)
    job = req.job_id
    if not re.fullmatch(r"[0-9a-f]{32}", job):     # HÅRD sanering — annars argv-injektion
        raise HTTPException(400, "ogiltigt job_id")
    name = f"forma-build-{job}"
    run_cmd = [
        "docker", "run", "-d", "--name", name,      # -d (detached): läs utfall via wait+logs
        "--network", NET,
        "--user", f"{BUILD_UID}:{BUILD_UID}",
        "--read-only",
        "--tmpfs", "/tmp:rw,size=256m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "512",
        "--memory", MEM, "--memory-swap", MEM,     # =mem → ingen swap
        "--cpus", CPUS,
        # T-4 (2026-11-22): bara jobbets egen delkatalog, inte hela volymen. Speglar vaktens
        # mall (docker-vakt/vakt.py), som är den som faktiskt gäller. Kräver docker-cli 26+.
        # INGET -w: med volume-subpath gör Docker om katalogens ägare till root (se vakten);
        # kommandot nedan byter katalog själv.
        "--mount", f"type=volume,src={VOL},dst=/work/{job},volume-subpath={job}",
        # Delade bibliotek (GeoGebra) READ-ONLY. Utan dem faller varje app som laddar
        # /app/_vendor/... i rök-testet: skriptet 404:ar, globalen blir undefined och
        # sidan kastar — ett fel som bara finns i byggmiljön, inte i drift. Sökvägen är
        # HOSTens (containern spawnas via host-daemonen). Tom variabel = ingen mount.
        *(["-v", f"{VENDOR_HOST_DIR}:/vendor:ro"] if VENDOR_HOST_DIR else []),
        "-e", "CI=1", "-e", "npm_config_fund=false",
        "-e", "npm_config_audit=false", "-e", "npm_config_progress=false",
        "-e", f"npm_config_cache=/work/{job}/.npm-cache",
        # T-4, andra delen (2026-11-22): build-net är internal; npm når registret bara via
        # npm-proxy. Speglar vaktens mall, som är den som gäller.
        "-e", "npm_config_registry=https://registry.npmjs.org/",
        "-e", f"npm_config_https_proxy={NPM_PROXY}", "-e", f"npm_config_proxy={NPM_PROXY}",
        # Karenstiden (npm_config_before, BUILD_NPM_KARENS_DAGAR) sätts av vaktens mall, som
        # bygger hela konfigurationen själv; den räknas per bygge och speglas inte här.
        # Non-root + read-only rootfs: Chromium/Playwright behöver skrivbar HOME (tmpfs)
        # och en världsläsbar browser-sökväg (bakad i imagen). Se Plan_F40 Fynd #3.
        "-e", "HOME=/tmp",
        "-e", "PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers",
        # OBS: medvetet INGA plattformshemligheter — detta ÄR "tom env".
        IMAGE, "/bin/sh", "-c", f"cd /work/{job} && exec /usr/local/bin/build.sh",
    ]
    # Detached run + wait + logs i stället för attached run: hijackad attach-ström går
    # ofta sönder genom en HAProxy-baserad docker-socket-proxy. Inget --rm (vi behöver
    # logs efter exit) → städa explicit i finally.
    created = subprocess.run(run_cmd, capture_output=True, text=True, timeout=120)
    if created.returncode != 0:
        return {"rc": created.returncode, "stage": "start-error",
                "log": (created.stdout or "") + (created.stderr or "")}
    try:
        w = subprocess.run(["docker", "wait", name], capture_output=True, text=True, timeout=TMO + 60)
        out = (w.stdout or "").strip()
        rc = int(out) if (w.returncode == 0 and out.lstrip("-").isdigit()) else 1
        lg = subprocess.run(["docker", "logs", name], capture_output=True, text=True, timeout=60)
        log = (lg.stdout or "") + (lg.stderr or "")
        m = re.findall(r"STAGE=(\S+)", log)         # build.sh skriver "STAGE=<x>" per fas
        return {"rc": rc, "stage": (m[-1] if m else "unknown"), "log": log}
    except subprocess.TimeoutExpired:
        return {"rc": 124, "stage": "timeout", "log": f"(timeout efter {TMO}s)"}
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


def fn_kommando(job: str) -> list[str]:
    """`docker run` för en serverfunktion. Vakten ersätter konfigurationen med sin mall."""
    return [
        "docker", "run", "-d", "--name", f"forma-fn-{job}",
        "--network", FN_NET,
        "--user", f"{BUILD_UID}:{BUILD_UID}",
        "--read-only",
        "--tmpfs", "/tmp:rw,size=16m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "64",
        "--memory", FN_MEM, "--memory-swap", FN_MEM,
        "--cpus", FN_CPUS,
        "--mount", f"type=volume,src={VOL},dst=/work/{job},volume-subpath={job},readonly",
        "-e", "DENO_DIR=/tmp/deno", "-e", "DENO_NO_UPDATE_CHECK=1", "-e", "NO_COLOR=1", "-e", "HOME=/tmp",
        FN_IMAGE,
        "run", "--quiet", "--no-prompt", "--no-config", "--no-lock", "--no-remote", "--no-npm",
        "--cached-only", f"--allow-net={FN_GATEWAY}", "--v8-flags=--max-old-space-size=96",
        f"/work/{job}/main.js",
    ]


@app.post("/fn")
def fn(req: Req, authorization: str = Header("")):
    """Kör en serverfunktion. Svar: {rc, stage, stdout, stderr, ms}. stage = ok | timeout |
    start-error. Bara stdout efter svarsmärket används av app-sandbox; stderr är Denos egna
    meddelanden (t.ex. SyntaxError) och kortas."""
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401)
    job = req.job_id
    if not re.fullmatch(r"[0-9a-f]{32}", job):     # HÅRD sanering — annars argv-injektion
        raise HTTPException(400, "ogiltigt job_id")
    name = f"forma-fn-{job}"
    start = time.monotonic()
    try:
        created = subprocess.run(fn_kommando(job), capture_output=True, text=True, timeout=30)
        if created.returncode != 0:
            return {"rc": created.returncode, "stage": "start-error", "stdout": "",
                    "stderr": ((created.stdout or "") + (created.stderr or ""))[-2000:],
                    "ms": int((time.monotonic() - start) * 1000)}
        w = subprocess.run(["docker", "wait", name], capture_output=True, text=True, timeout=FN_TMO)
        out = (w.stdout or "").strip()
        rc = int(out) if (w.returncode == 0 and out.lstrip("-").isdigit()) else 1
        lg = subprocess.run(["docker", "logs", name], capture_output=True, text=True, timeout=30)
        return {"rc": rc, "stage": "ok", "stdout": (lg.stdout or "")[-MAX_STDOUT:],
                "stderr": (lg.stderr or "")[-2000:], "ms": int((time.monotonic() - start) * 1000)}
    except subprocess.TimeoutExpired:
        return {"rc": 124, "stage": "timeout", "stdout": "", "stderr": "",
                "ms": int((time.monotonic() - start) * 1000)}
    finally:
        # Alltid bort, även efter tidsgränsen (rm -f dödar en container som fortfarande kör).
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
