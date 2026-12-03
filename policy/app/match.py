"""Matchning: signal (trend/nyhet/utlysning) -> behov + byggda appar (portfölj).

Hjärtat i det agentiska omvärldsbevaknings-flödet: ta en inkommande text (t.ex. en
utlysning eller en trendsignal) och hitta vilka av organisationens BEHOV (needs.py) och redan
BYGGDA appar (registry.py) den matchar.

Designval: TRANSPARENT lexikal matchning (viktad term-överlappning), inte en svart
låda. Varje träff motiveras med vilka termer som matchade och en poäng (0..1). Det är
medvetet — för en kommunal beslutsstödjande funktion ska man kunna se VARFÖR något
matchade. Semantisk matchning (embeddings via formai-embed) kan läggas på i Fas 2 för
att fånga synonymer; lämnas som krok nedan.
"""
from __future__ import annotations

import re

from . import needs as needs_mod
from . import registry

# Svenska stoppord (litet, konservativt urval) + generiska ord som inte bär mening.
_STOP = {
    "och", "att", "det", "som", "för", "med", "den", "till", "av", "en", "ett", "är",
    "på", "de", "vi", "om", "har", "kan", "ska", "samt", "eller", "men", "i", "så",
    "vår", "våra", "vårt", "deras", "dess", "samt", "inom", "mot", "från", "vid",
    "the", "and", "for", "with", "this", "that", "from", "our",
}


def _tokens(text: str) -> list[str]:
    """Normalisera till meningsbärande termer: gemener, dela på icke-bokstäver,
    släng stoppord och korta tokens."""
    if not text:
        return []
    raw = re.split(r"[^0-9a-zåäöéü]+", text.lower())
    return [t for t in raw if len(t) >= 3 and t not in _STOP]


def _candidates(sources: list[str]) -> list[dict]:
    """Bygg en gemensam kandidatlista ur behov och/eller AI-registret.
    Varje kandidat: {kind, id, titel, text, nyckelord}."""
    out: list[dict] = []
    if "behov" in sources or "needs" in sources:
        for n in needs_mod.list_needs(status="aktiv"):
            out.append({
                "kind": "behov",
                "id": n["id"],
                "titel": n.get("titel", ""),
                "text": n.get("beskrivning", ""),
                "nyckelord": n.get("nyckelord", []),
                "omrade": n.get("omrade", ""),
                "agare": n.get("agare", ""),
            })
    if "app" in sources or "registry" in sources or "portfolj" in sources:
        for e in registry.list_entries():
            if e.get("status") == "avvecklad":
                continue
            out.append({
                "kind": "app",
                "id": e["project_id"],
                "titel": e.get("titel", ""),
                "text": (e.get("syfte", "") + " " + e.get("datakategorier", "")).strip(),
                "nyckelord": [],
                "agare": e.get("agare") or "",
                "risknivå": e.get("risknivå", ""),
            })
    return out


def _score(query_tokens: set[str], cand: dict) -> tuple[float, list[str]]:
    """Viktad överlappning. Titel- och nyckelordsträffar väger tyngre än brödtext.
    Returnerar (poäng 0..1, matchade termer)."""
    title_tok = set(_tokens(cand.get("titel", "")))
    body_tok = set(_tokens(cand.get("text", "")))
    kw_tok = set(_tokens(" ".join(cand.get("nyckelord", []))))

    matched: set[str] = set()
    raw = 0.0
    for t in query_tokens:
        if t in kw_tok:
            raw += 3.0; matched.add(t)
        elif t in title_tok:
            raw += 2.0; matched.add(t)
        elif t in body_tok:
            raw += 1.0; matched.add(t)

    if not query_tokens:
        return 0.0, []
    # Normalisera mot bästa möjliga (alla frågetermer som nyckelordsträff = 3*N).
    score = raw / (3.0 * len(query_tokens))
    return round(min(score, 1.0), 3), sorted(matched)


def _motivering(cand: dict, matched: list[str], score: float) -> str:
    kind = "Behov" if cand["kind"] == "behov" else "App i portföljen"
    if not matched:
        return f"{kind}: ingen tydlig termöverlappning."
    return (f"{kind} '{cand['titel']}' matchar på: {', '.join(matched)} "
            f"(poäng {score}).")


def match(text: str, sources: list[str] | None = None, top_k: int = 5,
          min_score: float = 0.08) -> dict:
    """Matcha en signal mot behov + portfölj. Returnerar rankade träffar med
    motivering (förklarbarhet)."""
    sources = sources or ["behov", "app"]
    qtok = set(_tokens(text))
    results = []
    for cand in _candidates(sources):
        score, matched = _score(qtok, cand)
        if score < min_score:
            continue
        results.append({
            "kind": cand["kind"],
            "id": cand["id"],
            "titel": cand["titel"],
            "agare": cand.get("agare", ""),
            "score": score,
            "matched_terms": matched,
            "motivering": _motivering(cand, matched, score),
            **({"risknivå": cand["risknivå"]} if cand.get("risknivå") else {}),
            **({"omrade": cand["omrade"]} if cand.get("omrade") else {}),
        })
    results.sort(key=lambda r: r["score"], reverse=True)
    results = results[: max(1, top_k)]
    return {
        "query_terms": sorted(qtok),
        "sources": sources,
        "count": len(results),
        "matches": results,
        "metod": "lexikal viktad termöverlappning (transparent)",
    }
