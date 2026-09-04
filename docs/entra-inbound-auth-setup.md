# Inbound Auth Setup: Microsoft Entra ID (service-to-service) for the Quick MCP Connector

This is the **alternative to `docs/cognito-inbound-auth-setup.md`** for teams that already use
**Microsoft Entra ID** and do not want to run a separate user directory. It sets up a single
**service-to-service (client credentials)** app registration — no per-user sign-in, no user
management — and shares the resulting Quick MCP connector with a selected Quick group.

> Choose ONE inbound IdP. If you use Entra (this doc), you do NOT need the Cognito user pool / app
> clients from the Cognito doc; that doc becomes superseded for this deployment.

## Why this shape

- **Service-to-service (client credentials)** = one machine credential (app registration + secret),
  no users authenticate individually. Access is controlled by **Quick group sharing** + AgentCore
  `AllowedClients`. This is the lightest option when you don't want to manage users.
- Per the Quick MCP docs, the Entra **`AADSTS90009`** ("application requests a token for itself")
  issue that forces two app registrations affects only **user authentication** — with
  **service authentication a single app registration works**. So this path stays simple.
- Trade-off: a shared identity means **no per-user attribution** in logs (all group members act as
  the one service credential). Fine for read-only `domain_list`; reconsider before Milestone 3's
  money-spending operations if you need an audit trail.

## What the AgentCore runtime and Quick need

- **Discovery URL** → runtime stack `IdpDiscoveryUrl`, and AgentCore validates inbound JWTs against it.
- **Application (client) ID** → runtime stack `AllowedClientIds`, and the Quick connector **Client ID**.
- **Client secret** → the Quick service-auth **Client secret**.
- **Token URL** → the Quick service-auth **Token URL**.

The application code, the CloudFormation runtime template, and `scripts/deploy-runtime.sh` are
UNCHANGED — only the IdP values differ from the Cognito path.

## Prerequisites

- A Microsoft Entra ID tenant you can create app registrations in (Application Administrator or
  similar). Note your **Directory (tenant) ID** — a GUID.
- The Amazon Quick region(s) your instance runs in (for the redirect allowlist note below).

---

## Step 1 — Register the application (Azure/Entra portal)

1. Entra admin center → **App registrations → New registration**.
2. Name it (e.g. `aftermarket-mcp-quick`). Supported account types: **single tenant** (accounts in
   this organizational directory only) unless you specifically need multi-tenant.
3. Leave the **Redirect URI** blank (client-credentials does not use a redirect). Register.
4. On the app's **Overview**, record:
   - **Application (client) ID** — this is your `AllowedClientIds` value and the Quick Client ID.
   - **Directory (tenant) ID** — used to build the discovery/token URLs below.

## Step 2 — Create a client secret

1. App → **Certificates & secrets → Client secrets → New client secret**.
2. Set a description and expiry, then **Add**.
3. **Copy the secret VALUE immediately** (it is shown only once). This is the Quick **Client secret**.

## Step 3 — Fix the RFC 8707 `resource` rejection (AADSTS9010010)

Amazon Quick sends a `resource` parameter (RFC 8707) on OAuth requests. Entra's **v2.0** endpoint
rejects requests that include both a `resource` parameter and `scope` values, producing
`AADSTS9010010`. Per the Quick MCP docs, resolve it by:

1. App → **Manifest**. Set `"accessTokenAcceptedVersion": 2`.
2. Configure the app to use the **v1.0 OAuth endpoints** (so the `resource` parameter is accepted)
   while still issuing v2-format access tokens via the manifest setting above.

(If you skip this and hit `AADSTS9010010` during Quick connector creation, this is the fix.)

## Step 4 — (Client credentials) expose/permission the app as needed

For a pure client-credentials machine flow, the app authenticates as itself; you generally do not
need delegated user consent. If your setup requires an explicit app role / application permission or
an `.default` scope, add it under **App roles** / **API permissions** and grant admin consent. Keep
this minimal — for the MVP the app-identity + secret is the credential.

## Step 5 — Collect the URLs

Using your **tenant ID** (GUID):

- **Discovery URL** (`IdpDiscoveryUrl`):
  `https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration`
- **Token URL** (Quick service-auth panel):
  `https://login.microsoftonline.com/<tenant-id>/oauth2/v2.0/token`

> Note the AADSTS9010010 fix in Step 3: if Entra rejects the `resource`+`scope` combination on the
> v2.0 token endpoint, use the **v1.0** token endpoint
> `https://login.microsoftonline.com/<tenant-id>/oauth2/token` together with
> `accessTokenAcceptedVersion: 2`. Confirm the working combination during connector creation.

Verify the discovery document resolves over the public internet (required by AgentCore and Quick):

```bash
curl -s "https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration" | head
```

---

## Fill Quick's Service authentication panel

| Quick field | Value |
|---|---|
| **Auth configuration** | Service-to-service OAuth |
| **Client ID** | the Entra **Application (client) ID** (Step 1) |
| **Client secret** | the secret VALUE from Step 2 (store securely) |
| **Token URL** | `https://login.microsoftonline.com/<tenant-id>/oauth2/v2.0/token` (or v1.0 per Step 3) |

After creating the connector, **share it with your selected Quick group** — this is how access is
controlled in the service-to-service model.

## Deploy / redeploy the runtime with the Entra values

`scripts/deploy-runtime.sh` is unchanged; point its IdP parameters at Entra:

```bash
./scripts/deploy-runtime.sh \
  --image-uri "<ImageUri>" \
  --ecr-repository-arn "<RepositoryArn>" \
  --secret-arn "<aftermarket secret ARN>" \
  --idp-discovery-url "https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration" \
  --allowed-client-ids "<Entra Application (client) ID>"
```

Notes:
- `--allowed-client-ids` = the Entra app's client ID (only this one for service-to-service).
- Do **NOT** pass `--allowed-audiences` — client-credentials tokens are validated by client ID; an
  audience mismatch could reject the token.
- If you previously deployed with a Cognito discovery URL / client ID, this redeploy updates the
  authorizer in place (No interruption) to Entra.

## Value mapping

| Entra value | Used as | Where |
|---|---|---|
| `.../v2.0/.well-known/openid-configuration` | `IdpDiscoveryUrl` | runtime.yaml parameter (AgentCore Identity) |
| Application (client) ID | `AllowedClientIds` | runtime.yaml parameter + Quick Client ID |
| Client secret | **Client secret** | Quick service-auth panel |
| `.../oauth2/v2.0/token` (or v1.0) | **Token URL** | Quick service-auth panel |

## Security notes

- The client secret is a machine credential — store it only in the Quick connector config; rotate it
  before its Entra expiry. Never commit it.
- Access to the tools = Quick group membership + AgentCore `AllowedClients` (only this app). Share the
  connector narrowly.
- Shared identity => no per-user attribution. Acceptable for read-only `domain_list`; revisit for
  Milestone 3 paid operations if an audit trail per user is required.
- Content in the AADSTS notes was summarized from the AWS Quick MCP docs and Microsoft Entra docs.
