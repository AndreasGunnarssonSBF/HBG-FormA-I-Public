# Ändringar

Varje version som publiceras här får en post: vad som är nytt, vad som ändrats, vad den som
uppdaterar måste göra. Säkerhetsrättningar märks **Säkerhet**.

## 1.0.0 – första versionen för andra kommuner

Första publiceringen som öppen källkod (EUPL-1.2).

- `install.sh`: installation med frågor eller helt automatiskt, slumpade interna hemligheter,
  TLS med eget certifikat eller bakom proxy/tunnel, provläge på CPU utan GPU, lokalt läge utan
  molnnycklar, förslag till cron.
- `verifiera.sh`: kontroll av tjänsterna, modellen och inloggningsspärren, och ett helt app-bygge.
- Inloggning med valfri OIDC-leverantör (Entra ID som förval).
- Kommunprofil: namn, ort, mejldomäner, logotyp och palett utan kodändringar.
- Dokumentation: installation, beslut, säkerhet, drift.

Utbildningen, förbindelsen och kunskapstestet är exempel som ska anpassas (se `BESLUT.md`).
