FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e .

COPY src/ ./src/
COPY alembic/ ./alembic/
COPY alembic.ini ./

RUN mcpfilter config init --output /app/mcpfilter.toml || true

RUN python -c "from sentence_transformers import CrossEncoder, SentenceTransformer; CrossEncoder('cross-encoder/ms-marco-MiniLM-L-12-v2'); SentenceTransformer('all-MiniLM-L6-v2')"

EXPOSE 3000 3002

ENTRYPOINT ["mcpfilter"]
CMD ["serve"]