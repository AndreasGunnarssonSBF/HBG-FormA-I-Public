# T-1 (2026-11-23): Node 22. node 20 är EOL sedan april 2026 och får inga nya images.
# Samma digest som forma-ui:s byggsteg. `apt-get upgrade` tar in Debians säkerhetsrättelser
# som kommit efter att basen byggdes (perl-base, libgnutls30, tar m.fl., rapport 13).
FROM node:22-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee
# Förbakad, vettad verktygskedja + Playwright/Chromium för rök-test. Verktygen bakas in
# så att app-bygget kan köras med --ignore-scripts utan att vite/esbuild saknar binärer.
RUN apt-get update && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Toolchain (vite/esbuild/playwright) — nås av app-bygget via NODE_PATH.
# Låst 2026-11-21 (F-SAK-13): package-lock.json är den som låg i buildbox-imagen i drift.
# npm ci installerar exakt den och misslyckas om package.json och lockfilen gått isär.
COPY toolchain/package.json toolchain/package-lock.json /opt/toolchain/
RUN cd /opt/toolchain && npm ci --no-audit --no-fund
ENV NODE_PATH=/opt/toolchain/node_modules
ENV PATH=/opt/toolchain/node_modules/.bin:$PATH

# Chromium läggs i en VÄRLDSLÄSBAR sökväg (ej /root/.cache) så non-root-körningen hittar
# den, och chmod a+rX så alla uid kan exekvera. Se Plan_F40 Fynd #3.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN cd /opt/toolchain \
 && PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers npx --yes playwright install --with-deps chromium \
 && chmod -R a+rX /opt/pw-browsers /opt/toolchain

COPY build.sh /usr/local/bin/build.sh
COPY smoke.mjs laga_package_json.mjs ai_studio.mjs plattformar.mjs /opt/toolchain/
RUN chmod +x /usr/local/bin/build.sh && chmod a+r /opt/toolchain/smoke.mjs /opt/toolchain/laga_package_json.mjs /opt/toolchain/ai_studio.mjs /opt/toolchain/plattformar.mjs
# Ingen tvingande USER här: runnern kör alltid med --user <uid>:<uid> (matchar app-sandbox,
# default 1000). Toolchain + browsers är världsläsbara → körs av valfritt non-root-uid.
