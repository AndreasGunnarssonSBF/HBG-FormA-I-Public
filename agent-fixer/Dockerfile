# AI-felfixare — självstående felanmälan + auto-fix bakom Cloudflare Access.
# git: agenten jobbar i git worktree. openssh-client: triggar EN forcerad host-sida-
# deploy-kommando över SSH (fas 4) — INGEN docker-socket/docker-cli i containern;
# se app/deploy.py + scripts/felfixare_deploy.sh för säkerhetsmodellen.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
# Debians säkerhetsrättelser (2026-11-23): python:3.12-slim har ingen nyare digest än den
# ovan, men Debian har rättat zlib1g (1:1.3.1-1+deb13u1), openssl och libc6 efter den.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates openssh-client \
 && rm -rf /var/lib/apt/lists/*
# /repo är ett bind-mount av hostens /opt/formai (ägs av host-användaren, ej containerns
# root) -> gits "dubious ownership"-skydd blockerar annars ALLA git-kommandon där. Detta är en
# medveten, avgränsad tillit (ENDAST /repo), inte ett globalt undantag.
RUN git config --system --add safe.directory /repo
# F-SAK-12 (2026-11-21, LOGG #139): ingen root. Kör som uid 1000 = värdens `ubuntu`, som
# äger /opt/formai. Då blir worktrees och git-objekt rätt ägda (root lämnade rotägda
# kataloger i .git/objects som en `git pull` som ubuntu kunde snubbla på). ssh kräver en
# passwd-post för sin uid ("No user exists for uid …"), därav useradd.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin felfixare
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
COPY app/ ./app/
EXPOSE 8080
# USER sist: pip måste installera som root i site-packages, annars hamnar uvicorn
# i ~/.local/bin utanför PATH (driften 2026-11-21: "uvicorn: executable file not found").
# En ny namngiven volym på /data ärver katalogens ägare från imagen. Utan raden blir den
# root-ägd och appen dör på PermissionError vid start (provinstallation 2026-12-04).
# En befintlig volym påverkas inte.
RUN mkdir -p /data && chown 1000:1000 /data
USER 1000:1000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
