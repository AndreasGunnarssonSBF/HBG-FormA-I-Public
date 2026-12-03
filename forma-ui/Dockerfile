# =============================================================================
#  FormA(I) eget GUI (forma-ui) — statiskt SPA, byggs och serveras via nginx.
#  Spår B (av-bolta). Exempelbys profil. Bygg om: docker compose build forma-ui
# =============================================================================

# ---- build stage ----
FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee AS build
WORKDIR /app
ENV CI=true
# Lockfilen MÅSTE med. Tidigare kopierades bara package.json och bygget körde
# `npm install`, som ignorerar lockfilen och löser om alla beroenden vid varje
# ombyggnad. Två ombyggnader samma vecka kunde alltså ge olika kod i drift, och
# frågan "vilken version kör vi?" hade inget svar. Samma klass av problem som de
# opinnade Python-beroendena — se GENOMLYSNING_kod_2026-09-08.md, fynd #5.
# `npm ci` installerar exakt det lockfilen säger och misslyckar om de gått isär.
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# ---- production stage (statisk fil-server) ----
FROM nginx:1.29.8-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de AS prod
# Säkerhetsuppdateringar av Alpine-paketen (curl, expat, openssl …) ovanpå nginx-imagen.
RUN apk upgrade --no-cache
COPY --from=build /app/dist /usr/share/nginx/html
# Mall: nginx-entrypoint kör envsubst (${ADMIN_KEY}) -> /etc/nginx/conf.d/default.conf vid start.
COPY nginx.conf /etc/nginx/templates/default.conf.template
EXPOSE 80
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD wget -qO- http://127.0.0.1/ >/dev/null 2>&1 || exit 1
