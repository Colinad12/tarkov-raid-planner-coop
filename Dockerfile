FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY coop/ coop/
RUN useradd --system --no-create-home coop
USER coop

EXPOSE 8780
HEALTHCHECK --interval=30s --timeout=4s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8780/healthz', timeout=3)"]

# --trust-proxy: the client address comes from the reverse proxy (X-Forwarded-For). Never publish this port directly
# with that flag, see docker-compose.yml and docker-compose.lan.yml.
CMD ["python", "-m", "coop", "--host", "0.0.0.0", "--port", "8780", "--trust-proxy"]
