#!/usr/bin/env bash
# Driftsätt FormA(I)-tjänster med compose-filerna i RÄTT ordning, och kontrollera efteråt att
# Traefik-etiketterna på containrarna är de som compose-filerna säger.
#
#   bash scripts/deploy.sh forma-ui                  # pull, bygg, up -d --no-deps, kontroll
#   bash scripts/deploy.sh forma-ui policy training  # flera tjänster
#   bash scripts/deploy.sh --torr forma-ui           # visa kommandona, kör ingenting
#   bash scripts/deploy.sh --kontrollera forma-ui    # bara jämförelsen (efter en manuell up)
#
# Varför skriptet finns (LOGG #222, 2026-12-03): label-listor i compose ERSÄTTS av den sista
# filen som definierar dem. Kördes sso-overlayen före cutover-filen blev forma-ui-prod:s
# middleware-kedja bara `strip-identity@docker`, och forma.<domän> var öppen utan inloggning
# i 38 sekunder. Därför står ordningen här, på ett ställe, med deploy/sso/compose.sso.yml SIST.
# (Fas 4 i paketeringen planerar en compose.yaml med include:. Tills dess är skriptet skyddet.)
#
# Efter `up` läses varje omstartad tjänsts traefik.*-etiketter från containern och jämförs med
# `docker compose … config` (där $ skrivs som $$). forma-ui-prod:s middlewares jämförs alltid.
# Avviker något stannar skriptet med en tydlig slutkod. INGEN automatisk återställning: felet
# ska synas och en människa ska bestämma.
#
# Slutkoder:
#   0  allt stämmer
#   2  fel anrop (okänd flagga, ingen tjänst, compose-fil saknas)
#   3  git pull --ff-only misslyckades
#   4  bygget misslyckades (inget har startats om)
#   5  up misslyckades
#   6  kunde inte läsa config eller containrarna (ingen container, docker svarar inte)
#  10  forma-ui-prod:s middleware-kedja avviker – forma kan vara ÖPPEN UTAN INLOGGNING
#  11  andra traefik.*-etiketter avviker
#
# Miljö: FORMAI_KATALOG (standard /opt/formai). Kräver bash, git, docker compose v2, python3.
set -euo pipefail

KATALOG="${FORMAI_KATALOG:-/opt/formai}"

# Ordningen är poängen. sso-filen SIST – dess label-lista för forma-ui ska vinna.
COMPOSE_FILER=(
  docker-compose.yml
  deploy/skapa/compose.skapa.yml
  deploy/cutover/compose.forma-ui.yml
  deploy/felfixare/compose.felfixare.yml
  deploy/lyssna/compose.lyssna.yml
  deploy/sso/compose.sso.yml
)
VAKTAD_TJANST=forma-ui
VAKTAD_NYCKEL=traefik.http.routers.forma-ui-prod.middlewares

E_ANROP=2 E_GIT=3 E_BYGGE=4 E_UP=5

anvandning() {
  sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//' >&2
  exit "$E_ANROP"
}

# Felfixarens root-ägda kopior (LOGG #225/#226). Felfixaren driftsätter via
# /usr/local/sbin/felfixare-deploy (forcerat SSH-kommando), som kör det här skriptet via
# /usr/local/sbin/formai-deploy – aldrig ur repot, som felfixar-containern kan skriva i – och
# vägrar (exit 4) om kopian skiljer sig från main. Den som driftsätter för hand håller kopiorna i
# takt här, direkt efter pullen, så att en ändring i skripten aldrig stoppar felfixaren och ingen
# behöver komma ihåg att installera om. Bara kopior som redan finns (en server utan felfixare rörs
# inte), och bara när filen i arbetskopian är exakt den committade. Felfixarens egen väg
# (FORMAI_DEPLOY_DRAGIT satt utifrån) kommer aldrig hit, så containern påverkar inte kopiorna.
FELFIXARKOPIOR=(
  "scripts/deploy.sh=${FORMAI_FELFIXARKOPIA:-/usr/local/sbin/formai-deploy}"
  "agent-fixer/scripts/felfixare_deploy.sh=${FORMAI_FELFIXARKOPIA_SSH:-/usr/local/sbin/felfixare-deploy}"
)
installera_felfixarkopior() {
  local par kalla kopia
  for par in "${FELFIXARKOPIOR[@]}"; do
    kalla="${par%%=*}" kopia="${par#*=}"
    if [ "$torr" = 1 ]; then
      echo "# om $kopia finns och skiljer sig: sudo -n install -o root -g root -m 755 $kalla $kopia"
      continue
    fi
    [ -e "$kopia" ] && [ -f "$KATALOG/$kalla" ] || continue
    cmp -s "$KATALOG/$kalla" "$kopia" && continue
    if ! git diff --quiet HEAD -- "$kalla"; then
      echo "VARNING: $kalla har lokala ändringar – felfixarens kopia $kopia installeras inte om." >&2
      continue
    fi
    if sudo -n install -o root -g root -m 755 "$KATALOG/$kalla" "$kopia"; then
      echo "Felfixarens kopia $kopia installerad om ($kalla ändrades i main)."
    else
      echo "VARNING: kunde inte installera om $kopia. Felfixarens driftsättningar kan bli röda tills:" >&2
      echo "  sudo install -o root -g root -m 755 $KATALOG/$kalla $kopia" >&2
    fi
  done
}

main() {
  local torr=0 bara_kontroll=0
  local tjanster=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --torr) torr=1 ;;
      --kontrollera) bara_kontroll=1 ;;
      -h|--help) anvandning ;;
      -*) echo "FEL: okänd flagga $1" >&2; anvandning ;;
      *) tjanster+=("$1") ;;
    esac
    shift
  done
  [ ${#tjanster[@]} -gt 0 ] || { echo "FEL: ange minst en tjänst." >&2; anvandning; }

  local f_arg=()
  local f
  for f in "${COMPOSE_FILER[@]}"; do f_arg+=(-f "$f"); done

  # Visar (och i skarpt läge kör) ett kommando. Torrkörningen skriver exakt det som skulle köras.
  kor() {
    echo "+ $(printf '%q ' "$@" | sed 's/ $//')"
    [ "$torr" = 1 ] || "$@"
  }

  if [ "$torr" = 1 ]; then
    echo "# TORRKÖRNING – ingenting körs. Katalog: $KATALOG"
  else
    cd "$KATALOG" || { echo "FEL: katalogen $KATALOG finns inte." >&2; exit "$E_ANROP"; }
  fi

  if [ "$bara_kontroll" = 0 ]; then
    # 1. Hämta. Sedan körs skriptets NYA version (exec), så att ändringar i ordningen gäller direkt
    #    och bash aldrig läser vidare i en fil som pull just skrivit om.
    if [ -z "${FORMAI_DEPLOY_DRAGIT:-}" ]; then
      kor git pull --ff-only || { echo "FEL: git pull --ff-only misslyckades – inget har byggts eller startats om." >&2; exit "$E_GIT"; }
      installera_felfixarkopior
      if [ "$torr" = 0 ] && [ -f "$KATALOG/scripts/deploy.sh" ]; then
        export FORMAI_DEPLOY_DRAGIT=1
        exec bash "$KATALOG/scripts/deploy.sh" "${tjanster[@]}"
      fi
    fi

    if [ "$torr" = 0 ]; then
      for f in "${COMPOSE_FILER[@]}"; do
        [ -f "$f" ] || { echo "FEL: compose-filen $f saknas i $KATALOG." >&2; exit "$E_ANROP"; }
      done
    fi

    # 2. Bygg först, så att ett trasigt bygge inte lämnar något halvt omstartat.
    kor docker compose "${f_arg[@]}" build "${tjanster[@]}" \
      || { echo "FEL: bygget misslyckades – inget har startats om." >&2; exit "$E_BYGGE"; }
    kor docker compose "${f_arg[@]}" up -d --no-deps "${tjanster[@]}" \
      || { echo "FEL: up misslyckades. Kontrollera läget: docker compose ps" >&2; exit "$E_UP"; }
  fi

  # 3–4. Jämför containrarnas traefik.*-etiketter med config.
  if [ "$torr" = 1 ]; then
    echo "# kontroll (läser bara):"
    echo "+ $(printf '%q ' docker compose "${f_arg[@]}" config --format json | sed 's/ $//')"
    local t
    for t in "$VAKTAD_TJANST" "${tjanster[@]}"; do
      echo "+ $(printf '%q ' docker compose "${f_arg[@]}" ps -q "$t" | sed 's/ $//')   # + docker inspect <id>"
    done
    echo "# jämför $VAKTAD_NYCKEL på $VAKTAD_TJANST och alla traefik.*-etiketter på: ${tjanster[*]}"
    return 0
  fi
  python3 - "${f_arg[@]}" -- "$VAKTAD_TJANST" "$VAKTAD_NYCKEL" "${tjanster[@]}" <<'PY'
import json, re, subprocess, sys

E_LASA, E_MIDDLEWARES, E_ETIKETTER = 6, 10, 11
args = sys.argv[1:]
sep = args.index("--")
dc = ["docker", "compose", *args[:sep]]
vaktad_tjanst, vaktad_nyckel, *tjanster = args[sep + 1:]
HEMLIG = re.compile(r"auth\.users|usersfile|password|secret|token", re.I)


def kor(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        visat = " ".join(c for c in cmd if not c.endswith(".yml") and c != "-f")
        sys.stderr.write(f"FEL: `{visat}` gav slutkod {r.returncode}: {r.stderr.strip()[-600:]}\n")
        sys.exit(E_LASA)
    return r.stdout


def visa(nyckel, varde):
    if varde is None:
        return "(saknas)"
    return "(dolt)" if HEMLIG.search(nyckel) else varde


# config skriver $ som $$ (för att kunna läsas in igen); containern har ett $.
cfg = json.loads(kor(dc + ["config", "--format", "json"]))


def onskat(tjanst):
    s = (cfg.get("services") or {}).get(tjanst)
    if s is None:
        sys.stderr.write(f"FEL: tjänsten {tjanst} finns inte i compose-filerna.\n")
        sys.exit(E_LASA)
    lab = s.get("labels") or {}
    if isinstance(lab, list):
        lab = dict(x.split("=", 1) if "=" in x else (x, "") for x in lab)
    return {k: str(v).replace("$$", "$") for k, v in lab.items() if k.startswith("traefik.")}


def faktiskt(tjanst):
    ids = kor(dc + ["ps", "-q", tjanst]).split()
    if not ids:
        sys.stderr.write(f"FEL: ingen körande container för {tjanst}.\n")
        sys.exit(E_LASA)
    ut = []
    for i in ids:
        info = json.loads(kor(["docker", "inspect", i]))[0]
        lab = (info.get("Config") or {}).get("Labels") or {}
        ut.append((info.get("Name", i).lstrip("/"), {k: v for k, v in lab.items() if k.startswith("traefik.")}))
    return ut


slutkod = 0

# forma-ui-prod:s middleware-kedja – alltid, oavsett vilka tjänster som startades om.
vill = onskat(vaktad_tjanst).get(vaktad_nyckel)
for namn, lab in faktiskt(vaktad_tjanst):
    har = lab.get(vaktad_nyckel)
    if vill is None or har != vill:
        print(f"""
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
STOPP: {vaktad_nyckel} på {namn} avviker från compose-filerna.
  i containern: {visa(vaktad_nyckel, har)}
  i config:     {visa(vaktad_nyckel, vill)}
forma kan vara ÖPPEN UTAN INLOGGNING. Ingen automatisk återställning görs.
Kontrollera omedelbart i webbläsaren (privat fönster) och kör om med rätt ordning:
  bash scripts/deploy.sh {vaktad_tjanst}
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
""", file=sys.stderr)
        slutkod = E_MIDDLEWARES
    else:
        print(f"OK   {namn}: {vaktad_nyckel}={har}")

# Alla traefik.*-etiketter på de tjänster som startades om.
for tjanst in dict.fromkeys(tjanster):
    vill_alla = onskat(tjanst)
    for namn, har_alla in faktiskt(tjanst):
        avvik = sorted(k for k in set(vill_alla) | set(har_alla) if vill_alla.get(k) != har_alla.get(k))
        if avvik:
            print(f"FEL  {namn}: {len(avvik)} traefik-etikett(er) avviker från config:", file=sys.stderr)
            for k in avvik:
                print(f"       {k}\n         container: {visa(k, har_alla.get(k))}\n         config:    {visa(k, vill_alla.get(k))}", file=sys.stderr)
            slutkod = slutkod or E_ETIKETTER
        else:
            print(f"OK   {namn}: {len(har_alla)} traefik-etiketter stämmer med config")

if slutkod:
    print(f"\nAVBRUTET med slutkod {slutkod}. Ingenting har återställts.", file=sys.stderr)
sys.exit(slutkod)
PY
}

main "$@"; exit $?
