FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
# Debians säkerhetsrättelser (2026-11-23): python:3.12-slim har ingen nyare digest än den
# ovan, men Debian har rättat zlib1g (1:1.3.1-1+deb13u1), openssl och libc6 efter den.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# docker-vakt (F-SAK-12): allowlist-proxy framför Docker-socketen för build-runner.
# Kör som root BARA för att kunna öppna /var/run/docker.sock (ägs av root:docker på värden);
# inga andra rättigheter: cap_drop ALL och no-new-privileges i compose.
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
WORKDIR /app
COPY vakt.py .
EXPOSE 2375
CMD ["python", "-u", "vakt.py"]
