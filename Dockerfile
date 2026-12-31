# Container image for the CommerceEngine staff app (app.py).
# The SafeOTC web platform has its own image: deploy/Dockerfile.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GRADIO_SERVER_NAME=0.0.0.0 \
    GRADIO_SERVER_PORT=7860

# ffmpeg is needed by faster-whisper / soundfile for non-WAV inputs.
# build-essential is occasionally required by ctranslate2 wheels on slim images.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        ffmpeg \
        build-essential \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install dependencies first so the layer caches across source-only changes.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application source.
COPY app.py ./
COPY src/ ./src/
COPY agents/ ./agents/
COPY evals/ ./evals/
COPY data/samples/ ./data/samples/
COPY data/brand/ ./data/brand/
COPY data/catalog/ ./data/catalog/
COPY data/safety/ ./data/safety/
COPY data/supplements/ ./data/supplements/
COPY data/voice/ ./data/voice/

# Run as a non-root user.
RUN useradd --create-home --uid 1000 appuser \
 && mkdir -p /app/data \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 7860

# Single-process Gradio app. It binds to 0.0.0.0:7860 because GRADIO_SERVER_NAME is set above.
CMD ["python", "app.py"]
