"""Transparensmärkning — AI-genererat innehåll och bilder ska märkas.

Digital Ethics: transparens. Lagnära (EU AI Act art. 50). Tre delar:

  1. BILDER: bilder som genereras via gatewayen märks automatiskt — synlig
     etikett i hörnet + inbäddad PNG-metadata + en standardiserad upplysningstext.
  2. GRANSKNINGSFLÖDET: deploy-grinden flaggar (skapar en review, samma flöde som
     röda linjer/klassning) en app som genererar AI-innehåll men inte beskrivit
     hur det märks i sin project.md.
  3. BYGGAREN: get_transparency_guidance (MCP) ger bolt.diy en färdig kodsnutt så
     att märkningen följer med in i byggda appar.

Standardtexter och regler ligger i config/transparens.yaml.
"""
from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass
from io import BytesIO

import yaml

from . import adresser
from . import project_md
from .config import settings

_DEFAULT = {
    "version": "0",
    "enforce": False,
    "upplysning": "Innehåll i den här appen kan vara helt eller delvis AI-genererat.",
    "bild_etikett": "AI-genererad bild",
    "metadata_tagg": adresser.fyll("AI-generated; FormA(I); [[ORG_NAMN]]"),
    "genererande_signaler": [
        "genererar", "skapar text", "skapar bild", "genererar bild", "sammanfattar",
        "formulerar", "utkast", "chatt", "chatbot", "översätter", "skapar innehåll",
    ],
}


def load_policy() -> dict:
    path = os.path.join(settings.config_dir, "transparens.yaml")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if data.get("upplysning"):
                return {**_DEFAULT, **data}
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT


def standard() -> dict:
    p = load_policy()
    return {
        "version": str(p.get("version", "")),
        "upplysning": p["upplysning"],
        "bild_etikett": p["bild_etikett"],
        "metadata_tagg": p["metadata_tagg"],
        "enforce": bool(p.get("enforce", False)),
    }


# --- detektion + projektkontroll (kopplas till granskningsflödet) ------------

def produces_ai_content(text: str) -> list[str]:
    """Returnerar vilka genererande-signaler som matchar texten (tom = ingen)."""
    low = (text or "").lower()
    return [s for s in load_policy().get("genererande_signaler", []) if s.lower() in low]


def project_declares_marking(content: str) -> bool:
    """True om project.md beskriver hur AI-innehåll märks: antingen en
    'Transparens:'-rad med innehåll, eller ett '## Transparens'-avsnitt som inte
    är en kvarlämnad platshållare."""
    if not content:
        return False
    if re.search(r"(?im)^[ \t>*_-]*transpar\w*\s*[:：]\s*(?!<)\S.+$", content):
        return True
    secs = {k.strip().lower(): v for k, v in project_md._sections(content).items()}
    body = secs.get("transparens")
    return bool(body) and not body.lstrip().startswith("<")


@dataclass
class TransparencyResult:
    needs_marking: bool          # appen genererar innehåll
    declared: bool               # project.md beskriver märkning
    ok: bool                     # inget att åtgärda
    enforce: bool                # blockerar deploy om True och inte ok
    signals: list[str]

    @property
    def reason(self) -> str:
        if self.ok:
            return "Transparens: inget att åtgärda."
        return ("Appen verkar generera AI-innehåll men beskriver inte hur det märks "
                "i project.md (lägg en 'Transparens:'-rad).")

    def as_dict(self) -> dict:
        return {
            "needs_marking": self.needs_marking,
            "declared": self.declared,
            "ok": self.ok,
            "enforce": self.enforce,
            "signals": self.signals,
            "reason": self.reason,
        }


def check_project(content: str) -> TransparencyResult:
    enforce = bool(load_policy().get("enforce", False))
    signals = produces_ai_content(content or "")
    declared = project_declares_marking(content or "")
    needs = bool(signals)
    ok = (not needs) or declared
    return TransparencyResult(
        needs_marking=needs, declared=declared, ok=ok, enforce=enforce, signals=signals
    )


# --- bildmärkning (synlig etikett + inbäddad metadata) -----------------------

def mark_png_bytes(data: bytes) -> tuple[bytes, bool]:
    """Märk en PNG som AI-genererad: synlig etikett i nedre hörnet + metadata.
    Returnerar (bytes, marked). Faller tillbaka på oförändrad data om Pillow
    saknas eller bilden inte kan bearbetas (men då är marked=False)."""
    p = load_policy()
    try:
        from PIL import Image, ImageDraw, PngImagePlugin  # noqa: PLC0415

        im = Image.open(BytesIO(data)).convert("RGBA")
        # Synlig etikett (nedre kant), defensivt — fel här ska inte fälla metadata.
        try:
            draw = ImageDraw.Draw(im)
            label = f"  {p['bild_etikett']}  "
            tw = max(8 * len(label), 60)
            th = 22
            x0, y0 = 6, im.height - th - 6
            draw.rectangle([x0, y0, x0 + tw, y0 + th], fill=(0, 0, 0, 160))
            draw.text((x0 + 6, y0 + 4), label.strip(), fill=(255, 255, 255, 255))
        except Exception:  # noqa: BLE001
            pass

        meta = PngImagePlugin.PngInfo()
        meta.add_text("AI-Generated", "true")
        meta.add_text("Comment", p["metadata_tagg"])
        meta.add_text("Software", adresser.fyll("FormA(I) - [[ORG_NAMN]]"))
        out = BytesIO()
        im.convert("RGB").save(out, "PNG", pnginfo=meta)
        return out.getvalue(), True
    except Exception:  # noqa: BLE001
        return data, False


def mark_image_payload(result: dict) -> dict:
    """Märk alla b64-bilder i ett OpenAI-format-svar och bifoga upplysningstext.
    URL-bilder kan inte ommärkas här — då sätts ändå ai_generated + upplysning så
    att appen kan visa märkningen."""
    p = load_policy()
    data = result.get("data") or []
    marked = 0
    for item in data:
        b64 = item.get("b64_json")
        if b64:
            try:
                raw = base64.b64decode(b64)
                new_raw, ok = mark_png_bytes(raw)
                if ok:
                    item["b64_json"] = base64.b64encode(new_raw).decode("ascii")
                    marked += 1
            except Exception:  # noqa: BLE001
                ok = False
        item["ai_generated"] = True
    return {
        **result,
        "ai_generated": True,
        "disclosure": p["upplysning"],
        "bild_etikett": p["bild_etikett"],
        "marked_images": marked,
    }


# --- vägledning till byggaren (bolt.diy) -------------------------------------

def guidance() -> dict:
    """Standard + en färdig kodsnutt som byggda appar ska inkludera, så att
    transparensmärkningen följer med automatiskt."""
    p = load_policy()
    snippet = (
        '<!-- FormA(I) transparensmärkning: visa på sidor med AI-genererat innehåll -->\n'
        '<div role="note" style="font-size:.85em;background:var(--bris);color:var(--ink);'
        'border-radius:8px;padding:8px 12px;margin:8px 0;">\n'
        f'  ℹ️ {p["upplysning"]}\n'
        '</div>'
    )
    return {
        "upplysning": p["upplysning"],
        "bild_etikett": p["bild_etikett"],
        "regler": [
            "Visa upplysningstexten tydligt i appen där AI-genererat innehåll förekommer.",
            "Märk varje AI-genererad bild med en synlig etikett (bilder via FormA(I):s "
            "bildverktyg märks redan automatiskt).",
            "Vid delvis AI-genererat innehåll: märk den delen, inte hela sidan.",
            "Beskriv i project.md (rad 'Transparens:') hur appen märker AI-innehåll.",
        ],
        "html_snippet": snippet,
        "version": str(p.get("version", "")),
    }
