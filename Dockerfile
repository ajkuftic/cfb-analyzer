# syntax=docker/dockerfile:1

FROM python:3.12-slim AS build
WORKDIR /app
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY pyproject.toml README.md* ./
COPY src ./src
RUN pip install --no-cache-dir .

FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.source="https://github.com/ajkuftic/cfb-analyzer" \
      org.opencontainers.image.description="MCP server for CollegeFootballData" \
      org.opencontainers.image.licenses="MIT"

# Non-root: the process needs no privileges beyond writing its cache volume.
RUN useradd --create-home --uid 10001 cfb
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    CFBD_CACHE_DIR=/data \
    CFB_MCP_HOST=0.0.0.0 \
    CFB_MCP_PORT=8756

RUN mkdir -p /data && chown cfb:cfb /data
VOLUME ["/data"]
USER cfb
EXPOSE 8756

# Polls the unauthenticated health route. It deliberately does not attempt an
# MCP handshake: that would require the bearer token here, and anything in
# HEALTHCHECK is visible in `docker inspect`.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8756/health', timeout=2).status==200 else 1)"

ENTRYPOINT ["python", "-m", "cfb_mcp"]
