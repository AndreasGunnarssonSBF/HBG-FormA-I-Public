# Härdning: presidio (analyzer eller anonymizer, väljs med BASE) med Debian-uppdateringar och
# uppgraderade Python-paket med kända sårbarheter. Startkommandot (gunicorn) är oförändrat.
#
# SMALT MED FLIT (2026-11-21): första versionen uppgraderade även poetry, dulwich, filelock,
# virtualenv och msgpack (filelock 3→4, poetry 2.3→2.5 …). Då hängde analyzerns gunicorn-
# arbetare vid start (/health svarade aldrig på 2 min; leverantörens image var uppe på 4 s).
# Bara paketen nedan bar de fixbara sårbarheterna i runtime; byggverktygen rörs inte.
# Provat på servern: samma analyze/anonymize-svar som leverantörens image på svenska
# testtexter, trivy 11 kritiska/~127 höga → 0/21.
#
# LÅSTA VERSIONER (2026-11-21, efter LOGG #159): exakt de som provades och körs i drift
# (pip freeze i båda containrarna). typing_extensions följer med anyio 4.16. En ombyggnad
# utan cache ger då samma Python-paket. Debian-paketen (apt upgrade) är medvetet olåsta:
# de är säkerhetsuppdateringar i samma Debian-version; dödläget i #157 kom från Python-sidan.
# Höj en version här bara med samma prov: 20 starter på internt nät + jämförelse av svaren.
ARG BASE
FROM ${BASE}
USER root
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
 && apt-get clean && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir \
      certifi==2026.11.20 cryptography==50.0.2 urllib3==2.8.0 anyio==4.16.0 typing_extensions==4.16.0
USER 1001
