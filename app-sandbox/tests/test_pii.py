"""Regressionslås: PII-maskning ska vara PÅ för alla molnmodeller, AV för lokal (Spår C)."""
from app import pii


def test_cloud_models_are_masked():
    assert pii.guardrails_for("formai-cloud") == ["forma-pii-mask"]
    assert pii.guardrails_for("formai-frontier") == ["forma-pii-mask"]
    assert pii.masks_cloud("formai-cloud") is True


def test_local_model_never_masked():
    assert pii.guardrails_for("formai-coder") == []
    assert pii.masks_cloud("formai-coder") is False


def test_unknown_model_is_masked_by_default():
    # FAIL-SAFE: en ny/okänd modell antas vara moln → maskas tills den aktivt undantas.
    assert pii.guardrails_for("some-new-cloud-model") == ["forma-pii-mask"]
    assert pii.guardrails_for(None) == ["forma-pii-mask"]
