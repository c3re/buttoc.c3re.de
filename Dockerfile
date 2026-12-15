FROM python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends libcairo2 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
# Hate-Symbol-Modell (lokal, onnxruntime); fehlt es, läuft die App ohne Prüfung
COPY models ./models
RUN useradd --system --uid 10001 --no-create-home buttoc \
 && mkdir -p /data && chown buttoc /data
USER buttoc

# /data: Aufträge (SQLite + PNG) und kurzlebige Arbeitskopien – als Volume einbinden
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data \
    ORT_DISABLE_TELEMETRY=1
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# --proxy-headers: echte Client-IP von Traefik (X-Forwarded-For) fürs Rate-Limit.
# Traefik verwirft X-Forwarded-* von außen (forwardedHeaders.insecure nicht gesetzt), Port 8000 nur im traefik_proxy-Netz.
# --no-access-log: keine Client-IPs im Log, das App-Log nennt nur Dateinamen und Größen.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--no-access-log"]
