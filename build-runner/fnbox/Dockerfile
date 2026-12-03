# fnbox – runtime för serverfunktioner per app (2026-11-22, app-sandbox/app/serverfn.py).
# Byggs separat, som buildbox:  docker build -t forma-fnbox:local ./build-runner/fnbox
#
# Deno 2.9.8 distroless (inget skal, ingen pakethanterare), låst på digest. Allt som avgör vad
# funktionen får göra står i docker-vaktens mall (docker-vakt/vakt.py, mall_fn): nätet fn-net,
# --allow-net bara till fn-gateway, read-only, inga capabilities, 128 MB. Imagen har ingen
# kod av sin egen; jobbkatalogen (main.js, plattformsdelen och appens server/-filer) monteras
# read-only för varje körning.
FROM denoland/deno:distroless-2.9.8@sha256:88882a0c54683c0953cdc26684e02111aa93c1f66e8c489900281ae4a3f5c8ad
ENV DENO_DIR=/tmp/deno DENO_NO_UPDATE_CHECK=1 NO_COLOR=1
USER 1000:1000
ENTRYPOINT ["/bin/deno"]
