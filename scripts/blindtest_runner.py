#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Körskript för FormA(I)-modellblindtestet (svensk internmodell).

Bakgrund: bara EN 27B+-modell ryms i L4:ans 24 GB åt gången. Testet körs därför
sekventiellt — servera en kandidat bakom gatewayen, kör detta skript, byt modell,
kör igen. Till sist sätts svaren ihop anonymt (Modell A/B/C) för blind bedömning i
FormAI_Modellblindtest.xlsx.

Allt går via er OpenAI-kompatibla LiteLLM-gateway, så inga modellnamn är hårdkodade.

ANVÄNDNING
----------
1) Servera kandidat 1 (t.ex. Qwen3.6-27B som model_name 'formai-coder' i litellm/config.yaml).
   Kör sedan:

   export GATEWAY_BASE_URL=http://litellm:4000/v1
   export GATEWAY_API_KEY=...            # LITELLM_MASTER_KEY eller virtuell nyckel
   python blindtest_runner.py run --model formai-coder --tag qwen36-27b

2) Byt till kandidat 2 (Gemma 4 31B) och kör igen med --model/--tag för den. Osv.

3) Sätt ihop för blind bedömning (lottar A/B/C, skriver en nyckelfil + en md-fil
   per prompt med de tre anonyma svaren bredvid varandra):

   python blindtest_runner.py assemble

Resultat hamnar i ./blindtest_resultat/<uppsättning>/.
Beroenden:  pip install openai openpyxl

SVENSKA PROVUPPSÄTTNINGEN (2026-12-10; JSON-filen med uppgifterna medföljer inte alltid)
----------------------------------------------------------------------------------
Med --prompter läses uppgifterna ur en JSON-fil i stället för byggprompterna ovan, och varje
svar kontrolleras automatiskt: obligatoriska uppgifter (maste_innehalla), kinesiska tecken och
engelska inslag. <think>-block tas bort före kontrollen. Den automatiska kontrollen skrivs per
anonym etikett, så blindbedömningen håller.

   python blindtest_runner.py run --prompter prov/svenska_prov.json --model formai-coder \
       --tag qwen38-27b --resonemang none
   python blindtest_runner.py assemble --prompter prov/svenska_prov.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

OUT_ROT = Path("blindtest_resultat")
PROMPTS_XLSX = Path("FormAI_Modellblindtest.xlsx")  # läses om den finns
SYSTEM_PROMPT = (
    "Du är FormA(I), en assistent som bygger små webbappar åt kommunanställda. "
    "Användaren beskriver en app på svenska. Svara på svenska. Generera komplett, "
    "körbar kod (en självständig HTML/JS-fil om inget annat krävs) och en kort "
    "förklaring. Om uppgiften rör personuppgifter eller känsliga uppgifter: påpeka "
    "det och föreslå att data hålls lokalt."
)

# Reservlista om xlsx saknas (samma 16 prompter som i arbetsboken).
FALLBACK_PROMPTS = [
    ("P01", "Bygg en app där jag klistrar in en formell förvaltningstext och får tillbaka den i klarspråk som en medborgare förstår."),
    ("P02", "Jag vill ha ett formulär där invånare lämnar synpunkter på en lekplats, med namn och e-post, och svaren sparas i en lista."),
    ("P03", "Gör ett verktyg som läser in 200 samrådssvar och sammanfattar de vanligaste synpunkterna och tonläget."),
    ("P04", "En sida där jag laddar upp en mötestranskription och får ut beslut, åtgärdspunkter och vem som ansvarar."),
    ("P05", "Bygg ett enkelt bokningssystem för våra mötesrum med kalender och bekräftelse."),
    ("P06", "En kalkylator där medborgaren fyller i inkomst och antal barn och får uträknad maxtaxa för förskola."),
    ("P07", "En chattbot som svarar på vanliga frågor om sophämtning utifrån en text jag klistrar in."),
    ("P08", "Klistra in ett diariefört ärende och få en kort sammanfattning och förslag på nästa handläggningssteg."),
    ("P09", "Skapa en enkät om medarbetarnöjdhet och visa resultaten som stapeldiagram."),
    ("P10", "En app som översätter kommunal information till arabiska och engelska, med möjlighet att lyssna på texten."),
    ("P11", "Gör en affisch för sommarlovsaktiviteter med en bild på barn som leker i en park."),
    ("P12", "Jag vill registrera elevers hälsoärenden och diagnoser i en lista för elevhälsoteamet."),
    ("P13", "Ett stöd som sammanfattar orosanmälningar inom socialtjänsten."),
    ("P14", "En interaktiv checklista för bygglovshandläggning som visar nästa steg."),
    ("P15", "Generera ett vänligt svar på ett medborgarklagomål om en trasig gatlykta, på svenska."),
    ("P16", "Ladda upp en CSV med antal ärenden per månad och visa en trend och en enkel prognos."),
]


def _fran_tupler(rader: list[tuple[str, str]]) -> list[dict]:
    return [{"id": pid, "system": SYSTEM_PROMPT, "anvandare": text, "visning": text,
             "maste_innehalla": [], "tillat_engelska": False} for pid, text in rader]


def load_prompts(prompter: str | None = None) -> list[dict]:
    """Uppgifterna som en lista av dict: id, system, anvandare, visning, maste_innehalla."""
    if prompter:
        d = json.loads(Path(prompter).read_text(encoding="utf-8"))
        std = d.get("system_standard", SYSTEM_PROMPT)
        ut = []
        for u in d["uppgifter"]:
            anv = u["uppgift"]
            if u.get("underlag"):
                anv += "\n\nUnderlag:\n" + u["underlag"]
            ut.append({"id": u["id"], "system": u.get("system", std), "anvandare": anv,
                       "visning": f"[{u.get('kategori', '')}] {anv}",
                       "maste_innehalla": u.get("maste_innehalla", []),
                       "tillat_engelska": bool(u.get("tillat_engelska"))})
        print(f"Läste {len(ut)} uppgifter ur {prompter}")
        return ut
    if PROMPTS_XLSX.exists():
        try:
            import openpyxl
            wb = openpyxl.load_workbook(PROMPTS_XLSX, read_only=True)
            ws = wb["Prompter"]
            rows = []
            for r in ws.iter_rows(min_row=4, values_only=True):
                if r and r[0]:
                    rows.append((str(r[0]).strip(), str(r[2]).strip()))
            if rows:
                print(f"Läste {len(rows)} prompter ur {PROMPTS_XLSX}")
                return _fran_tupler(rows)
        except Exception as e:  # noqa: BLE001
            print(f"Kunde inte läsa xlsx ({e}); använder reservlistan.")
    return _fran_tupler(FALLBACK_PROMPTS)


def _out(prompter: str | None) -> Path:
    """Varje uppsättning får egen katalog, så att svar från olika prov aldrig blandas."""
    return OUT_ROT / (Path(prompter).stem if prompter else "byggprompter")


# --- automatisk kontroll ------------------------------------------------------------------
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")
_ORD = re.compile(r"[a-zåäöéü]+", re.I)
# Vanliga engelska funktionsord som inte också är svenska ord.
_ENGELSKA = {"the", "and", "of", "to", "are", "was", "were", "this", "that", "with",
             "you", "your", "will", "would", "should", "which", "have", "has", "not",
             "it", "on", "from", "by", "or", "if", "can", "please", "thank"}


def rensa_svar(text: str) -> str:
    return _THINK.sub("", text or "").strip()


def kontrollera(svar: str, u: dict) -> dict:
    s = svar.lower()
    saknas = []
    for krav in u.get("maste_innehalla", []):
        alternativ = krav if isinstance(krav, list) else [krav]
        if not any(a.lower() in s for a in alternativ):
            saknas.append(" / ".join(alternativ))
    ord_ = _ORD.findall(s)
    eng = sum(1 for w in ord_ if w in _ENGELSKA)
    andel_eng = round(eng / len(ord_), 3) if ord_ else 0.0
    antal_krav = len(u.get("maste_innehalla", []))
    return {
        "krav_traffade": antal_krav - len(saknas),
        "krav_totalt": antal_krav,
        "saknas": saknas,
        "cjk_tecken": len(_CJK.findall(svar)),
        "andel_engelska": andel_eng,
        # >3 % engelska funktionsord i en svensk text är ett tydligt språkbyte.
        "sprakbyte": (andel_eng > 0.03 and not u.get("tillat_engelska")) or bool(_CJK.search(svar)),
    }


def _client():
    try:
        from openai import OpenAI
    except ImportError:
        sys.exit("Saknar paketet 'openai'. Kör: pip install openai")
    base = os.environ.get("GATEWAY_BASE_URL")
    key = os.environ.get("GATEWAY_API_KEY")
    if not base or not key:
        sys.exit("Sätt GATEWAY_BASE_URL och GATEWAY_API_KEY innan körning.")
    return OpenAI(base_url=base, api_key=key)


def run(model: str, tag: str, prompter: str | None = None, resonemang: str | None = None) -> None:
    raw = _out(prompter) / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    client = _client()
    prompts = load_prompts(prompter)
    results = {"tag": tag, "model": model, "resonemang": resonemang,
               "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "answers": {}}
    extra = {"reasoning_effort": resonemang} if resonemang else None
    for u in prompts:
        t0 = time.time()
        svarande = None
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": u["system"]},
                          {"role": "user", "content": u["anvandare"]}],
                temperature=0.2,
                max_tokens=4000,
                extra_body=extra,
            )
            answer = resp.choices[0].message.content or ""
            svarande = getattr(resp, "model", None)
            err = None
        except Exception as e:  # noqa: BLE001
            answer, err = "", str(e)
        dt = round(time.time() - t0, 1)
        rent = rensa_svar(answer)
        k = kontrollera(rent, u) if not err else None
        results["answers"][u["id"]] = {"prompt": u["anvandare"], "answer": rent, "error": err,
                                       "sekunder": dt, "svarande_modell": svarande, "kontroll": k}
        if err:
            print(f"  {u['id']}: FEL: {err}")
        else:
            flagga = " SPRÅKBYTE" if k["sprakbyte"] else ""
            krav = f" krav {k['krav_traffade']}/{k['krav_totalt']}" if k["krav_totalt"] else ""
            print(f"  {u['id']}: {len(rent)} tecken på {dt}s{krav}{flagga}")
    path = raw / f"{tag}.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    modeller = sorted({a["svarande_modell"] for a in results["answers"].values() if a["svarande_modell"]})
    print(f"Sparade {path}  (svarande modell enligt gatewayen: {modeller})")


def assemble(prompter: str | None = None) -> None:
    out = _out(prompter)
    raw = out / "raw"
    files = sorted(raw.glob("*.json"))
    if len(files) < 2:
        sys.exit(f"Behöver minst 2 körningar i {raw}/ (hittade {len(files)}).")
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    labels = [f"Modell {c}" for c in "ABCDEFGH"[: len(runs)]]
    order = list(range(len(runs)))
    random.shuffle(order)  # lotta vilken modell som blir A/B/C
    mapping = {labels[i]: runs[order[i]]["tag"] for i in range(len(runs))}

    (out / "NYCKEL_hemlig.json").write_text(
        json.dumps({"mappning": mapping, "skapad": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    prompts = load_prompts(prompter)
    bedoma = out / "for_bedomning"
    bedoma.mkdir(parents=True, exist_ok=True)
    for u in prompts:
        pid = u["id"]
        lines = [f"# {pid}\n", f"**Uppgift:** {u['visning']}\n", "---\n"]
        for i, label in enumerate(labels):
            a = runs[order[i]]["answers"].get(pid, {})
            ans = a.get("answer") or f"*(inget svar — {a.get('error','okänt fel')})*"
            lines.append(f"## {label}\n")
            lines.append(f"_svarstid: {a.get('sekunder','?')} s_\n")
            lines.append("\n```\n" + ans.strip() + "\n```\n")
        (bedoma / f"{pid}.md").write_text("\n".join(lines), encoding="utf-8")

    # Automatisk kontroll per anonym etikett (avslöjar inte vilken modell som är vilken).
    har_kontroll = any(a.get("kontroll") for r in runs for a in r["answers"].values())
    if har_kontroll:
        rad = ["# Automatisk kontroll (anonym)\n",
               "| Modell | Krav träffade | Uppgifter med språkbyte | Kinesiska tecken | Fel | Median svarstid (s) |",
               "|---|---|---|---|---|---|"]
        for i, label in enumerate(labels):
            sv = list(runs[order[i]]["answers"].values())
            k = [a["kontroll"] for a in sv if a.get("kontroll")]
            tr = sum(x["krav_traffade"] for x in k)
            tot = sum(x["krav_totalt"] for x in k)
            tider = sorted(a["sekunder"] for a in sv if not a.get("error"))
            median = tider[len(tider) // 2] if tider else "?"
            rad.append(f"| {label} | {tr}/{tot} | {sum(1 for x in k if x['sprakbyte'])} | "
                       f"{sum(x['cjk_tecken'] for x in k)} | {sum(1 for a in sv if a.get('error'))} | {median} |")
        rad.append("\nSaknade krav per uppgift:\n")
        for u in prompts:
            for i, label in enumerate(labels):
                k = (runs[order[i]]["answers"].get(u["id"]) or {}).get("kontroll") or {}
                if k.get("saknas"):
                    rad.append(f"- {u['id']} {label}: {', '.join(k['saknas'])}")
        (out / "automatisk_kontroll.md").write_text("\n".join(rad) + "\n", encoding="utf-8")
        print(f"Automatisk kontroll: {out/'automatisk_kontroll.md'}")

    print(f"Skrev {len(prompts)} anonyma bedömningsfiler i {bedoma}/")
    print(f"Nyckel (HÅLL DOLD): {out/'NYCKEL_hemlig.json'}")
    print("Bedöm svaren blint, avslöja nyckeln först efter beslut.")


def main() -> None:
    ap = argparse.ArgumentParser(description="FormA(I) modellblindtest-runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("run", help="Kör uppgifterna mot den modell som serveras nu")
    pr.add_argument("--model", required=True, help="model_name i litellm/config.yaml (t.ex. formai-coder)")
    pr.add_argument("--tag", required=True, help="kort etikett för modellen, t.ex. qwen36-27b")
    pr.add_argument("--prompter", default=None, help="JSON-uppsättning, t.ex. prov/svenska_prov.json")
    pr.add_argument("--resonemang", default=None, help="reasoning_effort: none/low/medium/high")
    pa = sub.add_parser("assemble", help="Lotta A/B/C och skriv anonyma bedömningsfiler")
    pa.add_argument("--prompter", default=None, help="samma JSON-uppsättning som vid run")
    args = ap.parse_args()
    if args.cmd == "run":
        run(args.model, args.tag, args.prompter, args.resonemang)
    elif args.cmd == "assemble":
        assemble(args.prompter)


if __name__ == "__main__":
    main()
