FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
# Debians säkerhetsrättelser (2026-11-23): python:3.12-slim har ingen nyare digest än den
# ovan, men Debian har rättat zlib1g (1:1.3.1-1+deb13u1), openssl och libc6 efter den.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

# Xvfb   — en riktig (osynlig) skärm; Teams webbklient beter sig sämre headless.
# pulse  — null-sink, för servern har inget ljudkort att spela upp mötet i.
# ffmpeg — spelar in sinkens monitor i kompletta WAV-segment.
# fonts  — behövs för att rita bottens kamerabild (se assets/skapa_logo.sh).
RUN apt-get update && apt-get install -y --no-install-recommends \
      xvfb pulseaudio pulseaudio-utils ffmpeg ca-certificates fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

# Webbläsaren hamnar utanför /root så att den oprivilegierade användaren når den.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN playwright install --with-deps chromium && chmod -R a+rX /ms-playwright

COPY app ./app
COPY assets ./assets
COPY start.sh ./start.sh

# Bottens kamerabild, byggd en gång vid image-bygget. Utan den sänder Chromiums
# attrappkamera sin gröna testbild med en roterande cirkel rakt in i mötet.
RUN sh ./assets/skapa_logo.sh /app/assets/lyssna.y4m

RUN chmod +x start.sh \
    && useradd -m -u 1000 bot \
    && mkdir -p /data \
    && chown -R bot:bot /data /app

# Boten kör aldrig som root: den öppnar en webbläsare mot internet, och det är
# precis den sortens process som ska ha minst möjliga rättigheter.
USER bot
ENV HOME=/home/bot DISPLAY=:99 LYSSNA_DATA=/data
EXPOSE 8100
CMD ["./start.sh"]
