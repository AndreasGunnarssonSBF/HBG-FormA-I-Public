"""docker-vakt — allowlist-proxy mellan build-runner och Docker-daemonen (F-SAK-12).

Förut: tecnativa/docker-socket-proxy med CONTAINERS+IMAGES+NETWORKS+POST. Den släppte
igenom varje container-create, oavsett innehåll. Den som tog över build-runner kunde
skapa en privilegierad container med värdens / monterad och bli root på servern.

Nu släpps bara det build-runner faktiskt gör (`docker run -d`, `wait`, `logs`, `rm -f`)
igenom, och bara för containrar som heter forma-build-<32 hex>:

  • POST /containers/create?name=forma-build-<hex>
      Klientens innehåll LÄSES INTE. Vakten bygger hela konfigurationen själv ur en fast
      mall (image, uid, read-only, cap-drop ALL, no-new-privileges, build-net, tak, de två
      tillåtna monteringarna). Det enda som varierar är jobb-id:t ur namnet. Privileged,
      värdmonteringar, CapAdd, devices, host-nät m.m. går därför inte att begära alls.
  • POST …/start, POST …/wait, GET …/json, GET …/logs, DELETE …  – bara för
    forma-build-containrar (namn, eller id som vakten slår upp hos daemonen).
  • GET /_ping, HEAD /_ping, GET /version – docker-klientens versionsförhandling.
Allt annat: 403.

Serverfunktioner (2026-11-22): containrar som heter forma-fn-<32 hex> skapas ur en EGEN mall
(`mall_fn`): Deno-imagen, nätet fn-net (internal, där bara fn-gateway finns), jobbkatalogen
READ-ONLY, 128 MB, en halv kärna, 64 processer och en liten logg. Kommandot är fast; det enda
som varierar är jobb-id:t. Samma operationer (start, wait, logs, rm) som för byggen.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

from aiohttp import ClientSession, ClientTimeout, UnixConnector, web
from aiohttp.client_exceptions import ClientConnectionResetError

SOCKET = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
IMAGE = os.environ.get("BUILDBOX_IMAGE", "forma-buildbox:local")
VOL = os.environ.get("BUILDWORK_VOLUME", "formai_buildwork")
NET = os.environ.get("BUILD_NET", "formai_build-net")
UID = os.environ.get("BUILD_UID", "1000")
MEM = os.environ.get("BUILD_MEM", "4g")
CPUS = os.environ.get("BUILD_CPUS", "2")
VENDOR = os.environ.get("VENDOR_HOST_DIR", "").strip()
# T-4, andra delen (2026-11-22): build-net är internal och npm-proxy är enda vägen ut. npm
# får proxyn och registret via miljön, som går före en .npmrc i appen. Pekar en app ändå
# någon annanstans nekar proxyn, och direktvägen finns inte, så bygget faller i stället
# för att läcka. Bara npm får proxyn: Chromium i rök-testet ska inte nå ut alls.
NPM_PROXY = os.environ.get("NPM_PROXY", "http://npm-proxy:3128")
# Karenstid (beslut 2026-12-11): npm installerar bara versioner som legat i registret minst
# så här många dagar (npm_config_before). Skyddar mot kapade versioner av riktiga paket – också
# indirekta beroenden, som förkontrollen inte ser. Sådana versioner (chalk/debug i september 2025,
# maskarna "Shai-Hulud") brukar tas bort inom timmar till dagar. Vanliga versionsspann (^18.3.1)
# löses till den nyaste version som är tillräckligt gammal. 0 = av.
KARENS_DAGAR = int(os.environ.get("BUILD_NPM_KARENS_DAGAR", "7") or 0)

FN_IMAGE = os.environ.get("FN_IMAGE", "forma-fnbox:local")
FN_NET = os.environ.get("FN_NET", "formai_fn-net")
FN_MEM = os.environ.get("FN_MEM", "128m")
FN_CPUS = os.environ.get("FN_CPUS", "0.5")
FN_GATEWAY = os.environ.get("FN_GATEWAY", "fn-gateway:8098")
FN_DENO = os.environ.get("FN_DENO", "/bin/deno")

NAMN = re.compile(r"forma-build-[0-9a-f]{32}")
FN_NAMN = re.compile(r"forma-fn-[0-9a-f]{32}")
ID = re.compile(r"[0-9a-f]{12,64}")
VERSION = re.compile(r"^/v\d+(?:\.\d+)?(/.*)$")
OP = re.compile(r"^/containers/([^/]+)/(start|wait|json|logs)$")
RADERA = re.compile(r"^/containers/([^/]+)$")


def _bytes(s: str) -> int:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kmg]?)b?", s.strip().lower())
    if not m:
        raise ValueError(f"ogiltig minnesgräns: {s}")
    return int(float(m.group(1)) * {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[m.group(2)])


def sokvag(path: str) -> str:
    """/v1.44/containers/create → /containers/create"""
    m = VERSION.match(path)
    return m.group(1) if m else path


def karens_env(nu: datetime | None = None) -> list[str]:
    """npm_config_before för karenstiden; tom lista när den är av. Räknas per bygge."""
    if KARENS_DAGAR <= 0:
        return []
    grans = (nu or datetime.now(timezone.utc)) - timedelta(days=KARENS_DAGAR)
    return [f"npm_config_before={grans.strftime('%Y-%m-%dT%H:%M:%SZ')}"]


def mall(job: str) -> dict:
    """Hela create-konfigurationen. Speglar build-runner/runner.py:s `docker run`-mall –
    men här är den LAG: klienten kan inte lägga till något."""
    if not re.fullmatch(r"[0-9a-f]{32}", job):
        raise ValueError("ogiltigt jobb-id")
    mem = _bytes(MEM)
    # T-4 (kodgenomgången 2026-11-22): bygget ser BARA sin egen jobbkatalog. Förut monterades
    # hela buildwork-volymen på /work, och alla byggen kör som samma uid – ett bygge kunde då
    # läsa och ändra ett samtidigt byggs källkod eller dist. Nu monteras delkatalogen <jobb>
    # (VolumeOptions.Subpath, Docker API 1.45+) på samma sökväg som förut, /work/<jobb>, så
    # build.sh och npm-cachen märker ingen skillnad. Katalogen skapas av app-sandbox före bygget.
    #
    # ⚠️ INGEN WorkingDir. Med WorkingDir + Subpath gör Docker (28.5) om delkatalogens ägare
    # till root i SJÄLVA volymen, och bygget (uid 1000) kan då inte skriva: varje bygge hade
    # fallit. Uppmätt 2026-11-22 på servern. Kommandot byter katalog själv i stället; jobb-id:t
    # är redan kontrollerat till 32 hextecken, så inget annat kan hamna i kommandoraden.
    monteringar = [{"Type": "volume", "Source": VOL, "Target": f"/work/{job}",
                    "ReadOnly": False, "VolumeOptions": {"Subpath": job}}]
    binds = [f"{VENDOR}:/vendor:ro"] if VENDOR else []
    return {
        "Image": IMAGE,
        "User": f"{UID}:{UID}",
        "Cmd": ["/bin/sh", "-c", f"cd /work/{job} && exec /usr/local/bin/build.sh"],
        "Env": [
            "CI=1", "npm_config_fund=false", "npm_config_audit=false",
            "npm_config_progress=false", f"npm_config_cache=/work/{job}/.npm-cache",
            "HOME=/tmp", "PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers",
            "npm_config_registry=https://registry.npmjs.org/",
            f"npm_config_https_proxy={NPM_PROXY}", f"npm_config_proxy={NPM_PROXY}",
            *karens_env(),
        ],
        "AttachStdin": False, "AttachStdout": False, "AttachStderr": False,
        "Tty": False, "OpenStdin": False,
        "HostConfig": {
            "NetworkMode": NET,
            "ReadonlyRootfs": True,
            "Tmpfs": {"/tmp": "rw,size=256m"},
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "PidsLimit": 512,
            "Memory": mem,
            "MemorySwap": mem,
            "NanoCpus": int(float(CPUS) * 1e9),
            "Mounts": monteringar,
            "Binds": binds,
            "Privileged": False,
        },
        "NetworkingConfig": {"EndpointsConfig": {NET: {}}},
    }


def mall_fn(job: str) -> dict:
    """Serverfunktion (2026-11-22). Lika LÅST som byggmallen: klienten bestämmer ingenting.

    Deno får bara nätverk till fn-gateway (--allow-net), inga andra rättigheter (ingen läsning,
    skrivning, miljö, processer eller FFI), ingen fjärrkod och inga npm-paket. Containern ligger
    på fn-net (internal: inget internet; värden spärras av scripts/byggnat_brandvagg.sh).
    Jobbkatalogen är read-only och Denos cache ligger i /tmp (tmpfs). Loggen hålls liten:
    app-sandbox läser bara svarsraden."""
    if not re.fullmatch(r"[0-9a-f]{32}", job):
        raise ValueError("ogiltigt jobb-id")
    mem = _bytes(FN_MEM)
    return {
        "Image": FN_IMAGE,
        "User": f"{UID}:{UID}",
        "Entrypoint": [FN_DENO],
        "Cmd": ["run", "--quiet", "--no-prompt", "--no-config", "--no-lock", "--no-remote", "--no-npm",
                "--cached-only", f"--allow-net={FN_GATEWAY}", "--v8-flags=--max-old-space-size=96",
                f"/work/{job}/main.js"],
        "Env": ["DENO_DIR=/tmp/deno", "DENO_NO_UPDATE_CHECK=1", "NO_COLOR=1", "HOME=/tmp"],
        "AttachStdin": False, "AttachStdout": False, "AttachStderr": False,
        "Tty": False, "OpenStdin": False,
        "NetworkDisabled": False,
        "HostConfig": {
            "NetworkMode": FN_NET,
            "ReadonlyRootfs": True,
            "Tmpfs": {"/tmp": "rw,size=16m"},
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "PidsLimit": 64,
            "Memory": mem,
            "MemorySwap": mem,
            "NanoCpus": int(float(FN_CPUS) * 1e9),
            "Mounts": [{"Type": "volume", "Source": VOL, "Target": f"/work/{job}",
                        "ReadOnly": True, "VolumeOptions": {"Subpath": job}}],
            "Binds": [],
            "Privileged": False,
            "LogConfig": {"Type": "json-file", "Config": {"max-size": "4m", "max-file": "1"}},
        },
        "NetworkingConfig": {"EndpointsConfig": {FN_NET: {}}},
    }


def bedom(metod: str, path: str, query: dict) -> tuple[str, str | None]:
    """Avgör ett anrop utan att röra daemonen. Svar:
       ('tillat', None) · ('skapa', jobb) · ('skapa_fn', jobb) · ('kolla', ref) · ('neka', None)"""
    p = sokvag(path)
    if p == "/_ping" and metod in ("GET", "HEAD"):
        return "tillat", None
    if p == "/version" and metod == "GET":
        return "tillat", None
    if p == "/containers/create" and metod == "POST":
        namn = query.get("name", "")
        if NAMN.fullmatch(namn):
            return "skapa", namn[len("forma-build-"):]
        if FN_NAMN.fullmatch(namn):
            return "skapa_fn", namn[len("forma-fn-"):]
        return "neka", None
    m = OP.match(p)
    if m:
        ref, op = m.groups()
        if (op in ("start", "wait") and metod == "POST") or (op in ("json", "logs") and metod == "GET"):
            return "kolla", ref
        return "neka", None
    m = RADERA.match(p)
    if m and metod == "DELETE":
        return "kolla", m.group(1)
    return "neka", None


async def _ar_bygge(sess: ClientSession, ref: str) -> bool:
    """Är ref (namn eller id) en forma-build- eller forma-fn-container? Namn kollas direkt;
    id slås upp."""
    if NAMN.fullmatch(ref) or FN_NAMN.fullmatch(ref):
        return True
    if not ID.fullmatch(ref):
        return False
    async with sess.get(f"http://docker/containers/{ref}/json") as r:
        if r.status != 200:
            return False
        namn = (await r.json()).get("Name", "").lstrip("/")
    return bool(NAMN.fullmatch(namn) or FN_NAMN.fullmatch(namn))


def _neka(skal: str) -> web.Response:
    return web.json_response({"message": f"docker-vakt: {skal}"}, status=403)


async def hantera(req: web.Request) -> web.StreamResponse:
    sess: ClientSession = req.app["sess"]
    beslut, arg = bedom(req.method, req.path, dict(req.query))
    if beslut == "neka":
        print(f"NEKAT {req.method} {req.path}", flush=True)
        return _neka("anropet är inte tillåtet")
    body = None
    headers = {}
    if beslut in ("skapa", "skapa_fn"):
        try:
            body = json.dumps(mall(arg) if beslut == "skapa" else mall_fn(arg)).encode()
        except ValueError as e:
            return _neka(str(e))
        headers["Content-Type"] = "application/json"
        print(f"SKAPA forma-{'build' if beslut == 'skapa' else 'fn'}-{arg}", flush=True)
    elif beslut == "kolla":
        if not await _ar_bygge(sess, arg):
            print(f"NEKAT {req.method} {req.path} (inte en byggcontainer)", flush=True)
            return _neka("bara forma-build-containrar")
        body = await req.read() or None
        if body:
            headers["Content-Type"] = req.headers.get("Content-Type", "application/json")
    url = f"http://docker{req.path_qs}"
    async with sess.request(req.method, url, data=body, headers=headers) as up:
        ut = web.StreamResponse(status=up.status, headers={
            k: v for k, v in up.headers.items()
            if k.lower() in ("content-type", "api-version", "docker-experimental", "ostype", "server")})
        await ut.prepare(req)
        try:
            async for bit in up.content.iter_any():
                await ut.write(bit)
            await ut.write_eof()
        except (ConnectionResetError, ClientConnectionResetError):
            pass    # klienten kopplade ned (t.ex. avbruten docker wait) – inget att svara
        return ut


async def _start(app: web.Application):
    app["sess"] = ClientSession(connector=UnixConnector(path=SOCKET), timeout=ClientTimeout(total=None))


async def _stopp(app: web.Application):
    await app["sess"].close()


def skapa_app() -> web.Application:
    app = web.Application(client_max_size=1024**2)
    app.router.add_route("*", "/{tail:.*}", hantera)
    app.on_startup.append(_start)
    app.on_cleanup.append(_stopp)
    return app


if __name__ == "__main__":
    web.run_app(skapa_app(), host="0.0.0.0", port=2375, access_log=None)
