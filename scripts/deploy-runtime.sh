#!/usr/bin/env bash
#
# deploy-runtime.sh — deploy the AgentCore Runtime CloudFormation stack (Template B,
# infra/cloudformation/runtime.yaml) idempotently, then read its outputs and print the
# AgentCore Runtime ARN plus the canonical Amazon Quick invocation URL.
#
# This is step 3 of the Milestone 1 deploy sequence:
#     deploy-ecr.sh (prints RepositoryUri + RepositoryArn)
#         -> build-push-image.sh (prints ImageUri)
#             -> deploy-runtime.sh  (this script; consumes ImageUri + RepositoryArn)
#
# Full end-to-end sequence, capturing the values printed by the earlier scripts:
#     ./scripts/deploy-ecr.sh --region eu-central-1
#     #   -> RepositoryUri = 123456789012.dkr.ecr.eu-central-1.amazonaws.com/aftermarket-mcp-test
#     #   -> RepositoryArn = arn:aws:ecr:eu-central-1:123456789012:repository/aftermarket-mcp-test
#     ./scripts/build-push-image.sh --repository-uri "<RepositoryUri>" --region eu-central-1
#     #   -> ImageUri = <RepositoryUri>:<tag>
#     ./scripts/deploy-runtime.sh \
#         --image-uri "<ImageUri>" \
#         --ecr-repository-arn "<RepositoryArn>" \
#         --secret-arn "arn:aws:secretsmanager:eu-central-1:123456789012:secret:aftermarket-xxxxxx" \
#         --idp-discovery-url "https://cognito-idp.eu-central-1.amazonaws.com/<pool-id>/.well-known/openid-configuration" \
#         --allowed-client-ids "abc123def456" \
#         --region eu-central-1
#
# It deploys infra/cloudformation/runtime.yaml, which creates a NAMED IAM execution
# role, the AWS::BedrockAgentCore::Runtime (protocol MCP, inbound JWT/OAuth), and the
# AWS::BedrockAgentCore::RuntimeEndpoint. Because a named IAM role is created, the deploy
# uses --capabilities CAPABILITY_NAMED_IAM.
#
# --------------------------------------------------------------------------- #
# CREDENTIALS
#   This script does NOT embed, prompt for, or manage AWS credentials. It relies
#   entirely on the ambient AWS CLI credential chain (environment variables, a
#   named profile, or an active SSO session). If AWS_PROFILE is set in your
#   environment it is honoured automatically by the aws CLI. No secret VALUES are
#   passed here — SecretArn is only an ARN pointer, so it is safe to print.
#
# USAGE
#   ./scripts/deploy-runtime.sh --image-uri <uri> --ecr-repository-arn <arn> \
#       --secret-arn <arn> --idp-discovery-url <url> --allowed-client-ids <ids> [options]
#
# REQUIRED (env-var equivalents in parentheses; fail fast if missing)
#   --image-uri URI           pushed image URI from build-push-image.sh  (IMAGE_URI)
#   --ecr-repository-arn ARN   RepositoryArn from deploy-ecr.sh           (ECR_REPOSITORY_ARN)
#   --secret-arn ARN           aftermarket.pl secret ARN (pre-existing)   (SECRET_ARN)
#   --idp-discovery-url URL    OIDC discovery URL, ends in               (IDP_DISCOVERY_URL)
#                              /.well-known/openid-configuration
#   --allowed-client-ids IDS   comma-delimited OAuth client id(s)         (ALLOWED_CLIENT_IDS)
#
# OPTIONS (all optional; env-var equivalents in parentheses)
#   --stack-name NAME          CloudFormation stack name                  (STACK_NAME)
#                              default: aftermarket-mcp-runtime-<environment>
#   --environment ENV          test|prod                                  (ENVIRONMENT)         default: test
#   --project-name NAME        project slug (IAM role name/tags)          (PROJECT_NAME)        default: aftermarket-mcp
#   --agent-runtime-name NAME  AgentCore Runtime name (no hyphens)        (AGENT_RUNTIME_NAME)  default: aftermarket_mcp
#   --endpoint-name NAME       RuntimeEndpoint name (no hyphens)          (ENDPOINT_NAME)       default: defaultEndpoint
#   --allowed-audiences IDS    comma-delimited token audiences            (ALLOWED_AUDIENCES)   default: "" (omitted)
#   --log-level LEVEL          DEBUG|INFO|WARNING|ERROR                    (LOG_LEVEL)           default: INFO
#   --network-mode MODE        PUBLIC|VPC                                 (NETWORK_MODE)        default: PUBLIC
#   --region REGION            AWS region                                 (REGION/AWS_REGION)
#                              default: `aws configure get region`
#   --template PATH            path to the runtime template               (TEMPLATE)
#                              default: infra/cloudformation/runtime.yaml
#   -h, --help                 show this help and exit
#
# NOTE — CommaDelimitedList parameters via the CLI
#   runtime.yaml declares AllowedClientIds and AllowedAudiences as CommaDelimitedList.
#   For `aws cloudformation deploy --parameter-overrides`, a list is passed as a SINGLE
#   comma-joined string with NO spaces, e.g. AllowedClientIds=abc123,def456. This script
#   forwards --allowed-client-ids / --allowed-audiences verbatim, so provide them the same
#   way (no spaces). If a value could contain spaces, the whole Key=Value token is quoted
#   below; CloudFormation still splits on commas.
#
# EXAMPLES
#   # Minimal (test env, region from `aws configure`):
#   ./scripts/deploy-runtime.sh \
#     --image-uri 123456789012.dkr.ecr.eu-central-1.amazonaws.com/aftermarket-mcp-test:latest \
#     --ecr-repository-arn arn:aws:ecr:eu-central-1:123456789012:repository/aftermarket-mcp-test \
#     --secret-arn arn:aws:secretsmanager:eu-central-1:123456789012:secret:aftermarket-AbCdEf \
#     --idp-discovery-url https://cognito-idp.eu-central-1.amazonaws.com/eu-central-1_xxxx/.well-known/openid-configuration \
#     --allowed-client-ids 1a2b3c4d5e6f
#
#   # Prod, multiple client ids, using a named profile from the environment:
#   AWS_PROFILE=my-sso ./scripts/deploy-runtime.sh --environment prod \
#     --image-uri ...:v1 --ecr-repository-arn ... --secret-arn ... \
#     --idp-discovery-url ... --allowed-client-ids id1,id2 --region eu-central-1
#
# On success the script prints the AgentCore Runtime ARN, the RuntimeEndpoint ARN, and
# the canonical invocation URL that Amazon Quick uses to register the connector (Task 12).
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

# URL-encode stdin/argument per RFC 3986 (encode ':' '/' and every non-unreserved
# byte). Prefers python3 (urllib.parse.quote with safe=''); falls back to a pure-bash
# byte encoder so the canonical invocation URL can always be built. Unreserved set:
# A-Z a-z 0-9 - _ . ~ are left as-is; everything else becomes %XX.
url_encode() {
  local raw="$1"
  if command -v python3 >/dev/null 2>&1; then
    IN_URLENC="$raw" python3 -c \
      'import os,urllib.parse; print(urllib.parse.quote(os.environ["IN_URLENC"], safe=""))'
    return
  fi
  local i c out=""
  for (( i = 0; i < ${#raw}; i++ )); do
    c="${raw:i:1}"
    case "$c" in
      [a-zA-Z0-9.~_-]) out+="$c" ;;
      *) out+="$(printf '%%%02X' "'$c")" ;;
    esac
  done
  printf '%s' "$out"
}

# --------------------------------------------------------------------------- #
# Defaults (overridable via env vars, then CLI flags)
# --------------------------------------------------------------------------- #
IMAGE_URI="${IMAGE_URI:-}"
ECR_REPOSITORY_ARN="${ECR_REPOSITORY_ARN:-}"
SECRET_ARN="${SECRET_ARN:-}"
IDP_DISCOVERY_URL="${IDP_DISCOVERY_URL:-}"
ALLOWED_CLIENT_IDS="${ALLOWED_CLIENT_IDS:-}"

STACK_NAME="${STACK_NAME:-}"          # resolved after ENVIRONMENT is finalized
ENVIRONMENT="${ENVIRONMENT:-test}"
PROJECT_NAME="${PROJECT_NAME:-aftermarket-mcp}"
AGENT_RUNTIME_NAME="${AGENT_RUNTIME_NAME:-aftermarket_mcp}"
ENDPOINT_NAME="${ENDPOINT_NAME:-defaultEndpoint}"
ALLOWED_AUDIENCES="${ALLOWED_AUDIENCES:-}"
LOG_LEVEL="${LOG_LEVEL:-INFO}"
NETWORK_MODE="${NETWORK_MODE:-PUBLIC}"
REGION="${REGION:-${AWS_REGION:-}}"
TEMPLATE="${TEMPLATE:-infra/cloudformation/runtime.yaml}"

# --------------------------------------------------------------------------- #
# Parse CLI flags (override env-var defaults)
# --------------------------------------------------------------------------- #
while [[ $# -gt 0 ]]; do
  case "$1" in
    --image-uri)          IMAGE_URI="${2:-}"; shift 2 ;;
    --ecr-repository-arn) ECR_REPOSITORY_ARN="${2:-}"; shift 2 ;;
    --secret-arn)         SECRET_ARN="${2:-}"; shift 2 ;;
    --idp-discovery-url)  IDP_DISCOVERY_URL="${2:-}"; shift 2 ;;
    --allowed-client-ids) ALLOWED_CLIENT_IDS="${2:-}"; shift 2 ;;
    --stack-name)         STACK_NAME="${2:-}"; shift 2 ;;
    --environment)        ENVIRONMENT="${2:-}"; shift 2 ;;
    --project-name)       PROJECT_NAME="${2:-}"; shift 2 ;;
    --agent-runtime-name) AGENT_RUNTIME_NAME="${2:-}"; shift 2 ;;
    --endpoint-name)      ENDPOINT_NAME="${2:-}"; shift 2 ;;
    --allowed-audiences)  ALLOWED_AUDIENCES="${2:-}"; shift 2 ;;
    --log-level)          LOG_LEVEL="${2:-}"; shift 2 ;;
    --network-mode)       NETWORK_MODE="${2:-}"; shift 2 ;;
    --region)             REGION="${2:-}"; shift 2 ;;
    --template)           TEMPLATE="${2:-}"; shift 2 ;;
    -h|--help)            usage; exit 0 ;;
    *)                    die "Unknown argument: $1 (use --help)" ;;
  esac
done

# --------------------------------------------------------------------------- #
# Validate required inputs (fail fast with a clear, actionable message)
# --------------------------------------------------------------------------- #
[[ -n "$IMAGE_URI" ]] || \
  die "IMAGE_URI is required. Pass --image-uri or set IMAGE_URI (from build-push-image.sh output)."
[[ -n "$ECR_REPOSITORY_ARN" ]] || \
  die "ECR_REPOSITORY_ARN is required. Pass --ecr-repository-arn or set ECR_REPOSITORY_ARN (RepositoryArn from deploy-ecr.sh)."
[[ -n "$SECRET_ARN" ]] || \
  die "SECRET_ARN is required. Pass --secret-arn or set SECRET_ARN (the aftermarket.pl secret ARN)."
[[ -n "$IDP_DISCOVERY_URL" ]] || \
  die "IDP_DISCOVERY_URL is required. Pass --idp-discovery-url or set IDP_DISCOVERY_URL (Cognito discovery URL)."
[[ -n "$ALLOWED_CLIENT_IDS" ]] || \
  die "ALLOWED_CLIENT_IDS is required. Pass --allowed-client-ids or set ALLOWED_CLIENT_IDS (comma-delimited, no spaces)."

# --------------------------------------------------------------------------- #
# Validate enumerated inputs
# --------------------------------------------------------------------------- #
case "$ENVIRONMENT" in
  test|prod) ;;
  *) die "ENVIRONMENT must be 'test' or 'prod' (got '${ENVIRONMENT}')." ;;
esac

case "$NETWORK_MODE" in
  PUBLIC|VPC) ;;
  *) die "NETWORK_MODE must be 'PUBLIC' or 'VPC' (got '${NETWORK_MODE}')." ;;
esac

case "$LOG_LEVEL" in
  DEBUG|INFO|WARNING|ERROR) ;;
  *) die "LOG_LEVEL must be one of DEBUG|INFO|WARNING|ERROR (got '${LOG_LEVEL}')." ;;
esac

# Lightweight sanity check matching the template's AllowedPattern for the discovery URL.
[[ "$IDP_DISCOVERY_URL" == */.well-known/openid-configuration ]] || \
  die "IDP_DISCOVERY_URL must end in '/.well-known/openid-configuration' (got '${IDP_DISCOVERY_URL}')."

# Default stack name derives from the environment once it's known.
STACK_NAME="${STACK_NAME:-aftermarket-mcp-runtime-${ENVIRONMENT}}"

# Resolve region from flag/env, else the CLI's configured default.
if [[ -z "$REGION" ]]; then
  REGION="$(aws configure get region 2>/dev/null || true)"
fi
[[ -n "$REGION" ]] || die "AWS region not set. Pass --region, set REGION/AWS_REGION, or run 'aws configure'."

# Template must exist (produced by Task 9.1).
[[ -f "$TEMPLATE" ]] || die "Template not found: '${TEMPLATE}'. Author the runtime template first (spec Task 9.1)."

# --------------------------------------------------------------------------- #
# Preflight: CLI present + caller identity
# --------------------------------------------------------------------------- #
command -v aws >/dev/null 2>&1 || die "The 'aws' CLI is not installed or not on PATH."

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || true)"
[[ -n "$ACCOUNT_ID" && "$ACCOUNT_ID" != "None" ]] || \
  die "Unable to resolve AWS identity. Ensure credentials/SSO are active (e.g. 'aws sso login')."

info "==> AWS account       : ${ACCOUNT_ID}"
info "==> AWS region        : ${REGION}"
[[ -n "${AWS_PROFILE:-}" ]] && info "==> AWS profile       : ${AWS_PROFILE}"
info "==> Stack name        : ${STACK_NAME}"
info "==> Environment       : ${ENVIRONMENT}"
info "==> Project           : ${PROJECT_NAME}"
info "==> Runtime name      : ${AGENT_RUNTIME_NAME}"
info "==> Endpoint name     : ${ENDPOINT_NAME}"
info "==> Image URI         : ${IMAGE_URI}"
info "==> ECR repo ARN      : ${ECR_REPOSITORY_ARN}"
info "==> Secret ARN        : ${SECRET_ARN}"
info "==> IdP discovery URL : ${IDP_DISCOVERY_URL}"
info "==> Allowed clients   : ${ALLOWED_CLIENT_IDS}"
info "==> Allowed audiences : ${ALLOWED_AUDIENCES:-(none)}"
info "==> Log level         : ${LOG_LEVEL}"
info "==> Network mode      : ${NETWORK_MODE}"
info "==> Template          : ${TEMPLATE}"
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
# Deploy (idempotent create-or-update). A NAMED IAM role is created, so
# --capabilities CAPABILITY_NAMED_IAM is required.
#
# CommaDelimitedList params (AllowedClientIds / AllowedAudiences) are passed as single
# comma-joined tokens with NO spaces; each whole Key=Value token is quoted so a value
# containing spaces stays one argument (CloudFormation still splits the list on commas).
# AllowedAudiences defaults to "" -> the template's HasAudiences condition omits it.
# --------------------------------------------------------------------------- #
info "==> Deploying runtime stack '${STACK_NAME}' ..."
aws cloudformation deploy \
  --stack-name "$STACK_NAME" \
  --template-file "$TEMPLATE" \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
    "Environment=${ENVIRONMENT}" \
    "ProjectName=${PROJECT_NAME}" \
    "AgentRuntimeName=${AGENT_RUNTIME_NAME}" \
    "EndpointName=${ENDPOINT_NAME}" \
    "ImageUri=${IMAGE_URI}" \
    "EcrRepositoryArn=${ECR_REPOSITORY_ARN}" \
    "SecretArn=${SECRET_ARN}" \
    "IdpDiscoveryUrl=${IDP_DISCOVERY_URL}" \
    "AllowedClientIds=${ALLOWED_CLIENT_IDS}" \
    "AllowedAudiences=${ALLOWED_AUDIENCES}" \
    "LogLevel=${LOG_LEVEL}" \
    "NetworkMode=${NETWORK_MODE}" \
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

AGENT_RUNTIME_ARN="$(get_output AgentRuntimeArn)"
AGENT_RUNTIME_ID="$(get_output AgentRuntimeId)"
AGENT_RUNTIME_ENDPOINT_ARN="$(get_output AgentRuntimeEndpointArn)"

[[ -n "$AGENT_RUNTIME_ARN" && "$AGENT_RUNTIME_ARN" != "None" ]] || \
  die "Deploy succeeded but AgentRuntimeArn output was empty. Check stack '${STACK_NAME}'."

# Build the canonical invocation URL by URL-encoding the runtime ARN (':' and '/' become
# %3A / %2F) into the AgentCore invocation endpoint for this region.
ENCODED_ARN="$(url_encode "$AGENT_RUNTIME_ARN")"
INVOCATION_URL="https://bedrock-agentcore.${REGION}.amazonaws.com/runtimes/${ENCODED_ARN}/invocations?qualifier=DEFAULT"

info ""
info "==> Runtime stack deployed successfully."
info "-------------------------------------------------------------------------"
info "AgentRuntimeArn         = ${AGENT_RUNTIME_ARN}"
info "AgentRuntimeId          = ${AGENT_RUNTIME_ID}"
info "AgentRuntimeEndpointArn = ${AGENT_RUNTIME_ENDPOINT_ARN}"
info "InvocationUrl           = ${INVOCATION_URL}"
info "-------------------------------------------------------------------------"
info ""
info "Next: register in Amazon Quick (Task 12)."
info "  * Add an MCP connector using the invocation URL above:"
info "      ${INVOCATION_URL}"
info "  * Authentication = User authentication (OAuth): configure the Cognito app client id"
info "    and the authorize + token URLs. See docs/cognito-inbound-auth-setup.md for the"
info "    discovery URL, allowed client id(s), and OAuth endpoints."

exit 0
