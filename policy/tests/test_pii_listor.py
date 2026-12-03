"""Entitetslistorna för PII-maskningen måste hålla ihop (skrevs 2026-11-22).

Maskningen sker på tre ställen, och var och en skickar sin EGEN lista till Presidio:
  * policy/app/pii.py        – chattens väg till molnet (maska_for_strom)
  * app-sandbox/app/pii.py   – byggen och apparnas PII-larm
  * litellm/config.yaml      – guardrailen, reservvägen när den lokala maskningen inte går
och presidio/recognizers.yml avgör vilka entiteter som alls KAN hittas.

Det som måste hålla:
  1. Varje entitet som någon lista begär finns i Presidio (inbyggd eller egen recognizer).
     Annars maskas den aldrig, utan att något larmar.
  2. Byggens lista (app-sandbox) och guardrailens är samma. Guardrailen är reservvägen för
     byggen; skiljer de sig maskas ett bygge olika beroende på om sidecarsen svarar.
  3. Chattens lista innehåller allt byggena maskar (den får ha fler, som SE_ADRESS).
  4. SE_ADRESS finns INTE i byggens lista eller guardrailen (P-1: förstör genererad kod).

Filerna ligger utanför policy/. Saknas de (en image med bara policy) hoppas testet över.
"""
from __future__ import annotations

import ast
import os
import re

import pytest

ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INBYGGDA = {"EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE"}   # predefined i recognizers.yml


def _las(rel: str) -> str:
    p = os.path.join(ROT, rel)
    if not os.path.exists(p):
        pytest.skip(f"{rel} finns inte i den här miljön")
    with open(p, encoding="utf-8") as f:
        return f.read()


def _tupel(kalla: str, namn: str = "PII_ENTITIES") -> set[str]:
    for nod in ast.walk(ast.parse(kalla)):
        if isinstance(nod, (ast.Assign, ast.AnnAssign)):
            mal = nod.targets[0] if isinstance(nod, ast.Assign) else nod.target
            if isinstance(mal, ast.Name) and mal.id == namn:
                return {e.value for e in nod.value.elts}
    raise AssertionError(f"{namn} hittades inte")


def _egna_entiteter() -> set[str]:
    return set(re.findall(r'supported_entity:\s*"([A-Z_]+)"', _las("presidio/recognizers.yml")))


def _guardrail() -> set[str]:
    yml = _las("litellm/config.yaml")
    block = yml.split("pii_entities_config:", 1)[1]
    ut = set()
    for rad in block.splitlines()[1:]:
        if rad.strip().startswith("#") or not rad.strip():
            continue
        m = re.match(r'\s+([A-Z_]+):\s*"?MASK"?', rad)
        if not m:
            break
        ut.add(m.group(1))
    return ut


def test_alla_begarda_entiteter_finns_i_presidio():
    finns = INBYGGDA | _egna_entiteter()
    for namn, lista in (("policy", _tupel(_las("policy/app/pii.py"))),
                        ("app-sandbox", _tupel(_las("app-sandbox/app/pii.py"))),
                        ("guardrail", _guardrail())):
        saknas = lista - finns
        assert not saknas, f"{namn} begär entiteter som Presidio inte känner till: {saknas}"


def test_byggen_och_guardrail_maskar_samma_sak():
    assert _tupel(_las("app-sandbox/app/pii.py")) == _guardrail()


def test_chatten_maskar_minst_det_byggena_maskar():
    assert _tupel(_las("app-sandbox/app/pii.py")) <= _tupel(_las("policy/app/pii.py"))


def test_adresser_bara_i_chatten():
    assert "SE_ADRESS" in _tupel(_las("policy/app/pii.py"))
    assert "SE_ADRESS" not in _tupel(_las("app-sandbox/app/pii.py"))
    assert "SE_ADRESS" not in _guardrail()


@pytest.mark.parametrize("text,ska_traffa", [
    ("hon bor på Storgatan 5", True),
    ("Drottninggatan 12B", True),
    ("adress: kullagatan 3 a, Exempelby", True),
    ("Möllevångsvägen 101", True),
    ("Stortorget 1", True),
    ("på vägen 3 gånger", False),          # inget förled: "vägen" ensamt
    ("gatan 5", False),
    ("version 2 av vägledningen", False),
    ("Storgatan", False),                   # utan husnummer
    ("Storgatan 12345", False),             # fem siffror är inget husnummer
])
def test_adressmonstret(text, ska_traffa):
    yml = _las("presidio/recognizers.yml")
    m = re.search(r"Svensk gatuadress.*?regex:\s*'([^']+)'", yml, re.S)
    assert m, "recognizern för gatuadress saknas"
    traff = re.search(m.group(1), text, re.IGNORECASE | re.MULTILINE | re.DOTALL)   # = global_regex_flags 26
    assert bool(traff) is ska_traffa, (text, traff and traff.group(0))
