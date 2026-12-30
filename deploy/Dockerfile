# SafeOTC platform. Build from the project root:  docker build -f deploy/Dockerfile -t safeotc .
#   --build-arg CLOUD=aws|gcp|azure  adds that cloud's key and storage library
FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ARG CLOUD=none
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8000 SAFEOTC_DATA_DIR=/data
WORKDIR /app
COPY deploy/requirements*.txt deploy/
RUN pip install --no-cache-dir -r deploy/requirements.txt \
 && if [ "$CLOUD" != none ]; then pip install --no-cache-dir -r "deploy/requirements-$CLOUD.txt"; fi
COPY src/ src/
COPY agents/ agents/
COPY safeotc/ safeotc/
COPY evals/ evals/
COPY data/brand/ data/brand/
COPY data/catalog/ data/catalog/
COPY data/safety/ data/safety/
COPY data/supplements/ data/supplements/
COPY --from=web /web/build frontend/build
RUN useradd --uid 1000 app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["python", "-m", "safeotc.api"]
