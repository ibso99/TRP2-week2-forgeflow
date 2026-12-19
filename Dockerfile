FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 PORT=8000 SIMHOURS_WORKDIR=/data
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY src/ src/
RUN python -m pip install --no-cache-dir -c constraints.txt . \
    && useradd --create-home --uid 10001 forgeflow \
    && install -d -o forgeflow -g forgeflow /data
USER forgeflow
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/healthz', timeout=2).close()"
CMD ["forgeflow"]
