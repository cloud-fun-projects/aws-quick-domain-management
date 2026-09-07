# Inbound Auth Setup: Amazon Cognito for the Quick MCP Connector (Task 10)

This document covers **Task 10** — creating the Amazon Cognito user pool + app client that
provides inbound authentication for the AgentCore-hosted MCP server. It produces the values
the runtime CloudFormation stack (`runtime.yaml`) and the Amazon Quick MCP connector need:

- **Discovery URL** → the runtime stack's `IdpDiscoveryUrl` parameter (AgentCore Identity validates
  inbound JWTs against this).
- **App client ID** → the runtime stack's `AllowedClientIds` parameter, and the Quick connector's **Client ID**.
- **Authorization URL / Token URL** → the Quick connector's **Authorization URL** / **Token URL**.
- **Redirect URL** → registered on the Cognito app client's allowed callback URLs.

> The MCP server itself does NOT validate tokens — AgentCore Identity does, ahead of the container
> (see the design's Inbound Authentication section). This doc only sets up the IdP.

## How the pieces fit

```
Amazon Quick  --(OAuth 2.0 Authorization Code + PKCE)-->  Cognito (user pool)  --issues JWT-->  Quick
Quick  --(calls /mcp with Bearer JWT)-->  AgentCore Identity  --validates JWT vs DiscoveryUrl-->  MCP server
```

AgentCore Identity validates the token's signature/issuer/expiry against the Cognito **discovery URL**
and checks the token's client against **AllowedClients** (and audience against **AllowedAudience** if set).

## Prerequisites

- AWS CLI v2, credentials active (`aws sts get-caller-identity` works), in the SAME region you deploy the
  runtime to (e.g. `eu-central-1`).
- The Amazon Quick MCP connector's **Redirect URL** (a.k.a. callback URL). This is Quick's OAuth
  redirect URI — where Cognito sends the user back after sign-in — and you must register it on the
  Cognito app client's callback URLs. Amazon Quick's redirect URL has the fixed form:
  `https://{region}.quicksight.aws.amazon.com/sn/oauthcallback`, where `{region}` is the region of
  your **Quick instance** (e.g. `https://eu-central-1.quicksight.aws.amazon.com/sn/oauthcallback`).
  Confirm the exact value in the Quick console when you create the connector — it is the source of
  truth and Quick displays it in the User-authentication step.
  If you don't have it yet, you can add a placeholder and update it after creating the connector.

---

## Option A — AWS Console

### 1. Create the user pool

1. Open **Amazon Cognito → User pools → Create user pool**.
2. Application type: choose a setup appropriate for a machine/agent client. For Quick's OAuth flow you
   need an **app client** that supports the **Authorization code grant** (see step 3).
3. Configure sign-in options, password policy, and MFA per your org's requirements (not Quick-specific).
4. Create the pool. Note the **User pool ID** (e.g. `eu-central-1_XXXXXXXXX`).

### 2. Set a Cognito domain (needed for OAuth endpoints)

1. In the user pool → **App integration → Domain**, create a Cognito **hosted domain** (a prefix like
   `aftermarket-mcp-<something>`) or a custom domain.
2. This gives you the OAuth base: `https://<your-domain>.auth.<region>.amazoncognito.com`.

### 3. Create the app client (Quick's OAuth client)

1. User pool → **App integration → App clients → Create app client**.
2. **Public client** (recommended for Quick): create it **without a client secret** — Quick supports a
   public OAuth client that relies on PKCE. (If your org requires a confidential client, create a secret
   and provide it to Quick as the Client Secret — but public + PKCE is the simplest.)
3. Under **Hosted UI / OAuth 2.0 settings**:
   - **Allowed OAuth flows:** Authorization code grant.
   - **Allowed OAuth scopes:** `openid` (add `email`/`profile` if you want them in the token).
   - **Allowed callback URLs:** the Quick connector **Redirect URL** (exact match — scheme, host, path).
4. Save. Note the **App client ID** (and secret only if you made a confidential client).

### 4. Collect the values

- **Discovery URL** (for `IdpDiscoveryUrl`):
  `https://cognito-idp.<region>.amazonaws.com/<user-pool-id>/.well-known/openid-configuration`
- **Authorization URL** (for Quick): `https://<your-domain>.auth.<region>.amazoncognito.com/oauth2/authorize`
- **Token URL** (for Quick): `https://<your-domain>.auth.<region>.amazoncognito.com/oauth2/token`
- **Client ID** (for Quick and `AllowedClientIds`): the app client ID from step 3.
- **Redirect URL:** the Quick connector value you registered in step 3.

---

## Option B — AWS CLI

Set your region once:

```bash
export AWS_REGION=eu-central-1
```

### 1. Create the user pool

```bash
# create-user-pool returns a JSON object { "UserPool": { "Id": "...", ... } };
# use --query to print ONLY the Id and capture it directly.
export USER_POOL_ID=$(aws cognito-idp create-user-pool \
  --pool-name aftermarket-mcp-pool \
  --region "$AWS_REGION" \
  --query 'UserPool.Id' --output text)
echo "USER_POOL_ID=$USER_POOL_ID"   # e.g. eu-central-1_XXXXXXXXX
```

> Already ran `create-user-pool` without `--query` (it prints the whole JSON, not a bare Id)?
> Don't re-run it — that would create a second pool. Find the existing one instead:
>
> ```bash
> export USER_POOL_ID=$(aws cognito-idp list-user-pools --max-results 20 --region "$AWS_REGION" \
>   --query "UserPools[?Name=='aftermarket-mcp-pool']|[0].Id" --output text)
> echo "USER_POOL_ID=$USER_POOL_ID"   # prints the Id, or "None" if no pool exists yet
> ```
>
> If you accidentally created duplicates, delete the extras with
> `aws cognito-idp delete-user-pool --user-pool-id <id> --region "$AWS_REGION"`.

### 2. Create a Cognito hosted domain

```bash
# The domain prefix must be globally unique within the region.
aws cognito-idp create-user-pool-domain \
  --user-pool-id "$USER_POOL_ID" \
  --domain aftermarket-mcp-<unique-suffix> \
  --region "$AWS_REGION"
# OAuth base becomes: https://aftermarket-mcp-<unique-suffix>.auth.<region>.amazoncognito.com
```

### 3. Create a PUBLIC app client (no secret) with the auth-code grant + PKCE

```bash
# --query 'UserPoolClient.ClientId' prints ONLY the app client id (the response is
# a JSON object { "UserPoolClient": { "ClientId": "...", ... } }).
export APP_CLIENT_ID=$(aws cognito-idp create-user-pool-client \
  --user-pool-id "$USER_POOL_ID" \
  --client-name quick-mcp-client \
  --no-generate-secret \
  --allowed-o-auth-flows code \
  --allowed-o-auth-scopes openid email profile \
  --allowed-o-auth-flows-user-pool-client \
  --supported-identity-providers COGNITO \
  --callback-urls "<QUICK_REDIRECT_URL>" \
  --region "$AWS_REGION" \
  --query 'UserPoolClient.ClientId' --output text)
echo "APP_CLIENT_ID=$APP_CLIENT_ID"
```

> To list app clients you already created (e.g. to recover the id):
>
> ```bash
> aws cognito-idp list-user-pool-clients --user-pool-id "$USER_POOL_ID" --region "$AWS_REGION" \
>   --query "UserPoolClients[].{Name:ClientName,Id:ClientId}" --output table
> ```

> `--no-generate-secret` makes it a public client (PKCE). Do NOT add a secret for a public client.
> Replace `<QUICK_REDIRECT_URL>` with Amazon Quick's redirect URL —
> `https://{region}.quicksight.aws.amazon.com/sn/oauthcallback` with `{region}` = your Quick
> instance's region (e.g. `https://eu-central-1.quicksight.aws.amazon.com/sn/oauthcallback`).
> Use the exact value shown in the Quick connector (scheme/host/path must match). To update it
> later, use `update-user-pool-client` — **read-modify-write**: run `describe-user-pool-client` first
> and re-send every existing field plus the change, because update is a full replace.

### 4. Collect the values

```bash
# Discovery URL (for IdpDiscoveryUrl):
echo "https://cognito-idp.$AWS_REGION.amazonaws.com/$USER_POOL_ID/.well-known/openid-configuration"

# Authorization + Token URLs (for the Quick connector):
echo "https://aftermarket-mcp-<unique-suffix>.auth.$AWS_REGION.amazoncognito.com/oauth2/authorize"
echo "https://aftermarket-mcp-<unique-suffix>.auth.$AWS_REGION.amazoncognito.com/oauth2/token"
```

Verify the discovery document resolves (public internet — required by both AgentCore and Quick):

```bash
curl -s "https://cognito-idp.$AWS_REGION.amazonaws.com/$USER_POOL_ID/.well-known/openid-configuration" | head
```

---

## What these values map to

| Cognito value | Used as | Where |
|---|---|---|
| `.../.well-known/openid-configuration` | `IdpDiscoveryUrl` | runtime.yaml parameter (AgentCore Identity) |
| App client ID | `AllowedClientIds` | runtime.yaml parameter (AgentCore Identity) |
| App client ID | **Client ID** | Quick MCP connector (User authentication) |
| `.../oauth2/authorize` | **Authorization URL** | Quick MCP connector |
| `.../oauth2/token` | **Token URL** | Quick MCP connector |
| Quick's redirect URI | **Redirect URL** | Quick connector + Cognito app client callback URLs |
| (optional) audience value | `AllowedAudiences` | runtime.yaml parameter — leave empty if authorizing by client ID |

Notes:
- Quick uses **OAuth 2.0 Authorization Code + PKCE**; create the app client as a **public client (no secret)**
  and select **Public OAuth client** in Quick. (A confidential client with a secret also works if required.)
- Quick can auto-discover via RFC 9728 / Dynamic Client Registration when supported; with Cognito you
  typically provide the client ID + authorization/token URLs manually as above.
- `AllowedAudiences` is optional — Cognito authorizes by client ID, so you can usually leave it empty and
  rely on `AllowedClientIds`. Only set an audience if your token includes an `aud` you want enforced.

## Restrict who can authenticate (important — the tools act on your live account)

The MCP tools operate on your real aftermarket.pl account (and Milestone 3 adds money-spending
operations), so make sure only *you* can obtain a token. "Public client" does NOT mean "no auth" —
authentication still happens via OAuth + PKCE; a public client simply has no client secret. There
are two independent trust boundaries to lock down:

**1. Which client app may present tokens (already configured).**
AgentCore Identity validates the token's `client_id` against `AllowedClients` (the runtime stack's
`AllowedClientIds` parameter = your app client ID). Tokens from any other client are rejected. No
extra action needed beyond deploying the runtime stack with your app client ID.

**2. Which humans may sign in (the critical lever).**
By default a Cognito user pool may allow self-service sign-up — meaning anyone on the internet could
register an account and then authenticate through your allowed client. Disable self-service sign-up
so only administrators can create users:

```bash
# Turn OFF self-service sign-up (admin-create-only). NOTE: update-user-pool is a FULL REPLACE —
# on a configured pool, describe-user-pool first and re-send the other settings you care about
# (password policy, MFA, etc.) alongside this flag.
aws cognito-idp update-user-pool \
  --user-pool-id "$USER_POOL_ID" \
  --region "$AWS_REGION" \
  --admin-create-user-config AllowAdminCreateUserOnly=true

# Verify:
aws cognito-idp describe-user-pool --user-pool-id "$USER_POOL_ID" --region "$AWS_REGION" \
  --query 'UserPool.AdminCreateUserConfig.AllowAdminCreateUserOnly'
```

Then create your user(s) explicitly and set a permanent password (a permanent password avoids the
`FORCE_CHANGE_PASSWORD` state, which the OAuth sign-in flow cannot easily complete):

```bash
# Create the user. Add --message-action SUPPRESS if the pool has no email delivery configured.
aws cognito-idp admin-create-user \
  --user-pool-id "$USER_POOL_ID" \
  --username you@example.com \
  --user-attributes Name=email,Value=you@example.com Name=email_verified,Value=true \
  --region "$AWS_REGION"

# Set a permanent password. YOU choose this password (it is not generated); it must meet the
# pool's password policy (default: 8+ chars with upper, lower, number, and symbol).
#
# `read -rs PW; echo` prompts you to TYPE the password now and stores it in a shell variable
# named PW, without showing it on screen or saving it to your shell history:
#   read  = read a line of input into a variable
#   -s    = silent (your typing is hidden, like a password prompt)
#   -r    = raw (do not treat backslashes specially)
#   PW    = the variable name (arbitrary; "$PW" below inserts what you typed)
#   ; echo = print a blank line afterwards (cosmetic, since -s hid your input)
# After you press Enter, run the command; `unset PW` then clears the variable from memory.
read -rs PW; echo
aws cognito-idp admin-set-user-password \
  --user-pool-id "$USER_POOL_ID" \
  --username you@example.com \
  --password "$PW" \
  --permanent \
  --region "$AWS_REGION"
unset PW
```

Prefer to keep it simple? Type the password directly in quotes instead of using the `PW` variable.
This is functionally identical, but the password is saved in your shell history and visible in the
process list, so use it only if that is acceptable:

```bash
aws cognito-idp admin-set-user-password \
  --user-pool-id "$USER_POOL_ID" \
  --username you@example.com \
  --password 'PutYourChosenStrongPasswordHere' \
  --permanent \
  --region "$AWS_REGION"
```

This password is what you enter at the Cognito sign-in page when Amazon Quick redirects you during
the OAuth flow.

**Effective boundary:** with (1) + (2), obtaining a valid token requires authenticating as a user
*you* created **through your specific app client** — a strong, standard identity boundary. Keep MFA
enabled for defense in depth.

**Optional tighter pins:**
- `AllowedAudiences` — require a specific `aud` claim (usually unnecessary; Cognito authorizes by
  client ID via `AllowedClients`).
- Custom-claim enforcement — AgentCore can require a specific claim value (e.g. a group) via the
  authorizer's custom claims; overkill for a single-operator MVP.
- **Network-level pin** — to guarantee traffic can only originate from your Quick tenant's network,
  move the runtime to `NetworkMode: VPC` behind a Quick VPC connection (the runtime template's
  documented future extension). Heavier; typically not needed for MVP.

## Service authentication (M2M) for Quick Automate

The steps above set up **User authentication** (a human signs in via OAuth Authorization Code + PKCE)
— used by Quick **chat**. Quick **Automate** (unattended workflows and Dashboard alerts) instead uses
**Service-to-service OAuth** — the OAuth 2.0 **client credentials** grant, which has different
requirements:

- It needs a **confidential app client** (WITH a client secret) — a public/PKCE client cannot use it.
- It needs a **resource server with at least one custom scope**; the client-credentials grant can
  ONLY request custom scopes (not `openid`/`email`/`profile`).
- The token has a `scope` claim but typically **no `aud`** and no ID/refresh token.

You can keep the existing public client for chat and add a SECOND, confidential client for Automate —
both live in the same user pool and both client IDs go into the runtime's `AllowedClientIds`.

### 1. Create a resource server + custom scope

```bash
export AWS_REGION=eu-central-1
POOL_ID=<your pool id>   # from list-user-pools

aws cognito-idp create-resource-server \
  --user-pool-id "$POOL_ID" \
  --identifier "aftermarket-mcp" \
  --name "Aftermarket MCP" \
  --scopes ScopeName=invoke,ScopeDescription="Invoke the MCP tools" \
  --region "$AWS_REGION"
```

This defines the full scope string **`aftermarket-mcp/invoke`** (identifier + `/` + scope name).

### 2. Create the confidential (service) app client

```bash
export SERVICE_CLIENT_ID=$(aws cognito-idp create-user-pool-client \
  --user-pool-id "$POOL_ID" \
  --client-name quick-mcp-service-client \
  --generate-secret \
  --allowed-o-auth-flows client_credentials \
  --allowed-o-auth-scopes "aftermarket-mcp/invoke" \
  --allowed-o-auth-flows-user-pool-client \
  --region "$AWS_REGION" \
  --query 'UserPoolClient.ClientId' --output text)
echo "SERVICE_CLIENT_ID=$SERVICE_CLIENT_ID"
```

Differences from the chat (public) client: `--generate-secret` (confidential),
`--allowed-o-auth-flows client_credentials` (not `code`), and a custom scope (no `openid`/`email`).

### 3. Retrieve the client ID + secret

```bash
aws cognito-idp describe-user-pool-client \
  --user-pool-id "$POOL_ID" \
  --client-id "$SERVICE_CLIENT_ID" \
  --region "$AWS_REGION" \
  --query 'UserPoolClient.{ClientId:ClientId,ClientSecret:ClientSecret}'
```

### 4. Fill Quick's Service authentication panel

| Quick field | Value |
|---|---|
| **Auth configuration** | Service-to-service OAuth |
| **Client ID** | the `SERVICE_CLIENT_ID` from step 2/3 |
| **Client secret** | the `ClientSecret` from step 3 (keep it secret) |
| **Token URL** | `https://<your-domain>.auth.<region>.amazoncognito.com/oauth2/token` |

(Get the domain prefix with `describe-user-pool --query UserPool.Domain` if needed.)

### 5. Add the service client to the runtime's AllowedClients (required)

AgentCore Identity validates the token's `client_id` against `AllowedClients` regardless of grant
type. A service token comes from the NEW confidential client, so its ID must be in the runtime
stack's allowed list — pass BOTH client IDs (comma-separated, no spaces) on deploy:

```bash
./scripts/deploy-runtime.sh ... --allowed-client-ids "<chat-public-client-id>,<service-client-id>"
```

If only the chat client is listed, the Automate/service token is rejected with `401`.

> **Do NOT set `AllowedAudiences` for the service path.** Client-credentials tokens generally carry
> no `aud` claim; AgentCore authorizes them by `client_id` via `AllowedClients`. Setting an audience
> could cause the service token to be rejected. Leave `AllowedAudiences` empty (the default).

## Security notes

- Public client → **no client secret** (PKCE only). A secret on a public client breaks the flow.
- Register the **exact** Redirect URL (scheme/host/path) or you'll get `redirect_mismatch`.
- The Cognito discovery + token endpoints must be reachable over the public internet (AgentCore and Quick
  both require this, even for a private/VPC MCP server).
- Enable MFA / password policy / threat protection per your org's standards — independent of this integration.
