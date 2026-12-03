"""Mät hur stort kontextfönster som får plats i GPU:n för den lokala modellen.

Frågan den svarar på: är det CPU, RAM eller GPU som sätter taket 32k? Svaret är GPU:ns
VRAM — vikterna (~17 GB för Qwen3.8-27B Q4) ligger fast, och KV-cachen växer linjärt med
kontextlängden. Skriptet laddar modellen med olika `num_ctx` och rapporterar VRAM samt om
ollama fortfarande kör 100 % på GPU (annars spills lagren till CPU och farten kollapsar).

Kör på servern (behöver docker + nvidia-smi):

    python3 scripts/vram_ctx_probe.py [32768 65536 131072]

Sätt KV=q8_0 för att samtidigt mäta kvantiserad KV-cache (halverar KV, kräver
OLLAMA_FLASH_ATTENTION=1 och OLLAMA_KV_CACHE_TYPE i ollama-containern).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request as u

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("MODEL", "qwen3.8:27b")
CTXS = [int(x) for x in (sys.argv[1:] or ["32768", "65536", "131072"])]


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True).stdout.strip()


def _in_ollama(code: str) -> str:
    """Kör python-fritt: vi pratar med ollama via curl-lös urllib inne i app-sandbox."""
    return _docker("exec", "formai-app-sandbox-1", "python", "-c", code)


def _vram() -> str:
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"],
        capture_output=True, text=True).stdout.strip()
    return out


def _ps() -> str:
    return _docker("exec", "formai-ollama-1", "ollama", "ps")


def main() -> None:
    print(f"modell={MODEL}  GPU={_vram()}")
    for ctx in CTXS:
        code = (
            "import json,urllib.request as u;"
            f"req=u.Request('http://ollama:11434/api/generate',"
            f"data=json.dumps({{'model':'{MODEL}','prompt':'hej','stream':False,"
            f"'keep_alive':'120s','options':{{'num_ctx':{ctx}}}}}).encode(),"
            "headers={'Content-Type':'application/json'},method='POST');"
            "r=u.urlopen(req,timeout=1200);d=json.loads(r.read());"
            "print(round(d.get('eval_count',0)/max(d.get('eval_duration',1)/1e9,1e-9),1))"
        )
        rate = _in_ollama(code)
        print(f"\n--- num_ctx={ctx} ---")
        print(f"takt: {rate or '?'} tok/s")
        print(f"VRAM (used,total): {_vram()}")
        print(_ps())


if __name__ == "__main__":
    main()
