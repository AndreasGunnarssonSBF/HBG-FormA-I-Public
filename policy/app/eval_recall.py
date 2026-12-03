#!/usr/bin/env python3
"""Recall-harness för RAG-agenterna (intranät/SharePoint) — mät hit@1 / hit@3.

Körs INNE i policy-containern (behöver den lokala embeddings-modellen via gatewayen
och den durabla vektor-DB:n under `RAG_DIR`, t.ex. /app/rag/portalen.db):

    docker compose exec policy python -m app.eval_recall --project portalen --folder portalen
    # eller med en kurerad frågelista (rekommenderas för skarp DoD-mätning):
    docker compose exec policy python -m app.eval_recall --questions /app/rag/questions_portalen.json

Två lägen:
  1. --questions FILE   Kurerade naturliga frågor. FILE = JSON-lista av
                        {"q": "...", "doc": "delsträng som ska finnas i käll-URL/filnamn"}.
                        Detta är det RIKTIGA måttet mot DoD ≥80 % hit@3.
                        Mall finns i `scripts/questions_portalen.example.json` (repo).
  2. (utan fil)         Self-recall: sampla N chunks, bygg en fråga ur ett chunk och
                        kolla om ursprungsdokumentet återfinns via ETT ANNAT chunk
                        (ursprungschunket exkluderas → mäter faktisk generalisering).

Rapporten kör BÅDE ren vektor och hybrid (vektor+BM25 via RRF) så lyftet syns svart
på vitt. Ingen om-embedding sker; hybriden räknas på redan lagrade chunk-texter.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import sys

from .rag import GatewayEmbedder, LocalVectorStore, _safe, bm25_scores, cosine, rrf_fuse


def _load_rows(project: str, folder: str) -> list[dict]:
    data_dir = LocalVectorStore(os.getenv("RAG_DIR", "/app/rag")).data_dir
    path = os.path.join(data_dir, _safe(project) + ".db")
    if not os.path.exists(path):
        sys.exit(f"Hittar ingen vektor-DB: {path}")
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id,doc,text,vec FROM chunks WHERE folder=?", (_safe(folder),)
    ).fetchall()
    con.close()
    if not rows:
        sys.exit(f"Inga chunks i folder={_safe(folder)} (projekt={project}).")
    return [{"id": r["id"], "doc": r["doc"], "text": r["text"], "vec": json.loads(r["vec"])} for r in rows]


def _rank(qvec, qtext, rows, *, hybrid: bool, exclude_id: str | None) -> list[str]:
    """Returnera doc-listan i rankad ordning (dubbletter behålls; toppen först)."""
    idx = [i for i, r in enumerate(rows) if r["id"] != exclude_id]
    vs = [cosine(qvec, rows[i]["vec"]) for i in idx]
    if hybrid and qtext.strip():
        ls = bm25_scores(qtext, [rows[i]["text"] for i in idx])
        v_order = sorted(range(len(idx)), key=lambda j: vs[j], reverse=True)
        l_order = sorted(range(len(idx)), key=lambda j: ls[j], reverse=True)
        fused = rrf_fuse(v_order, l_order, n=len(idx))
    else:
        fused = vs
    order = sorted(range(len(idx)), key=lambda j: fused[j], reverse=True)
    return [rows[idx[j]]["doc"] for j in order]


def _topk_docs(ranked_docs: list[str], k: int) -> list[str]:
    """Unika käll-dokument i rankordning, kapade till k."""
    out: list[str] = []
    for d in ranked_docs:
        if d not in out:
            out.append(d)
        if len(out) >= k:
            break
    return out


def _mid_snippet(text: str, n: int = 140) -> str:
    """En bit ur mitten av chunket (inte inledningen) som frågematerial."""
    t = " ".join(text.split())
    if len(t) <= n:
        return t
    start = max(0, (len(t) - n) // 2)
    return t[start:start + n]


def main() -> None:
    ap = argparse.ArgumentParser(description="Recall-harness för RAG (hit@1/hit@3).")
    ap.add_argument("--project", default=os.getenv("INTRANET_PROJECT_ID", "portalen"))
    ap.add_argument("--folder", default=os.getenv("INTRANET_FOLDER", "portalen"))
    ap.add_argument("--questions", help="JSON-lista {q, doc} med kurerade frågor.")
    ap.add_argument("-n", "--samples", type=int, default=25, help="Antal frågor i self-recall.")
    ap.add_argument("-k", "--topk", type=int, default=3, help="k för hit@k-rapporten (utöver hit@1).")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    rows = _load_rows(args.project, args.folder)
    embedder = GatewayEmbedder()

    if args.questions:
        with open(args.questions, encoding="utf-8") as fh:
            qset = json.load(fh)
        cases = [(c["q"], None, c["doc"]) for c in qset]  # (frågetext, exclude_id, doc-delsträng)
        match = lambda doc, needle: needle.lower() in doc.lower()
    else:
        random.seed(args.seed)
        sample = random.sample(rows, min(args.samples, len(rows)))
        cases = [(_mid_snippet(r["text"]), r["id"], r["doc"]) for r in sample]
        match = lambda doc, target: doc == target

    qvecs = embedder.embed([c[0] for c in cases])

    tally = {"vector": {"h1": 0, "hk": 0}, "hybrid": {"h1": 0, "hk": 0}}
    for (qtext, exclude_id, target), qvec in zip(cases, qvecs):
        for mode in ("vector", "hybrid"):
            ranked = _rank(qvec, qtext, rows, hybrid=(mode == "hybrid"), exclude_id=exclude_id)
            topk = _topk_docs(ranked, args.topk)
            if topk and match(topk[0], target):
                tally[mode]["h1"] += 1
            if any(match(d, target) for d in topk):
                tally[mode]["hk"] += 1

    total = len(cases)
    k = args.topk
    print(f"\nRecall-harness — projekt={args.project} folder={_safe(args.folder)} "
          f"chunks={len(rows)} frågor={total} "
          f"({'kurerade' if args.questions else 'self-recall, seed=' + str(args.seed)})")
    print("-" * 60)
    print(f"{'läge':<10}{'hit@1':>12}{'hit@' + str(k):>12}")
    for mode in ("vector", "hybrid"):
        h1 = tally[mode]["h1"] / total * 100
        hk = tally[mode]["hk"] / total * 100
        print(f"{mode:<10}{h1:>10.0f} %{hk:>10.0f} %")
    dod = tally["hybrid"]["hk"] / total * 100
    print("-" * 60)
    print(f"DoD >=80 % hit@{k}: {'UPPNATT' if dod >= 80 else 'EJ NATT'} "
          f"(hybrid {dod:.0f} %, {tally['hybrid']['hk']}/{total})")


if __name__ == "__main__":
    main()
