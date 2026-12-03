# Härdning: postgres 16 med Debian-uppdateringar. gosu (byter från root till postgres vid start)
# tas bort och containern körs direkt som postgres – samma resultat, ingen root, inget gosu.
FROM postgres:16.16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
 && apt-get clean && rm -rf /var/lib/apt/lists/* \
 && rm -f /usr/local/bin/gosu
USER postgres
