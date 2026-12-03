# Traefiks dynamiska konfiguration (TLS-läget `egen`)

`install.sh` skriver `tls.yml` här: ert certifikat i `certifikat/` som Traefiks
standardcertifikat. Traefik bevakar katalogen (`--providers.file.watch=true`).

Egna tillägg (t.ex. `tls.options` med en snävare chiffersvit) läggs i en egen fil här.
`compose.tls.yml` i katalogen ovanför genereras ur bas-composens Traefik-kommando – ändra den inte
för hand.
