FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
# Debians säkerhetsrättelser (2026-11-23): python:3.12-slim har ingen nyare digest än den
# ovan, men Debian har rättat zlib1g (1:1.3.1-1+deb13u1), openssl och libc6 efter den.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# npm-proxy (T-4, andra delen): byggens enda väg ut från build-net. Bara standardbiblioteket.
# Körs som nobody (user i compose), read-only och utan capabilities.
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY proxy.py .
EXPOSE 3128
CMD ["python", "-u", "proxy.py"]
