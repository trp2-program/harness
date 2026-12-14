FROM --platform=linux/amd64 python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY harness ./harness
COPY runtime ./runtime
COPY standin ./standin
RUN uv sync --frozen --no-dev
ENV PORT=8080 HARNESS_STATE_DIR=/data/state HARNESS_WORKDIR=/data/work PATH="/app/.venv/bin:$PATH"
VOLUME /data
EXPOSE 8080
ENTRYPOINT ["python", "-m", "harness"]
