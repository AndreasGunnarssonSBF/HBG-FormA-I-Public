FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
# Debians säkerhetsrättelser (som övriga Python-images sedan #38, 2026-11-23).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# fn-gateway (serverfunktioner, 2026-11-22): funktionernas enda väg ut från fn-net, och bara
# till app-sandbox /_fn/. Bara standardbiblioteket. Körs som nobody (user i compose),
# read-only och utan capabilities.
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY gateway.py .
EXPOSE 8098
CMD ["python", "-u", "gateway.py"]
