

# ---- 2026-09-10: PII-larmen ar med i 06/18-korningen -------------------------
# "Stang om vi ser att appen gor nagot konstigt" byggde pa att nagon oppnade en
# admin-sida. Vakten kor anda tva ganger om dygnet och mejlar - da ska larmen med dit.

def test_pii_larm_utloser_mejl_utan_baslinjeavvikelse(monkeypatch, tmp_path):
    """Det viktigaste testet: ett PII-larm pa en I OVRIGT ORORD plattform ska ge mejl.
    Forut kravdes en baslinje-avvikelse - da hade larmet varit helt tyst."""
    from app import integrity

    monkeypatch.setattr(integrity.settings, "projects_dir", str(tmp_path), raising=False)
    mejlade = {}

    def falskt_mejl(korning):
        mejlade["korning"] = korning
        return True, "skickat"

    monkeypatch.setattr(integrity, "_mejla", falskt_mejl)

    poster = {"git.commit": "abc123"}
    integrity.ingest({"kalla": "test", "poster": poster})          # satter baslinje
    mejlade.clear()

    larm = [{"project_id": "app1", "dataklass": "öppen", "traffar": 2,
             "typer": {"EMAIL_ADDRESS": 3}, "bor_arkiveras": False}]
    korning = integrity.ingest({"kalla": "test", "poster": poster, "pii_larm": larm})

    assert korning["avvikelser"] == [], "baslinjen var ju oforandrad"
    assert korning["pii_larm"] == larm
    assert mejlade.get("korning"), "inget mejl skickades for PII-larmet"


def test_pii_larm_ar_inte_en_del_av_baslinjen(monkeypatch, tmp_path):
    """Larmet far inte kunna godkannas bort. Ett larm om en app som missköter sig ar
    ingen driftsattning man kvitterar med en ny normal."""
    from app import integrity

    monkeypatch.setattr(integrity.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(integrity, "_mejla", lambda k: (True, "skickat"))

    poster = {"git.commit": "abc123"}
    integrity.ingest({"kalla": "test", "poster": poster})
    integrity.ingest({"kalla": "test", "poster": poster,
                      "pii_larm": [{"project_id": "app1", "typer": {"IBAN_CODE": 1}}]})
    integrity.godkann_baslinje("nagon@exempelby.se", "efter deploy")
    # Nasta korning med samma larm ska fortfarande rapportera det.
    korning = integrity.ingest({"kalla": "test", "poster": poster,
                                "pii_larm": [{"project_id": "app1", "typer": {"IBAN_CODE": 1}}]})
    assert korning["pii_larm"], "larmet godkandes bort med baslinjen"
