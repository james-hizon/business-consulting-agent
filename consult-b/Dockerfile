FROM python:3.11-slim

# gcc/g++ needed by fastembed and some other native deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# uv for fast, reproducible installs
RUN pip install uv --no-cache-dir

# Install deps before copying source so this layer is cached on code-only changes
COPY pyproject.toml .
RUN uv pip install --system --no-cache -e .

# Copy source
COPY . .

# Railway injects PORT automatically; fall back to 8100 elsewhere
# Single worker — Railway scales by running more containers, not more workers
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-8100} --workers 1
