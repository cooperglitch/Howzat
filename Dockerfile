FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/app/.models HF_HOME=/tmp/hf \
    DB_PATH=/app/data/howzat.db RAW_DIR=/app/data/raw
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/app/.models')"

COPY . .
# Build the warehouse at image build time (downloads Cricsheet, ~3.3M deliveries) so the app
# starts instantly; the running app rebuilds it daily to pick up new matches.
RUN python -m howzat.ingest && rm -rf /app/data/raw

RUN useradd -m -u 1000 user && chown -R user /app
USER user

EXPOSE 7860
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:' + __import__('os').environ.get('PORT', '7860') + '/health')"
# Render/most hosts inject $PORT; default 7860 for local and HF Spaces.
CMD ["sh", "-c", "uvicorn howzat.api:app --host 0.0.0.0 --port ${PORT:-7860}"]
