# Härdning: speaches (tal→text). Webbgränssnittet (gradio) används inte – FormA(I) anropar bara
# /v1/audio/transcriptions – så det stängs av och tas bort tillsammans med pillow, som bara
# gradio behövde. Övriga paket med kända sårbarheter uppgraderas. uv:s paketcache tas bort sist:
# den innehåller bara gamla versioner, och den körande miljön är hårdlänkad, inte symlänkad.
#
# LÅSTA VERSIONER + pyOpenSSL (2026-11-21, LOGG #165): första versionen körde `-U` utan
# pyopenssl. uv höjde då cryptography till 50 trots att pyOpenSSL 25.0.0 kräver <45, och
# speaches startade INTE (aiortc importerar OpenSSL: "module 'lib' has no attribute
# 'GEN_EMAIL'"). Upptäckt i provet före driftsättning. pyOpenSSL 26.4.0 kräver
# cryptography>=49,<51. python-multipart 0.0.32 (juni 2026) åtgärdar CVE-2026-24486/42561/53539.
# Importkontrollen sist gör att en trasig kombination stoppar bygget i stället för tjänsten.
#
# h11 + starlette (2026-11-22, LOGG #180): h11 0.14 hade CVE-2025-43859 (kritisk, request
# smuggling) och starlette 0.41.3 CVE-2025-54121/-62727. h11 0.16 kräver httpcore 1.0.9;
# starlette 0.49 kräver fastapi 0.121 (minsta steget – en fri uppgradering gav fastapi 0.165
# och starlette 1.x, för stort hopp). protobuf 5.29.6 i samma minor (CVE-2025-4565).
# Kvar: lxml och orjson.
FROM ghcr.io/speaches-ai/speaches:latest-cpu@sha256:21e3df06d842fb7802ab470dd77c25f0e8c0d22950e8d8c6ae886e851af53ef8
USER root
ENV ENABLE_UI=false
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
 && apt-get clean && rm -rf /var/lib/apt/lists/* \
 && uv pip uninstall --python /home/ubuntu/speaches/.venv/bin/python gradio gradio-client pillow \
 && uv pip install --python /home/ubuntu/speaches/.venv/bin/python \
      anyio==4.16.0 brotli==1.2.1 certifi==2026.11.20 cryptography==50.0.2 dnspython==2.9.2 \
      fsspec==2026.9.0 python-multipart==0.0.32 urllib3==2.8.0 pyopenssl==26.4.0 \
      typing-extensions==4.16.0 \
      h11==0.16.0 httpcore==1.0.9 starlette==0.49.3 fastapi==0.121.3 annotated-doc==0.0.7 \
      protobuf==5.29.6 \
 && /home/ubuntu/speaches/.venv/bin/python -c "import OpenSSL.crypto, multipart, cryptography, aiortc, speaches.main" \
 && rm -rf /home/ubuntu/.cache/uv /root/.cache/uv
USER ubuntu
