# Härdning: TEI med Debian-säkerhetsuppdateringar (se deploy/harda/README.md).
FROM ghcr.io/huggingface/text-embeddings-inference:cpu-latest@sha256:492506e6a76ce6d0fd834a49f69bee4134f5b37de06052519d358a3d5387434d
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
