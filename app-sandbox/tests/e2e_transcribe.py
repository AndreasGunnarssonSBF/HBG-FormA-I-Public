"""E2E-test för transkriberingsvägen (./ai/transcribe → lokal KB-Whisper).

Bakgrund (2026-08-17): whisper-tjänsten hade ALDRIG använts. Två fel i kedjan:
  1) imagen lyssnar på 8000 medan policy och mallarna antog 9000 → connection refused,
  2) mötes-mallen bad appen anropa `http://whisper:9000/transcribe` direkt, vilket är
     omöjligt från webbläsaren (CSP `connect-src 'self'`) OCH fel sökväg (API:t är
     OpenAI-kompatibelt: `/v1/audio/transcriptions`).
Detta test vaktar båda: att whisper svarar på rätt port och att app-proxyn fungerar.

Kör INNE i app-sandbox-containern:

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
      python -B tests/e2e_transcribe.py

Ljudet genereras i testet (en ren ton + tystnad) — vi verifierar KEDJAN och svarets
form, inte igenkänningskvaliteten. Sätt AUDIO=/sökväg/till/fil.wav för ett skarpt
prov med riktigt tal (då kontrolleras även att 'text' inte är tom).
"""
from __future__ import annotations

import io
import json
import math
import os
import struct
import sys
import time
import urllib.request as u
import uuid
import wave

SB = "http://localhost:8090"
WHISPER = os.environ.get("WHISPER_URL", "http://whisper:9000")
# Måste matcha WHISPER__MODEL i compose och settings.whisper_model.
MODEL = os.environ.get("WHISPER_MODEL", "PierreMesure/kb-whisper-large-ct2")
AUDIO = os.environ.get("AUDIO")


def _tone_wav(seconds: float = 2.0, hz: int = 220, rate: int = 16000) -> bytes:
    """En kort ton i 16 kHz mono PCM — giltig WAV som whisper accepterar."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * seconds)):
            v = int(12000 * math.sin(2 * math.pi * hz * (i / rate)))
            frames += struct.pack("<h", v)
        w.writeframes(bytes(frames))
    return buf.getvalue()


def _multipart(field: str, filename: str, content: bytes, extra: dict) -> tuple[bytes, str]:
    b = f"----formai{uuid.uuid4().hex}"
    out = bytearray()
    for k, v in extra.items():
        out += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    out += (f"--{b}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: audio/wav\r\n\r\n").encode()
    out += content + f"\r\n--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def _post(url: str, body: bytes, ctype: str, timeout: int = 900) -> tuple[int, object]:
    req = u.Request(url, data=body, headers={"Content-Type": ctype}, method="POST")
    try:
        with u.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError:
                return r.status, raw[:400]
    except Exception as e:  # HTTPError m.fl. — vi vill se koden, inte ett trace
        code = getattr(e, "code", 0)
        detail = getattr(e, "read", lambda: b"")()
        return code, detail.decode("utf-8", "replace")[:400] or repr(e)


def _first_project_id() -> str | None:
    """Tar en befintlig app ur registret — ./ai-proxyn kräver ett giltigt projekt.

    `APP_ID=app-xxxx` kringgår registerlistningen (som kan kräva admin-nyckel).
    """
    if os.environ.get("APP_ID"):
        return os.environ["APP_ID"]
    try:
        with u.urlopen(f"{SB}/apps", timeout=10) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    # Parentesen är poängen: utan den blev ett dict-svar alltid [] (villkorsuttrycket band svagast).
    items = data if isinstance(data, list) else (data.get("appar") or data.get("apps") or [])
    for it in (items if isinstance(items, list) else []):
        pid = it.get("id") if isinstance(it, dict) else None
        if pid:
            return pid
    return None


def main() -> None:
    audio = open(AUDIO, "rb").read() if AUDIO else _tone_wav()
    name = os.path.basename(AUDIO) if AUDIO else "ton.wav"
    fails: list[str] = []

    # 1) whisper direkt: rätt port + rätt (OpenAI-kompatibel) sökväg
    body, ctype = _multipart("file", name, audio,
                            {"model": MODEL, "response_format": "verbose_json"})
    t0 = time.time()
    status, data = _post(f"{WHISPER}/v1/audio/transcriptions", body, ctype)
    print(f"1) whisper {WHISPER}/v1/audio/transcriptions -> {status} ({time.time()-t0:.1f}s)")
    if status != 200:
        fails.append(f"whisper svarade {status}: {str(data)[:200]}")
    else:
        keys = sorted(data.keys()) if isinstance(data, dict) else type(data).__name__
        print(f"   nycklar: {keys}")
        if isinstance(data, dict) and "speaker" in json.dumps(data.get("segments", [])):
            print("   OBS: svaret innehåller 'speaker' — diarization finns alltså numera.")

    # 2) app-proxyn ./ai/transcribe (det mallen använder)
    pid = _first_project_id()
    if not pid:
        print("2) HOPPAS ÖVER: ingen app i registret att testa proxyn mot.")
    else:
        body, ctype = _multipart("file", name, audio, {})
        t0 = time.time()
        status, data = _post(f"{SB}/app/{pid}/ai/transcribe", body, ctype)
        print(f"2) ./ai/transcribe (app {pid}) -> {status} ({time.time()-t0:.1f}s)")
        if status != 200:
            fails.append(f"./ai/transcribe svarade {status}: {str(data)[:200]}")
        elif not isinstance(data, dict) or "text" not in data:
            fails.append(f"./ai/transcribe saknar 'text' i svaret: {str(data)[:200]}")
        else:
            print(f"   text: {str(data.get('text'))[:120]!r}")
            if AUDIO and not str(data.get("text")).strip():
                fails.append("skarpt ljud gav TOM text — modellen transkriberade inget.")

    print("\n==== " + ("ALLT OK" if not fails else f"{len(fails)} FEL") + " ====")
    for f in fails:
        print(" -", f)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
