FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
# Debians säkerhetsrättelser (2026-11-23): python:3.12-slim har ingen nyare digest än den
# ovan, men Debian har rättat zlib1g (1:1.3.1-1+deb13u1), openssl och libc6 efter den.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# docker-cli = enbart Docker-KLIENTEN (pratar med HOST-daemonen via monterad socket, DooD).
# OBS: i Debian trixie ger 'docker.io' bara daemonen + docker-init, INTE 'docker'-binären —
# den ligger i paketet 'docker-cli'. CLI:t förhandlar API-version med daemon 28.5 → fungerar.
RUN apt-get update && apt-get install -y --no-install-recommends docker-cli ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && docker --version
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
COPY runner.py .
EXPOSE 8099
CMD ["uvicorn", "runner:app", "--host", "0.0.0.0", "--port", "8099"]
