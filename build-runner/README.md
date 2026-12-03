# build-runner – isolerat bygge av användarnas appar (F-40)

app-sandbox skickar ett bygge hit (`BUILD_RUNNER_TOKEN`). build-runner startar en slängbar `buildbox`-container via `docker-socket-proxy` och returnerar loggen och utfallet. Den bygger med `npm ci` och `vite build` på apparnas källkod.

*README skriven 2026-11-21 i kodgenomgången. Bakgrund finns i `arkiv/Plan_F40_isolerat_serverbygge.md` och minnet `project_f40_buildbox`.*

## Isoleringen (`runner.py`)
buildbox körs med:
- `--network $BUILD_NET` (build-net, ingen väg till plattformens tjänster)
- `--user $BUILD_UID` och `--read-only` med `tmpfs /tmp`
- `--cap-drop ALL`, `--security-opt no-new-privileges` och `--pids-limit 512`
- `--memory`/`--memory-swap $BUILD_MEM` och `--cpus $BUILD_CPUS`
- **inga plattformshemligheter i miljön**

Byggkatalogen är volymen `$BUILDWORK_VOLUME`, och tredjepartsbiblioteken monteras som `VENDOR_HOST_DIR` (ro).

## Känd risk (kodgenomgången, F-SAK-12)
`docker-socket-proxy` tillåter `CONTAINERS`, `IMAGES`, `NETWORKS` och `POST`. Den som tar över build-runner kan därför skapa en privilegierad container och bli root på värden. Proxyn kan inte neka `Privileged` eller `Binds`. Ett starkare skydd kräver en egen allowlist-proxy, se `GENOMGANG/08_atgardsplan.md`. **Exponera aldrig build-runner** utanför `formai-net` och `socket-net`.

## Konfiguration
`BUILDBOX_IMAGE`, `BUILDWORK_VOLUME`, `BUILD_CPUS`, `BUILD_MEM`, `BUILD_NET`, `BUILD_RUNNER_TOKEN`, `BUILD_TIMEOUT_SEC`, `BUILD_UID`, `DOCKER_HOST` (= socket-proxyn) och `VENDOR_HOST_DIR`.

## Tester
Det finns inga tester. Kedjan provas med `app-sandbox/tests/e2e_byggko.py` mot driften. Ett enhetstest för `run_cmd`-listan, som bevisar att flaggorna ovan alltid är med, vore värdefullt.
