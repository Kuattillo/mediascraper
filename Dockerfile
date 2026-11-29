FROM python:3.12-slim

LABEL org.opencontainers.image.title="Mediascraper" \
      org.opencontainers.image.description="Scraper y organizador de bibliotecas multimedia para Plex y Jellyfin" \
      org.opencontainers.image.source="https://github.com/Kuattillo/mediascraper" \
      org.opencontainers.image.url="https://github.com/Kuattillo/mediascraper" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="Kuatto"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MC_DATA=/data

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg tzdata ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
RUN mkdir -p /data

EXPOSE 8890
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8890", "--no-access-log"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8890/api/health', timeout=3).status==200 else 1)"
