#!/usr/bin/env bash
#
# deploy-ecr.sh — deploy the ECR CloudFormation stack (Template A) idempotently
# and print the repository outputs (RepositoryUri, RepositoryArn).
#
# This is step 1 of the Milestone 1 deploy sequence:
#     deploy-ecr.sh  ->  build-push-image.sh (uses RepositoryUri)  ->  runtime deploy (uses ImageUri)
#
# It deploys infra/cloudformation/ecr.yaml, which contains only an
# AWS::ECR::Repository (scan-on-push + lifecycle policy). No IAM capability is
# needed for this ECR-only stack.
#
# --------------------------------------------------------------------------- #
# CREDENTIALS
#   This script does NOT embed, prompt for, or manage AWS credentials. It relies
#   entirely on the ambient AWS CLI credential chain (environment variables, a
#   named profile, or an active SSO session). If AWS_PROFILE is set in your
#   environment it is honoured automatically by the aws CLI.
#
# USAGE
#   ./scripts/deploy-ecr.sh [options]
#
# OPTIONS (all optional; env-var equivalents in parentheses)
#   --stack-name NAME     CloudFormation stack name        (STACK_NAME)
#                         default: aftermarket-mcp-ecr-<environment>
#   --environment ENV     test|prod                        (ENVIRONMENT)   default: test
#   --project-name NAME   project slug for the repo name   (PROJECT_NAME)  default: aftermarket-mcp
#   --region REGION       AWS region                       (REGION/AWS_REGION)
#                         default: `aws configure get region`
#   --template PATH       path to the ECR template         (TEMPLATE)
#                         default: infra/cloudformation/ecr.yaml
#   -h, --help            show this help and exit
#
# EXAMPLES
#   # Defaults (test env, region from `aws configure`):
#   ./scripts/deploy-ecr.sh
#
#   # Prod, explicit region, using a named profile from the environment:
#   AWS_PROFILE=my-sso ./scripts/deploy-ecr.sh --environment prod --region eu-central-1
#
#   # Custom stack name via env var:
#   STACK_NAME=my-ecr-stack ./scripts/deploy-ecr.sh
#
# The resulting ECR repository is named "<project-name>-<environment>"
# (e.g. aftermarket-mcp-test), matching ecr.yaml.
# --------------------------------------------------------------------------- #

set -euo pipefail

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
err() { printf 'Error: %s\n' "$*" >&2; }
die() { err "$*"; exit 1; }
info() { printf '%s\n' "$*"; }

usage() {
  # Print the top-of-file comment block (lines starting with '#') as help.
  sed -n '2,/^set -euo pipefail/p' "$0" | sed '/^set -euo pipefail/d; s/^# \{0,1\}//'
}

# --------------------------------------------------------------------------- #
# Defaults (overridable via env vars, then CLI flags)
# --------------------------------------------------------------------------- #
ENVIRONMENT="${ENVIRONMENT:-test}"
PROJECT_NAME="${PROJECT_NAME:-aftermarket-mcp}"
STACK_NAME="${STACK_NAME:-}"          # resolved after ENVIRONMENT is finalized
REGION="${REGION:-${AWS_REGION:-}}"
TEMPLATE="${TEMPLATE:-infra/cloudformation/ecr.yaml}"

# --------------------------------------------------------------------------- #
# Parse CLI flags (override env-var defaults)
# --------------------------------------------------------------------------- #
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stack-name)   STACK_NAME="${2:-}"; shift 2 ;;
    --environment)  ENVIRONMENT="${2:-}"; shift 2 ;;
    --project-name) PROJECT_NAME="${2:-}"; shift 2 ;;
    --region)       REGION="${2:-}"; shift 2 ;;
    --template)     TEMPLATE="${2:-}"; shift 2 ;;
    -h|--help)      usage; exit 0 ;;
    *)              die "Unknown argument: $1 (use --help)" ;;
  esac
done

# --------------------------------------------------------------------------- #
# Validate inputs
# --------------------------------------------------------------------------- #
case "$ENVIRONMENT" in
  test|prod) ;;
  *) die "ENVIRONMENT must be 'test' or 'prod' (got '${ENVIRONMENT}')." ;;
esac

# Default stack name derives from the environment once it's known.
STACK_NAME="${STACK_NAME:-aftermarket-mcp-ecr-${ENVIRONMENT}}"

# Resolve region from flag/env, else the CLI's configured default.
if [[ -z "$REGION" ]]; then
  REGION="$(aws configure get region 2>/dev/null || true)"
fi
[[ -n "$REGION" ]] || die "AWS region not set. Pass --region, set REGION/AWS_REGION, or run 'aws configure'."

# Template must exist (produced by Task 9.1).
[[ -f "$TEMPLATE" ]] || die "Template not found: '${TEMPLATE}'. Author the ECR template first (spec Task 9.1)."

# --------------------------------------------------------------------------- #
# Preflight: CLI present + caller identity
# --------------------------------------------------------------------------- #
command -v aws >/dev/null 2>&1 || die "The 'aws' CLI is not installed or not on PATH."

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || true)"
[[ -n "$ACCOUNT_ID" && "$ACCOUNT_ID" != "None" ]] || \
  die "Unable to resolve AWS identity. Ensure credentials/SSO are active (e.g. 'aws sso login')."

info "==> AWS account : ${ACCOUNT_ID}"
info "==> AWS region  : ${REGION}"
[[ -n "${AWS_PROFILE:-}" ]] && info "==> AWS profile : ${AWS_PROFILE}"
info "==> Stack name  : ${STACK_NAME}"
info "==> Environment : ${ENVIRONMENT}"
info "==> Project     : ${PROJECT_NAME}"
info "==> Template    : ${TEMPLATE}"
info ""

# --------------------------------------------------------------------------- #
# Validate the template
# --------------------------------------------------------------------------- #
info "==> Validating template ..."
aws cloudformation validate-template \
  --template-body "file://${TEMPLATE}" \
  --region "$REGION" >/dev/null
info "    Template is valid."

# --------------------------------------------------------------------------- #
# Deploy (idempotent create-or-update). No IAM capability needed for ECR-only.
# --------------------------------------------------------------------------- #
info "==> Deploying ECR stack '${STACK_NAME}' ..."
aws cloudformation deploy \
  --stack-name "$STACK_NAME" \
  --template-file "$TEMPLATE" \
  --parameter-overrides \
    "Environment=${ENVIRONMENT}" \
    "ProjectName=${PROJECT_NAME}" \
  --region "$REGION" \
  --tags \
    "Environment=${ENVIRONMENT}" \
    "Project=${PROJECT_NAME}"

# --------------------------------------------------------------------------- #
# Read and print outputs
# --------------------------------------------------------------------------- #
get_output() {
  aws cloudformation describe-stacks \
    --stack-name "$STACK_NAME" \
    --region "$REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" \
    --output text
}

REPOSITORY_URI="$(get_output RepositoryUri)"
REPOSITORY_ARN="$(get_output RepositoryArn)"

[[ -n "$REPOSITORY_URI" && "$REPOSITORY_URI" != "None" ]] || \
  die "Deploy succeeded but RepositoryUri output was empty. Check stack '${STACK_NAME}'."

info ""
info "==> ECR stack deployed successfully."
info "-------------------------------------------------------------------------"
info "RepositoryUri = ${REPOSITORY_URI}"
info "RepositoryArn = ${REPOSITORY_ARN}"
info "-------------------------------------------------------------------------"
info ""
info "Next step: build & push the ARM64 image to this repository, e.g."
info "  ./scripts/build-push-image.sh --repository-uri \"${REPOSITORY_URI}\" --region \"${REGION}\""
info ""
info "Then deploy the runtime stack with:"
info "  ImageUri=<RepositoryUri>:<tag>   EcrRepositoryArn=${REPOSITORY_ARN}"

exit 0
