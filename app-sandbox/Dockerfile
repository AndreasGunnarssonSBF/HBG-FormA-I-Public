FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
# Debians säkerhetsrättelser (2026-11-23): python:3.12-slim har ingen nyare digest än den
# ovan, men Debian har rättat zlib1g (1:1.3.1-1+deb13u1), openssl och libc6 efter den.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# Språkkollen (sprakkoll.py, 2026-12-11): svensk och engelsk Hunspell-ordlista, lokalt – appars text
# lämnar aldrig servern.
RUN apt-get update && apt-get install -y --no-install-recommends hunspell-sv hunspell-en-us \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# Ingen Node/npm (T-2, 2026-11-23): bygget, rök-testet och `npm audit` körs i byggboxen
# (build-runner, F-40), och förkontrollen frågar npm-registrets HTTP-API (npmregistry.py).
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
COPY app ./app
# e2e-sviten (kors i containern: `python -m tests.e2e_publish`). Tas med i imagen
# sa den kan koras utan manuell `docker cp` efter varje ombygge.
COPY tests ./tests
EXPOSE 8090
# /buildwork måste finnas + ägas av appuser i imagen så den NAMED volymen ärver
# appuser-ägande vid första mount (annars root:root → non-root kan ej skriva). F-40 Fynd #1.
RUN useradd -m appuser && mkdir -p /apps /buildwork && chown -R appuser /apps /buildwork
USER appuser
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090"]
