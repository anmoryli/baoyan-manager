FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BYQ_OPS_INSTANCE=/data \
    BYQ_OPS_DB=/data/ops.db

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system --gid 10001 byqops \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin byqops \
    && mkdir -p /data \
    && chown -R byqops:byqops /data /app

COPY app ./app
COPY wsgi.py ./

USER byqops
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3); sys.exit(0 if r.status == 200 else 1)"]

# Access logs contain the request line only (method, path, status) – never bodies.
# The gunicorn control socket is disabled: the container has no writable $HOME.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--timeout", "60", "--no-control-socket", "--access-logfile", "-", "--error-logfile", "-", "wsgi:app"]
