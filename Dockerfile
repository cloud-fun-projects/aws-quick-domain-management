# syntax=docker/dockerfile:1
#
# Aftermarket Quick MCP Server — container image.
#
# AgentCore Runtime container contract (see design.md "Hosting Decision"):
#   - ARM64 / Graviton-compatible image (AgentCore Runtime requires ARM64).
#   - Listens on 0.0.0.0:8000.
#   - Serves POST /mcp (stateless streamable HTTP).
#   - Runs `python -m aftermarket_mcp`, which already defaults to the contract
#     (host/port/path overridable via MCP_HOST / MCP_PORT / MCP_PATH).
#
# No secrets or AWS credentials are baked in. AFTERMARKET_SECRET_ID and region
# come from the runtime environment (AgentCore EnvironmentVariables); AWS
# credentials come from the execution role.
#
# Build (ARM64, required for AgentCore Runtime):
#   docker buildx build --platform linux/arm64 -t aftermarket-mcp:local --load .
#
# Run locally (needs AWS creds + AFTERMARKET_SECRET_ID for live tool calls;
# tools/list works without them):
#   docker run --rm -p 8000:8000 \
#     -e AFTERMARKET_SECRET_ID=<secret-arn-or-name> \
#     -e AWS_REGION=<region> \
#     aftermarket-mcp:local
#
# ---- Stage 1: builder — install the app + deps into an isolated venv --------
FROM --platform=$TARGETPLATFORM python:3.12-slim AS builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Create an isolated virtual environment; carry it to the final stage.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy only what the build needs. pyproject.toml declares `readme = "README.md"`,
# so README.md must be present in the build context for `pip install .` to succeed.
COPY pyproject.toml README.md ./
COPY src ./src

# Non-editable install of the app and its runtime dependencies into the venv.
RUN pip install .

# ---- Stage 2: runtime — slim image with just the venv ----------------------
FROM --platform=$TARGETPLATFORM python:3.12-slim AS runtime

# Stream logs straight to stdout/stderr for CloudWatch; no .pyc clutter.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# Unprivileged user (containers/AgentCore best practice: never run as root).
RUN groupadd --system app && useradd --system --gid app --no-create-home app

# Bring over the fully built virtual environment from the builder stage.
COPY --from=builder /opt/venv /opt/venv

USER app

# AgentCore Runtime contract: listen on 0.0.0.0:8000, serve POST /mcp.
EXPOSE 8000

# Defaults already match the AgentCore contract (0.0.0.0:8000, /mcp); the
# MCP_HOST / MCP_PORT / MCP_PATH env vars remain overridable at runtime.
CMD ["python", "-m", "aftermarket_mcp"]
