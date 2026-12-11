FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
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
