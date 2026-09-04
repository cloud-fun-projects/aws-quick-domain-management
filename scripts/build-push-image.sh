#!/usr/bin/env bash
#
# build-push-image.sh — build the ARM64 MCP server image and push it to ECR,
# then print the resulting ImageUri for the runtime deploy.
#
# This is step 2 of the Milestone 1 deploy sequence:
#     deploy-ecr.sh (prints RepositoryUri)  ->  build-push-image.sh  ->  runtime deploy (uses ImageUri)
#
# The image is built for linux/arm64 — AgentCore Runtime requires ARM64/Graviton
# images. It is pushed directly with `docker buildx build --push`.
#
# --------------------------------------------------------------------------- #
# CREDENTIALS
#   This script does NOT embed, prompt for, or manage AWS credentials. It relies
#   on the ambient AWS CLI credential chain (environment variables, a named
#   profile, or an active SSO session). If AWS_PROFILE is set it is honoured
#   automatically by the aws CLI. The ECR registry password from
#   `aws ecr get-login-password` is piped straight into `docker login` and is
#   never printed.
#
# USAGE
#   ./scripts/build-push-image.sh --repository-uri <uri> [options]
#
# OPTIONS (env-var equivalents in parentheses)
#   --repository-uri URI  ECR repo URI from deploy-ecr.sh    (REPOSITORY_URI)  REQUIRED
#   --image-tag TAG       image tag                          (IMAGE_TAG)
#                         default: short git sha if available, else "latest"
#   --region REGION       AWS region                         (REGION/AWS_REGION)
#                         default: `aws configure get region`
#   --context PATH        Docker build context / Dockerfile dir (CONTEXT)  default: .
#   -h, --help            show this help and exit
#
# EXAMPLES
#   # Using the RepositoryUri printed by deploy-ecr.sh:
#   ./scripts/build-push-image.sh \
#     --repository-uri 123456789012.dkr.ecr.eu-central-1.amazonaws.com/aftermarket-mcp-test \
#     --region eu-central-1
#
#   # Pin a specific tag, use a profile from the environment:
#   AWS_PROFILE=my-sso REPOSITORY_URI=... IMAGE_TAG=v1 ./scripts/build-push-image.sh
#
# The printed ImageUri (<repository-uri>:<tag>) is what the runtime stack's
# ImageUri parameter expects (spec Task 11.1).
# --------------------------------------------------------------------------- #

set -euo pipefail

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
err() { printf 'Error: %s\n' "$*" >&2; }
die() { err "$*"; exit 1; }
info() { printf '%s\n' "$*"; }

usage() {
  sed -n '2,/^set -euo pipefail/p' "$0" | sed '/^set -euo pipefail/d; s/^# \{0,1\}//'
}

# --------------------------------------------------------------------------- #
# Defaults (overridable via env vars, then CLI flags)
# --------------------------------------------------------------------------- #
REPOSITORY_URI="${REPOSITORY_URI:-}"
IMAGE_TAG="${IMAGE_TAG:-}"
REGION="${REGION:-${AWS_REGION:-}}"
CONTEXT="${CONTEXT:-.}"
PLATFORM="linux/arm64"   # AgentCore Runtime requirement — not configurable.

# --------------------------------------------------------------------------- #
# Parse CLI flags (override env-var defaults)
# --------------------------------------------------------------------------- #
while [[ $# -gt 0 ]]; do
  case "$1" in
    --repository-uri) REPOSITORY_URI="${2:-}"; shift 2 ;;
    --image-tag)      IMAGE_TAG="${2:-}"; shift 2 ;;
    --region)         REGION="${2:-}"; shift 2 ;;
    --context)        CONTEXT="${2:-}"; shift 2 ;;
    -h|--help)        usage; exit 0 ;;
    *)                die "Unknown argument: $1 (use --help)" ;;
  esac
done

# --------------------------------------------------------------------------- #
# Validate required inputs
# --------------------------------------------------------------------------- #
[[ -n "$REPOSITORY_URI" ]] || \
  die "REPOSITORY_URI is required. Pass --repository-uri or set REPOSITORY_URI (from deploy-ecr.sh output)."

# Derive a default tag: short git sha when inside a git repo, else "latest".
if [[ -z "$IMAGE_TAG" ]]; then
  if command -v git >/dev/null 2>&1 && git rev-parse --short HEAD >/dev/null 2>&1; then
    IMAGE_TAG="$(git rev-parse --short HEAD)"
  else
    IMAGE_TAG="latest"
  fi
fi

# Resolve region from flag/env, else the CLI's configured default.
if [[ -z "$REGION" ]]; then
  REGION="$(aws configure get region 2>/dev/null || true)"
fi
[[ -n "$REGION" ]] || die "AWS region not set. Pass --region, set REGION/AWS_REGION, or run 'aws configure'."

[[ -d "$CONTEXT" ]] || die "Build context directory not found: '${CONTEXT}'."
[[ -f "${CONTEXT%/}/Dockerfile" ]] || die "No Dockerfile in build context '${CONTEXT}'."

# Registry host = everything before the first '/' in the repository URI.
REGISTRY_HOST="${REPOSITORY_URI%%/*}"
[[ "$REGISTRY_HOST" != "$REPOSITORY_URI" ]] || \
  die "REPOSITORY_URI '${REPOSITORY_URI}' does not look like a registry/repo URI (missing '/')."

IMAGE_URI="${REPOSITORY_URI}:${IMAGE_TAG}"

# --------------------------------------------------------------------------- #
# Preflight: aws CLI + identity
# --------------------------------------------------------------------------- #
command -v aws >/dev/null 2>&1 || die "The 'aws' CLI is not installed or not on PATH."

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || true)"
[[ -n "$ACCOUNT_ID" && "$ACCOUNT_ID" != "None" ]] || \
  die "Unable to resolve AWS identity. Ensure credentials/SSO are active (e.g. 'aws sso login')."

# --------------------------------------------------------------------------- #
# Preflight: docker + buildx + daemon
# --------------------------------------------------------------------------- #
command -v docker >/dev/null 2>&1 || die "'docker' is not installed or not on PATH."
docker buildx version >/dev/null 2>&1 || \
  die "'docker buildx' is unavailable. Install/enable Buildx (bundled with Docker Desktop)."
docker info >/dev/null 2>&1 || \
  die "The Docker daemon is not reachable. Start Docker Desktop and retry."

info "==> AWS account   : ${ACCOUNT_ID}"
info "==> AWS region    : ${REGION}"
[[ -n "${AWS_PROFILE:-}" ]] && info "==> AWS profile   : ${AWS_PROFILE}"
info "==> Registry host : ${REGISTRY_HOST}"
info "==> Image URI     : ${IMAGE_URI}"
info "==> Platform      : ${PLATFORM}"
info "==> Build context : ${CONTEXT}"
info ""

# --------------------------------------------------------------------------- #
# Ensure a buildx builder exists (create one on demand if the default is absent).
# --------------------------------------------------------------------------- #
if ! docker buildx inspect >/dev/null 2>&1; then
  info "==> No active buildx builder found; creating one ..."
  docker buildx create --use >/dev/null || \
    die "Failed to create a buildx builder. Try manually: docker buildx create --use"
fi

# --------------------------------------------------------------------------- #
# ECR login (password piped via stdin; never echoed).
# --------------------------------------------------------------------------- #
info "==> Logging in to ECR registry '${REGISTRY_HOST}' ..."
aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "$REGISTRY_HOST"

# --------------------------------------------------------------------------- #
# Build (ARM64) and push directly with buildx.
# --------------------------------------------------------------------------- #
info "==> Building and pushing ${IMAGE_URI} (${PLATFORM}) ..."
docker buildx build \
  --platform "$PLATFORM" \
  --tag "$IMAGE_URI" \
  --push \
  "$CONTEXT"

# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
info ""
info "==> Image pushed successfully."
info "-------------------------------------------------------------------------"
info "ImageUri = ${IMAGE_URI}"
info "-------------------------------------------------------------------------"
info ""
info "Pass this to the runtime deploy as the ImageUri parameter (spec Task 11.1):"
info "  ImageUri=${IMAGE_URI}"

exit 0
