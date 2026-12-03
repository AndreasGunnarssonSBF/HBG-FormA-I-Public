"""Skriver en ögonblicksbild av TOTAL LLM-kostnad till felfixarens data-volym.

Körs på servern INUTI agent-fixer-containern via `docker compose exec -e MK=...`
(se felfixare_spend_snapshot.sh + cron). Master-nyckeln finns då bara i DENNA
kortlivade process env — aldrig i den körande webb-app-processen. Läser via
gatewayens admin-endpoints (kräver master) och skriver ${FIXER_DATA}/llm_spend.json
som webb-appen (llm_status.py) sedan läser utan att själv behöva master-nyckeln.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections import defaultdict

import httpx

BASE = "http://litellm:4000"
MK = os.environ.get("MK", "")
OUT = os.path.join(os.environ.get("FIXER_DATA", "/data"), "llm_spend.json")

# Nyckel-id -> nyckelns värde (finns i agent-fixer-containerns env). litellm loggar spend
# per SHA-256(nyckel), så vi kan summera LIVSTIDS-kostnad per nyckel deterministiskt.
_KEYS = {
    "bolt": os.environ.get("FIXER_STATUS_BOLT_KEY", ""),
    "fixer": os.environ.get("GATEWAY_API_KEY", ""),
}


def _friendly(model: str) -> str:
    m = (model or "").split("/")[-1].lower()
    if "qwen" in m:
        return "Lokal kodmodell (Qwen3.8-27B)"
    if "codestral" in m:
        return "Lokal kodmodell (Codestral)"      # historik före 2026-08-17
    if "gpt-5.5" in m or "gpt5.5" in m:
        return "Moln-EU (GPT-5.5)"
    if "opus" in m or "claude" in m:
        return "Frontier (Claude Opus)"
    if "image" in m:
        return "Bildmodell"
    if "embed" in m:
        return "Embeddings"
    return model or "okänd"


def main() -> None:
    out = {"total_spend": None, "per_model": [], "snapshot_at": int(time.time())}
    h = {"Authorization": f"Bearer {MK}"}
    with httpx.Client(timeout=30) as c:
        try:
            g = c.get(f"{BASE}/global/spend", headers=h).json()
            out["total_spend"] = round(float(g.get("spend") or 0), 2)
        except Exception:  # noqa: BLE001
            pass
        # Gatewayens färdiga summeringar (svarar på millisekunder). Tidigare hämtades hela
        # /spend/logs: 10 000 rader, ~11 s, och det låste gatewayen var 10:e minut, så
        # AI-anrop och hälsokontroller fick ReadTimeout. Loggen var dessutom avkortad
        # till de senaste 10 000 raderna, så summorna var inte livstid. (2026-11-23)
        try:
            per: dict[str, float] = defaultdict(float)
            for rad in c.get(f"{BASE}/global/spend/models", params={"limit": 100}, headers=h).json():
                per[_friendly(str(rad.get("model")))] += float(rad.get("total_spend") or 0)
            out["per_model"] = [{"model": m, "spend": round(s, 2)}
                                for m, s in sorted(per.items(), key=lambda x: -x[1]) if s > 0.005][:6]
        except Exception:  # noqa: BLE001
            pass
        try:
            per_key_hash: dict[str, float] = defaultdict(float)
            for rad in c.get(f"{BASE}/global/spend/keys", params={"limit": 1000}, headers=h).json():
                per_key_hash[str(rad.get("api_key") or "")] += float(rad.get("total_spend") or 0)
            # Livstids-kostnad per nyckel: matcha SHA-256(nyckel) mot gatewayens api_key-hash.
            hashes = {name: hashlib.sha256(v.encode()).hexdigest() for name, v in _KEYS.items() if v}
            out["key_total"] = {name: round(per_key_hash.get(hsh, 0.0), 2) for name, hsh in hashes.items()}
        except Exception:  # noqa: BLE001
            pass
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f)
    os.replace(tmp, OUT)
    print(f"wrote {OUT} total={out['total_spend']} models={len(out['per_model'])}")


if __name__ == "__main__":
    main()
