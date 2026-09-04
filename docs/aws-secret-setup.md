# Creating the aftermarket.pl API Credentials Secret

The Aftermarket Quick MCP server reads the aftermarket.pl API key pair from **AWS Secrets Manager**
at runtime (see the design's "Secrets Manager Integration" section and `src/aftermarket_mcp/secrets.py`).
This document explains how to create that secret using either the **AWS CLI** or the **AWS Management Console**.

> The credentials stored here are the **aftermarket.pl API key** (a public + secret pair used as HTTP Basic
> username:password against `https://json.aftermarket.pl/`). They are **not** your AWS credentials.

## When do I need this?

- **Not required** to write or unit-test the server code (those steps use mocked credentials).
- **Required** the first time you make a real `domain_list` call — locally against the live API, or after deploying
  to AgentCore Runtime. At that point the server calls `secretsmanager:GetSecretValue`, so the secret must exist and
  the caller must have AWS credentials + a region configured.

## Secret value structure

The secret's value must be a **JSON object** (stored as the Secrets Manager `SecretString`) containing the
aftermarket.pl public/secret pair. Two key namings are accepted.

Preferred:

```json
{
  "public": "YOUR_AFTERMARKET_API_KEY_PUBLIC",
  "secret": "YOUR_AFTERMARKET_API_KEY_SECRET"
}
```

Also accepted (the aftermarket client library's own naming; `api_key` -> public, `api_secret` -> secret):

```json
{
  "api_key": "YOUR_AFTERMARKET_API_KEY_PUBLIC",
  "api_secret": "YOUR_AFTERMARKET_API_KEY_SECRET"
}
```

Notes:

- Both values must be **strings**.
- The provider always reads the `AWSCURRENT` version stage.
- Extra keys are ignored, but keep the secret minimal.

## Recommended naming and region

- **Secret name:** `aftermarket/api-credentials` (any name works; this is referenced by the app and the
  CloudFormation `secret ARN` parameter).
- **Region:** create the secret in the **same AWS region** you will run/deploy the MCP server in
  (e.g. `eu-central-1`). Adjust the examples below to your region.

---

## Option A - AWS CLI

Prerequisites:

- AWS CLI v2 installed (`aws --version`).
- Credentials configured in your terminal (env vars, a named profile, or an active SSO session).
- Confirm your identity and region before creating anything:

```bash
aws sts get-caller-identity
aws configure get region   # or set --region explicitly on each command
```

### Create the secret

Prefer passing the JSON from a file so the secret value never lands in your shell history.

```bash
# 1) Write the secret value to a temporary file (do NOT commit this file).
cat > /tmp/aftermarket-secret.json <<'JSON'
{
  "public": "YOUR_AFTERMARKET_API_KEY_PUBLIC",
  "secret": "YOUR_AFTERMARKET_API_KEY_SECRET"
}
JSON

# 2) Create the secret from the file.
aws secretsmanager create-secret \
  --name aftermarket/api-credentials \
  --description "aftermarket.pl API key pair for the Quick MCP server" \
  --secret-string file:///tmp/aftermarket-secret.json \
  --region eu-central-1

# 3) Remove the temporary file.
rm -f /tmp/aftermarket-secret.json
```

Inline alternative (simpler, but the secret appears in shell history/process list):

```bash
aws secretsmanager create-secret \
  --name aftermarket/api-credentials \
  --description "aftermarket.pl API key pair for the Quick MCP server" \
  --secret-string '{"public":"YOUR_PUBLIC","secret":"YOUR_SECRET"}' \
  --region eu-central-1
```

The command returns the secret's `ARN` - keep it; it is used as the app's `secret_id` and as the
CloudFormation `secret ARN` parameter.

### Update the secret value later (e.g. key rotation)

```bash
aws secretsmanager put-secret-value \
  --secret-id aftermarket/api-credentials \
  --secret-string file:///tmp/aftermarket-secret.json \
  --region eu-central-1
```

### Verify (optional)

```bash
# Confirm it exists and inspect metadata (does NOT print the secret value):
aws secretsmanager describe-secret \
  --secret-id aftermarket/api-credentials \
  --region eu-central-1

# Confirm the JSON shape is correct (this DOES print the value - run only in a safe terminal):
aws secretsmanager get-secret-value \
  --secret-id aftermarket/api-credentials \
  --region eu-central-1 \
  --query SecretString --output text
```

---

## Option B - AWS Management Console

1. Sign in to the AWS Console and open **AWS Secrets Manager** (make sure the **Region** selector, top-right,
   matches where you will run the MCP server).
2. Choose **Store a new secret**.
3. **Secret type:** select **Other type of secret**.
4. **Key/value pairs:** switch to the **Plaintext** tab and paste the JSON object:

   ```json
   {
     "public": "YOUR_AFTERMARKET_API_KEY_PUBLIC",
     "secret": "YOUR_AFTERMARKET_API_KEY_SECRET"
   }
   ```

   (Alternatively, on the **Key/value** tab add two rows: key `public` and key `secret`. The Console stores
   these as the same JSON object.)
5. **Encryption key:** leave the default AWS managed key (`aws/secretsmanager`) unless your org requires a
   customer-managed KMS key.
6. Choose **Next**.
7. **Secret name:** enter `aftermarket/api-credentials`. Add a description such as
   "aftermarket.pl API key pair for the Quick MCP server". Optionally add tags. Choose **Next**.
8. **Rotation:** leave rotation **disabled** for now (the app reads `AWSCURRENT`; rotation can be added later).
   Choose **Next**.
9. Review and choose **Store**.
10. Open the secret and copy its **Secret ARN** - you will need it for the app's `secret_id` and the
    CloudFormation `secret ARN` parameter.

---

## How the application uses this secret

- `SecretsProvider` (in `src/aftermarket_mcp/secrets.py`) calls `get_secret_value` on `AWSCURRENT`, parses the
  JSON, and maps it to a `Credentials(public, secret)` value (caching it in-process with a TTL).
- The `AftermarketClient` injects those as HTTP Basic auth (public = login, secret = password) on outbound calls.
- The AgentCore Runtime **execution role** must be allowed `secretsmanager:GetSecretValue` on this secret's ARN
  (this is created/scoped by the CloudFormation stack in Task 9).
- The `SecretsProvider` is created with an explicit **region** resolved by the server (see below), so the
  Secrets Manager client always knows which region to call.

## Region and running locally

Secrets Manager is region-scoped, so the app must know the region your secret lives in. The server resolves
the region in this order (`build_client()` -> `_region_name()` in `src/aftermarket_mcp/server.py`):

1. `AWS_REGION`
2. `AWS_DEFAULT_REGION`
3. otherwise `None`, which falls back to boto3's default resolution (shared config / active profile / SSO).

> **Why both variables?** botocore only reads `AWS_DEFAULT_REGION` from the environment, while the AWS CLI and
> many shells export `AWS_REGION`. The server checks `AWS_REGION` first and passes the region explicitly to the
> Secrets Manager client, so either variable works. If neither is set and no profile/region is configured, a
> tool call fails with `botocore ... "You must specify a region."`

### Local end-to-end run

Set the region and the secret id in the **same terminal** that runs the server, with AWS credentials active
(`aws sts get-caller-identity` should succeed and your identity needs `secretsmanager:GetSecretValue` on the
secret):

```bash
cd domain-management
source .venv/bin/activate            # or: python3 -m venv .venv && source .venv/bin/activate && pip install -e '.[dev]'

export AWS_REGION=eu-central-1                       # region where the secret lives
export AFTERMARKET_SECRET_ID=aftermarket/api-credentials   # secret name or ARN
# AWS credentials must be active in this shell (env vars / named profile / SSO)

MCP_PORT=8123 python -m aftermarket_mcp
```

Then, from another terminal, initialize and call `domain_list`:

```bash
# initialize
curl -s -X POST http://127.0.0.1:8123/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"cli","version":"0.0.1"}}}'

# call domain_list (no params)
curl -s -X POST http://127.0.0.1:8123/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"domain_list","arguments":{}}}'
```

A successful call returns the account's domain list in the result (an empty list if the account has no
domains). Common errors: `Error_API_Authorization` (wrong aftermarket key/secret values in the secret) or a
credential-retrieval error (wrong `AFTERMARKET_SECRET_ID`, wrong region, or missing
`secretsmanager:GetSecretValue` permission).

## Security notes

- Never commit the secret value or the temporary JSON file to git.
- Prefer the `file://` approach over inline `--secret-string` to keep values out of shell history.
- The secret holds live API credentials; treat its ARN and access policy with least privilege.
- Secrets Manager has a small ongoing cost per secret; create it when you are ready to make live calls.
