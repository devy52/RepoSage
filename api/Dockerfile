FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN pip install --upgrade pip && pip install \
    "fastapi>=0.115.0" \
    "uvicorn[standard]>=0.32.0" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.5.0" \
    "sqlalchemy>=2.0.35" \
    "psycopg[binary,pool]>=3.2.0" \
    "pgvector>=0.3.5" \
    "httpx>=0.27.2" \
    "pyyaml>=6.0.2" \
    "rank-bm25>=0.2.2" \
    "langfuse>=2.50.0"

COPY api ./api
COPY agent ./agent
COPY retrieval ./retrieval
COPY router ./router
COPY security ./security
COPY db ./db
COPY ingest ./ingest
COPY configs ./configs
COPY evals/reports ./evals/reports

RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
