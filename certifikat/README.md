# Certifikat (TLS-läget `egen`)

Lägg ert certifikat här om Traefik ska avsluta TLS:

| Fil | Innehåll |
|---|---|
| `fullchain.pem` | certifikatet följt av mellanliggande certifikat (PEM) |
| `privkey.pem` | den privata nyckeln (PEM, utan lösenord), `chmod 600` |

Certifikatet måste gälla för **`*.<FORMAI_DOMAIN>`** (wildcard). Apparna får egna adresser
`<etikett>-app.<FORMAI_DOMAIN>` – det är en del av säkerheten (varje app i sitt eget ursprung) –
så ett certifikat med bara några namn räcker inte.

Filerna läses av Traefik skrivskyddat. Byt dem när certifikatet förnyas; Traefik läser om
`deploy/tls/dynamisk/` av sig själv, men starta om Traefik (`docker compose restart traefik`) om
filnamnen är desamma och ändringen inte syns.

Checka **aldrig** in nyckeln i git: `certifikat/*.pem` står i `.gitignore`.

Kör ni bakom en tunnel eller proxy som avslutar TLS (TLS-läget `proxy`) behövs inget här.
