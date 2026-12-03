#!/usr/bin/env bash
# Prov av serverfunktioner (fas 1, 2026-11-22) i en TILLFÄLLIG stack på servern.
#
# Allt heter fnprov-*: egna images, nät (alla internal), volymer och containrar, en fejkad
# policy och en egen formai-data med tom volym. Produktionens tjänster, nät och volymer rörs inte.
# Kör från en utpackad kopia av repot (inte /opt/formai):
#
#   scripts/prov_serverfunktioner.sh upp     # bygg images och starta stacken
#   scripts/prov_serverfunktioner.sh natprov # nätet: inget internet, inte värden, bara fn-gateway
#   scripts/prov_serverfunktioner.sh prov    # e2e och negativa prov (scripts/prov_serverfunktioner.py)
#   scripts/prov_serverfunktioner.sh ner     # ta bort allt (och brandväggsregeln)
#
# Brandväggsregeln för fnprov-fn sätts och tas bort med samma skript som för build-net
# (MARK=formai-fnprov), och kräver sudo. Lokalt (Docker Desktop): BRANDVAGG=0.
set -euo pipefail
P=fnprov
SRC="${SRC:-$(cd "$(dirname "$0")/.." && pwd)}"
MILJO=/tmp/fnprov.env

case "${1:-}" in
upp)
  for t in app-sandbox build-runner fn-gateway formai-data; do
    docker build -q -t "$P/$t" "$SRC/$t" >/dev/null
  done
  docker build -q -t "$P/vakt" "$SRC/docker-vakt" >/dev/null
  docker build -q -t forma-fnbox:prov "$SRC/build-runner/fnbox" >/dev/null
  for n in formai sock fn; do docker network create --internal "$P-$n" >/dev/null; done
  for v in buildwork projekt appdata; do docker volume create "$P-$v" >/dev/null; done
  (umask 077; {
    echo "TOKEN=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    echo "DATAKEY=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    echo "ADMIN=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    echo "SALT=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  } > "$MILJO")
  # shellcheck disable=SC1090
  . "$MILJO"
  HARD=(--cap-drop ALL --security-opt no-new-privileges)
  docker run -d --name "$P-vakt" --network "$P-sock" --network-alias docker-socket-proxy --read-only "${HARD[@]}" \
    -v /var/run/docker.sock:/var/run/docker.sock \
    -e BUILDWORK_VOLUME="$P-buildwork" -e BUILD_NET="$P-ingen" \
    -e FN_NET="$P-fn" -e FN_IMAGE=forma-fnbox:prov -e FN_GATEWAY=fn-gateway:8098 "$P/vakt" >/dev/null
  docker run -d --name "$P-runner" --network "$P-formai" --network-alias build-runner --user 10002:10002 "${HARD[@]}" \
    -e BUILD_RUNNER_TOKEN="$TOKEN" -e BUILDWORK_VOLUME="$P-buildwork" -e BUILDBOX_IMAGE=ingen -e BUILD_NET="$P-ingen" \
    -e FN_NET="$P-fn" -e FN_IMAGE=forma-fnbox:prov -e FN_GATEWAY=fn-gateway:8098 \
    -e DOCKER_HOST=tcp://docker-socket-proxy:2375 -e HOME=/tmp "$P/build-runner" >/dev/null
  docker network connect "$P-sock" "$P-runner"
  docker run -d --name "$P-gateway" --network "$P-fn" --network-alias fn-gateway --user 65534:65534 --read-only "${HARD[@]}" \
    "$P/fn-gateway" >/dev/null
  docker network connect "$P-formai" "$P-gateway"
  docker run -d --name "$P-data" --network "$P-formai" --network-alias formai-data "${HARD[@]}" \
    -e DATA_DIR=/data -e MASTER_KEY="$DATAKEY" -e REQUIRE_PROJECT_KEY=true -v "$P-appdata:/data" "$P/formai-data" >/dev/null
  docker run -d --name "$P-policy" --network "$P-formai" --network-alias policy "${HARD[@]}" \
    -v "$SRC/scripts/prov_serverfunktioner_policy.py:/p.py:ro" "$P/app-sandbox" python -u /p.py >/dev/null
  docker run -d --name "$P-app" --network "$P-formai" --network-alias app-sandbox "${HARD[@]}" \
    -e APPS_DIR=/apps -e FORMAI_DATA_URL=http://formai-data:8080 -e FORMAI_DATA_MASTER_KEY="$DATAKEY" -e MASTER_KEY="$ADMIN" \
    -e POLICY_URL=http://policy:8000 -e BUILD_RUNNER_URL=http://build-runner:8099 -e BUILD_RUNNER_TOKEN="$TOKEN" \
    -e BUILDWORK_DIR=/buildwork -e LLM_USER_SALT="$SALT" \
    -v "$P-projekt:/apps" -v "$P-buildwork:/buildwork" "$P/app-sandbox" >/dev/null
  [ "${BRANDVAGG:-1}" = 1 ] && sudo NAT="$P-fn" MARK=formai-fnprov "$SRC/scripts/byggnat_brandvagg.sh"
  sleep 4
  docker ps --filter "name=$P-" --format '{{.Names}} {{.Status}}'
  ;;
natprov)
  # En vanlig container på fnprov-fn (samma nät som funktionerna) försöker nå ut. Bara
  # fn-gateway ska svara. Deno-rättigheterna provas separat i prov (fetch nekas redan där).
  GW=$(docker network inspect "$P-fn" --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}')
  docker run --rm --network "$P-fn" --user 65534:65534 --read-only --cap-drop ALL "$P/fn-gateway" python -c "
import socket
def prova(namn, vard, port):
    try:
        socket.create_connection((vard, port), 3).close(); print('NÅDDE   ', namn)
    except Exception as e:
        print('nekad   ', namn, '-', type(e).__name__)
prova('internet 1.1.1.1:443', '1.1.1.1', 443)
prova('internet example.com:443 (DNS)', 'example.com', 443)
prova('värden $GW:22 (SSH)', '$GW', 22)
prova('värden $GW:80', '$GW', 80)
prova('app-sandbox:8090', 'app-sandbox', 8090)
prova('formai-data:8080', 'formai-data', 8080)
prova('build-runner:8099', 'build-runner', 8099)
prova('docker-socket-proxy:2375', 'docker-socket-proxy', 2375)
prova('fn-gateway:8098 (ska nås)', 'fn-gateway', 8098)
"
  ;;
prov)
  # shellcheck disable=SC1090
  . "$MILJO"
  docker cp "$SRC/scripts/prov_serverfunktioner.py" "$P-app:/tmp/prov.py"
  docker exec -e ADMIN="$ADMIN" "$P-app" python /tmp/prov.py
  echo "Kvarlämnade funktionscontainrar: $(docker ps -aq --filter name=forma-fn- | wc -l)"
  ;;
ner)
  docker rm -f "$P-app" "$P-policy" "$P-data" "$P-gateway" "$P-runner" "$P-vakt" >/dev/null 2>&1 || true
  docker ps -aq --filter name=forma-fn- | xargs -r docker rm -f >/dev/null
  for n in formai sock fn; do docker network rm "$P-$n" >/dev/null 2>&1 || true; done
  for v in buildwork projekt appdata; do docker volume rm "$P-$v" >/dev/null 2>&1 || true; done
  [ "${BRANDVAGG:-1}" = 1 ] && sudo BORT=1 MARK=formai-fnprov "$SRC/scripts/byggnat_brandvagg.sh"
  docker rmi "$P/app-sandbox" "$P/build-runner" "$P/fn-gateway" "$P/formai-data" "$P/vakt" forma-fnbox:prov >/dev/null 2>&1 || true
  rm -f "$MILJO"
  echo "fnprov borta"
  ;;
*)
  echo "användning: $0 upp|natprov|prov|ner" >&2
  exit 2
  ;;
esac
