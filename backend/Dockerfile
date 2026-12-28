# =============================================================================
# Technical Docs RAG Assistant — FastAPI Backend Container (Render Free Tier)
# =============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

# Create a non-root user for security best practice
RUN groupadd --gid 1000 appgroup && \
    useradd --uid 1000 --gid appgroup --create-home appuser

WORKDIR /app

# Install Python dependencies first for optimal Docker layer caching
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy only runtime source & saved evaluation metrics (never .env or .venv)
COPY --chown=appuser:appgroup app/ ./app/
COPY --chown=appuser:appgroup eval_results.json ./eval_results.json
COPY --chown=appuser:appgroup mcp_server.py ./mcp_server.py

USER appuser

EXPOSE 8000

# Lightweight container health check hitting FastAPI /api/health
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=4)" || exit 1

# Use exec so uvicorn receives SIGTERM directly for clean DB pool shutdown
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
