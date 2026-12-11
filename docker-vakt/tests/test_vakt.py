"""docker-vakt (F-SAK-12): bara build-runners egna anrop släpps igenom, och create-
konfigurationen kommer alltid från vaktens mall – aldrig från klienten."""
import pytest

import vakt

JOB = "0123456789abcdef0123456789abcdef"
NAMN = f"forma-build-{JOB}"


@pytest.mark.parametrize("metod,path,query,vant", [
    ("GET", "/_ping", {}, "tillat"),
    ("HEAD", "/v1.44/_ping", {}, "tillat"),
    ("GET", "/v1.44/version", {}, "tillat"),
    ("POST", "/v1.44/containers/create", {"name": NAMN}, "skapa"),
    ("POST", f"/v1.44/containers/{NAMN}/start", {}, "kolla"),
    ("POST", f"/v1.44/containers/{NAMN}/wait", {}, "kolla"),
    ("GET", f"/v1.44/containers/{NAMN}/logs", {"stdout": "1"}, "kolla"),
    ("GET", f"/v1.44/containers/{NAMN}/json", {}, "kolla"),
    ("DELETE", f"/v1.44/containers/{NAMN}", {"force": "1"}, "kolla"),
])
def test_build_runners_anrop_tillats(metod, path, query, vant):
    assert vakt.bedom(metod, path, query)[0] == vant


@pytest.mark.parametrize("metod,path,query", [
    ("POST", "/v1.44/containers/create", {}),                         # inget namn
    ("POST", "/v1.44/containers/create", {"name": "root-pwn"}),
    ("POST", "/v1.44/containers/create", {"name": NAMN + "x"}),
    ("POST", f"/v1.44/containers/{NAMN}/exec", {}),
    ("POST", "/v1.44/exec/abc/start", {}),
    ("GET", "/v1.44/containers/json", {}),                            # lista alla
    ("POST", "/v1.44/images/create", {"fromImage": "alpine"}),         # pull
    ("POST", "/v1.44/build", {}),
    ("POST", "/v1.44/volumes/create", {}),
    ("POST", "/v1.44/networks/create", {}),
    ("POST", f"/v1.44/containers/{NAMN}/attach", {}),
    ("POST", f"/v1.44/containers/{NAMN}/update", {}),
    ("PUT", f"/v1.44/containers/{NAMN}/archive", {}),
    ("GET", "/v1.44/info", {}),
    ("POST", "/v1.44/swarm/init", {}),
    ("GET", f"/v1.44/containers/{NAMN}/start", {}),                   # fel metod
])
def test_allt_annat_nekas(metod, path, query):
    assert vakt.bedom(metod, path, query)[0] == "neka"


def test_mallen_ar_hardad():
    m = vakt.mall(JOB)
    hc = m["HostConfig"]
    assert hc["Privileged"] is False
    assert hc["CapDrop"] == ["ALL"] and "CapAdd" not in hc
    assert hc["SecurityOpt"] == ["no-new-privileges"]
    assert hc["ReadonlyRootfs"] is True
    assert hc["NetworkMode"] == vakt.NET
    assert m["User"] == f"{vakt.UID}:{vakt.UID}"
    assert m["Image"] == vakt.IMAGE
    for b in hc["Binds"]:
        # Bara de delade biblioteken, alltid skrivskyddat. Byggvolymen får inte stå här:
        # som bind skulle den monteras HEL (T-4).
        assert b.split(":")[0] == vakt.VENDOR and b.endswith(":ro"), b
    for farlig in ("Devices", "PidMode", "IpcMode", "UsernsMode", "PortBindings", "VolumesFrom"):
        assert farlig not in hc
    # Ingen WorkingDir: med Subpath gör Docker om katalogens ägare till root (T-4, 2026-11-22).
    assert "WorkingDir" not in m
    assert m["Cmd"] == ["/bin/sh", "-c", f"cd /work/{JOB} && exec /usr/local/bin/build.sh"]


def test_bygget_ser_bara_sin_egen_jobbkatalog():
    """T-4: exakt en montering av byggvolymen, och bara jobbets delkatalog – aldrig hela
    volymen och aldrig en värdsökväg."""
    hc = vakt.mall(JOB)["HostConfig"]
    assert hc["Mounts"] == [{"Type": "volume", "Source": vakt.VOL, "Target": f"/work/{JOB}",
                             "ReadOnly": False, "VolumeOptions": {"Subpath": JOB}}]
    assert not any(b.split(":")[0] == vakt.VOL for b in hc["Binds"])
    # Två olika jobb får två olika delkataloger.
    andra = "b" * 32
    assert vakt.mall(andra)["HostConfig"]["Mounts"][0]["VolumeOptions"]["Subpath"] == andra


def test_npm_gar_via_proxyn():
    """T-4, andra delen: build-net saknar internet, och npm når registret bara via npm-proxy.
    Inga andra proxyvariabler: Chromium i rök-testet ska inte nå ut."""
    env = vakt.mall(JOB)["Env"]
    assert "npm_config_registry=https://registry.npmjs.org/" in env
    assert f"npm_config_https_proxy={vakt.NPM_PROXY}" in env
    assert f"npm_config_proxy={vakt.NPM_PROXY}" in env
    assert vakt.NPM_PROXY == "http://npm-proxy:3128"
    assert not any(e.split("=")[0].upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY") for e in env)
    assert not any("KEY" in e.split("=")[0].upper() or "TOKEN" in e.split("=")[0].upper() for e in env)


def test_mallen_vagrar_konstigt_jobbid():
    with pytest.raises(ValueError):
        vakt.mall("../../etc")


def test_minnesgrans():
    assert vakt._bytes("4g") == 4 * 1024**3
    assert vakt._bytes("512m") == 512 * 1024**2


# ---- Serverfunktioner (2026-11-22) ------------------------------------------------------
FN = f"forma-fn-{JOB}"


@pytest.mark.parametrize("metod,path,query,vant", [
    ("POST", "/v1.44/containers/create", {"name": FN}, "skapa_fn"),
    ("POST", f"/v1.44/containers/{FN}/start", {}, "kolla"),
    ("POST", f"/v1.44/containers/{FN}/wait", {}, "kolla"),
    ("GET", f"/v1.44/containers/{FN}/logs", {"stdout": "1"}, "kolla"),
    ("DELETE", f"/v1.44/containers/{FN}", {"force": "1"}, "kolla"),
    ("POST", "/v1.44/containers/create", {"name": FN + "0"}, "neka"),
    ("POST", "/v1.44/containers/create", {"name": "forma-fn-x"}, "neka"),
    ("POST", f"/v1.44/containers/{FN}/exec", {}, "neka"),
])
def test_serverfunktionernas_anrop(metod, path, query, vant):
    assert vakt.bedom(metod, path, query)[0] == vant


def test_funktionsmallen_ar_last_och_snal():
    m = vakt.mall_fn(JOB)
    hc = m["HostConfig"]
    assert m["Image"] == vakt.FN_IMAGE and m["User"] == f"{vakt.UID}:{vakt.UID}"
    assert hc["NetworkMode"] == vakt.FN_NET == "formai_fn-net"
    assert list(m["NetworkingConfig"]["EndpointsConfig"]) == [vakt.FN_NET]
    assert hc["ReadonlyRootfs"] is True and hc["Privileged"] is False
    assert hc["CapDrop"] == ["ALL"] and hc["SecurityOpt"] == ["no-new-privileges"]
    assert hc["Memory"] == hc["MemorySwap"] == 128 * 1024**2
    assert hc["NanoCpus"] == 500_000_000 and hc["PidsLimit"] == 64
    assert hc["Binds"] == []
    assert hc["Mounts"] == [{"Type": "volume", "Source": vakt.VOL, "Target": f"/work/{JOB}",
                             "ReadOnly": True, "VolumeOptions": {"Subpath": JOB}}]
    assert "WorkingDir" not in m          # se T-4: WorkingDir + Subpath byter ägare i volymen
    cmd = m["Cmd"]
    assert m["Entrypoint"] == ["/bin/deno"] and cmd[0] == "run" and cmd[-1] == f"/work/{JOB}/main.js"
    allow = [c for c in cmd if c.startswith("--allow")]
    assert allow == ["--allow-net=fn-gateway:8098"]          # inga andra rättigheter
    for flagga in ("--no-remote", "--no-npm", "--no-prompt", "--cached-only", "--no-config"):
        assert flagga in cmd
    assert not any(e.startswith(("npm_config", "HTTP", "HTTPS")) for e in m["Env"])
    assert hc["LogConfig"]["Config"]["max-size"] == "4m"


def test_funktionsmallen_vagrar_konstigt_jobbid():
    with pytest.raises(ValueError):
        vakt.mall_fn("../../etc")
    with pytest.raises(ValueError):
        vakt.mall_fn(JOB + " --allow-all")


def test_karenstid_satts_per_bygge(monkeypatch):
    """Karenstid (2026-12-11): npm installerar bara versioner som legat minst KARENS_DAGAR i
    registret. Miljövariabeln går före en .npmrc i appen, så appen kan inte stänga av den."""
    from datetime import datetime, timezone
    monkeypatch.setattr(vakt, "KARENS_DAGAR", 7)
    nu = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    assert vakt.karens_env(nu) == ["npm_config_before=2026-12-04T12:00:00Z"]
    assert any(e.startswith("npm_config_before=") for e in vakt.mall(JOB)["Env"])
    assert vakt.KARENS_DAGAR == 7


def test_karenstid_kan_stangas_av(monkeypatch):
    monkeypatch.setattr(vakt, "KARENS_DAGAR", 0)
    assert vakt.karens_env() == []
    assert not any(e.startswith("npm_config_before=") for e in vakt.mall(JOB)["Env"])


def test_funktionsmallen_har_ingen_karenstid():
    assert not any(e.startswith("npm_config_before=") for e in vakt.mall_fn(JOB)["Env"])
