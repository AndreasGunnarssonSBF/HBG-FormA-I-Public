# SSO med Entra ID (F-20) — komplett uppsättning

Lägger inloggning med organisationens konto framför hela FormA(I) (byggytan + de publicerade
apparna), via **oauth2-proxy** som Traefik **forward-auth**. Ingen sida visas utan
giltig inloggning.

Filer här:
- `oauth2-proxy.cfg` — proxykonfiguration (provider, vilka som får logga in, cookies).
- `compose.sso.yml` — overlay som startar oauth2-proxy och skyddar `bolt` + `app-sandbox`.

---

## Steg 1 — Registrera en app i Entra ID (Azure Portal)

1. Azure Portal → **Microsoft Entra ID** → **App registrations** → **New registration**.
2. Namn: t.ex. `FormA(I) – SSO`. Konton: **Single tenant** (endast denna organisation).
3. **Redirect URI** (typ *Web*):
   `https://forma.formai.example/oauth2/callback`
   (måste matcha `redirect_url` i `oauth2-proxy.cfg` exakt).
4. Skapa, och notera från **Overview**: **Application (client) ID** och **Directory (tenant) ID**.
5. **Certificates & secrets** → **New client secret** → kopiera **värdet** (visas en gång).
6. **API permissions** → standard (`openid`, `profile`, `email`) räcker. Om ni vill låsa
   till en grupp: lägg till `GroupMember.Read.All` och använd `allowed_groups` i cfg:n.

## Steg 2 — Fyll i hemligheterna i `.env` på servern

```bash
ENTRA_TENANT_ID=<tenant-GUID>
OAUTH2_PROXY_CLIENT_ID=<application-client-id>
OAUTH2_PROXY_CLIENT_SECRET=<client-secret-värdet>
# 32-byte cookie-nyckel (genereras lokalt):
OAUTH2_PROXY_COOKIE_SECRET=<klistra in resultatet nedan>
```

Generera cookie-nyckeln:

```bash
python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

## Steg 3 — Bekräfta vilka som får logga in

I `oauth2-proxy.cfg`: `email_domains = ["kommun.example"]` (justera till er exakta
domän). Vill ni hellre låsa till en Entra-**grupp**, byt mot `allowed_groups` och lägg
till grupp-scope i app-registreringen.

## Steg 4 — Starta med overlay:n

```bash
docker compose -f docker-compose.yml -f deploy/sso/compose.sso.yml up -d
```

## Steg 5 — Verifiera

- Öppna `https://forma.formai.example` → du ska skickas till Microsoft-inloggning
  och tillbaka, och först därefter se byggytan.
- Öppna en publicerad app `https://forma.formai.example/app/<id>/` → ska också kräva
  inloggning (skyddas av samma middleware).

---

## Felsökning

| Symptom | Trolig orsak | Åtgärd |
|---------|--------------|--------|
| `redirect_uri mismatch` | Redirect-URI i Entra ≠ `redirect_url` i cfg | Gör dem identiska (inkl. `https://` och `/oauth2/callback`) |
| Alla nekas | Fel domän i `email_domains` / fel grupp | Kontrollera domän eller `allowed_groups` |
| Omdirigeringsloop | Cookie-secret saknas/fel längd | Sätt en giltig 32-byte `OAUTH2_PROXY_COOKIE_SECRET` |
| `invalid_client` | Fel client-id/secret | Kontrollera `OAUTH2_PROXY_CLIENT_ID`/`_SECRET` |
| Funkar för bolt men inte apparna | Middleware ej på apps-routern | Bekräfta `app-sandbox`-labeln i `compose.sso.yml` |

> Tunneln (Cloudflared) terminerar TLS, så `cookie_secure = true` gäller. Inga
> inkommande portar öppnas — inloggningen sker över samma utgående tunnel som allt annat.
