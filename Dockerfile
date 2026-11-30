# AACP interactive demo.
#   docker build -t aacp .
#   docker run --rm -p 8000:8000 aacp        -> http://localhost:8000
# Hosting platforms set $PORT; the server reads it (see README, "Configuration").
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# dependencies first, so code edits do not invalidate this layer
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml README.md LICENSE ./
COPY aacp ./aacp
RUN pip install --no-deps .

# benchmark data the selector is trained on at start-up (a few hundred KB)
COPY data ./data
COPY reports/selection_results.csv ./reports/selection_results.csv

# unprivileged user; UID 1000 is what Hugging Face Spaces expects
RUN useradd --create-home --uid 1000 aacp && chown -R aacp /app
USER aacp

ENV AACP_HOST=0.0.0.0 \
    PORT=8000 \
    AACP_DATA=/app/data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=4)"

CMD ["aacp", "serve"]
