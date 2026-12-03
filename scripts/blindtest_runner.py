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

Resultat hamnar i ./blindtest_resultat/.
Beroenden:  pip install openai openpyxl
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

OUT = Path("blindtest_resultat")
RAW = OUT / "raw"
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


def load_prompts() -> list[tuple[str, str]]:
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
                return rows
        except Exception as e:  # noqa: BLE001
            print(f"Kunde inte läsa xlsx ({e}); använder reservlistan.")
    return FALLBACK_PROMPTS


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


def run(model: str, tag: str) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    client = _client()
    prompts = load_prompts()
    results = {"tag": tag, "model": model, "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "answers": {}}
    for pid, text in prompts:
        t0 = time.time()
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}],
                temperature=0.2,
                max_tokens=4000,
            )
            answer = resp.choices[0].message.content or ""
            err = None
        except Exception as e:  # noqa: BLE001
            answer, err = "", str(e)
        dt = round(time.time() - t0, 1)
        results["answers"][pid] = {"prompt": text, "answer": answer, "error": err, "sekunder": dt}
        print(f"  {pid}: {'FEL: ' + err if err else f'{len(answer)} tecken på {dt}s'}")
    path = RAW / f"{tag}.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Sparade {path}")


def assemble() -> None:
    files = sorted(RAW.glob("*.json"))
    if len(files) < 2:
        sys.exit(f"Behöver minst 2 körningar i {RAW}/ (hittade {len(files)}).")
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    labels = [f"Modell {c}" for c in "ABCDE"[: len(runs)]]
    order = list(range(len(runs)))
    random.shuffle(order)  # lotta vilken modell som blir A/B/C
    mapping = {labels[i]: runs[order[i]]["tag"] for i in range(len(runs))}

    (OUT / "NYCKEL_hemlig.json").write_text(
        json.dumps({"mappning": mapping, "skapad": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    prompts = load_prompts()
    bedoma = OUT / "for_bedomning"
    bedoma.mkdir(parents=True, exist_ok=True)
    for pid, text in prompts:
        lines = [f"# {pid}\n", f"**Uppgift:** {text}\n", "---\n"]
        for i, label in enumerate(labels):
            run_obj = runs[order[i]]
            a = run_obj["answers"].get(pid, {})
            ans = a.get("answer") or f"*(inget svar — {a.get('error','okänt fel')})*"
            lines.append(f"## {label}\n")
            lines.append(f"_svarstid: {a.get('sekunder','?')} s_\n")
            lines.append("\n```\n" + ans.strip() + "\n```\n")
        (bedoma / f"{pid}.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"Skrev {len(prompts)} anonyma bedömningsfiler i {bedoma}/")
    print(f"Nyckel (HÅLL DOLD): {OUT/'NYCKEL_hemlig.json'}")
    print("Bedöm i FormAI_Modellblindtest.xlsx, avslöja nyckeln först efter beslut.")


def main() -> None:
    ap = argparse.ArgumentParser(description="FormA(I) modellblindtest-runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("run", help="Kör 16 prompter mot den modell som serveras nu")
    pr.add_argument("--model", required=True, help="model_name i litellm/config.yaml (t.ex. formai-coder)")
    pr.add_argument("--tag", required=True, help="kort etikett för modellen, t.ex. qwen36-27b")
    sub.add_parser("assemble", help="Lotta A/B/C och skriv anonyma bedömningsfiler")
    args = ap.parse_args()
    if args.cmd == "run":
        run(args.model, args.tag)
    elif args.cmd == "assemble":
        assemble()


if __name__ == "__main__":
    main()
