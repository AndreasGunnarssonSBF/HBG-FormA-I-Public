"""Utbildningen tar bara identiteten från SSO-headern (kodgenomgången 2026-11-21, F-SAK-03).

Cf-Access-Authenticated-User-Email kan bara komma från klienten sedan Cloudflare Access
kopplades bort 2026-09-04. Tidigare vann den – en medarbetare kunde passera spärren,
lämna in test eller godkänna i en kollegas namn."""
from app import main


def test_cf_access_ignoreras():
    assert main._user("kollega@exempelby.se", None) == ""
    assert main._user("kollega@exempelby.se", "jag@exempelby.se") == "jag@exempelby.se"


def test_api_user_kraver_sso_header():
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        main._api_user("kollega@exempelby.se", None)
