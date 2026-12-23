# Aftermarket Quick MCP Server

A remote [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) server that exposes the
[aftermarket.pl](https://www.aftermarket.pl/) domain-marketplace REST API to **AWS Quick**, so it can be
used from Quick chat, custom Quick agents, and Quick Automate workflows.

The project is a worked example of a general pattern: **when a REST API cannot be connected to AWS Quick
directly, put a small MCP proxy server in front of it.** The proxy speaks the protocol and authentication
that Quick supports on one side, and the API's own protocol and authentication on the other.

Built with Python 3.12 and [FastMCP](https://github.com/modelcontextprotocol/python-sdk) (stateless
streamable HTTP), packaged as an ARM64 container, and hosted on
[Amazon Bedrock AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/).

---

## Contents

- [The problem](#the-problem)
- [The solution: an MCP proxy](#the-solution-an-mcp-proxy)
- [Architecture](#architecture)
- [Repository structure](#repository-structure)
- [Features](#features)
- [Local development](#local-development)
- [Using the server locally in Claude, Kiro and other MCP clients](#using-the-server-locally-in-claude-kiro-and-other-mcp-clients)
- [Configuration](#configuration)
- [Deployment to AWS](#deployment-to-aws)
- [Connecting the server in AWS Quick](#connecting-the-server-in-aws-quick)
- [Example: weekly domain-expiry check with an AWS Quick routine](#example-weekly-domain-expiry-check-with-an-aws-quick-routine)
- [Reusing this pattern for another REST API](#reusing-this-pattern-for-another-rest-api)
- [Further documentation](#further-documentation)
- [AI transparency note](#ai-transparency-note)
- [License](#license)

---

## The problem

aftermarket.pl publishes an RPC-style JSON API at `https://json.aftermarket.pl/` (the function name is
appended to the base URL, e.g. `/domain/list`). Every call is authenticated with **HTTP Basic auth**,
using an API key pair (public key as login, secret key as password).

AWS Quick's REST connector supports OAuth 2.0 only and does not allow setting a custom `Authorization`
header. Quick therefore cannot send the Basic credentials that aftermarket.pl requires, and the API cannot
be registered in Quick directly.

Even with a working connection, the raw API is a poor fit for an AI agent:

- Responses contain dates as Unix epoch integers. Language models, especially smaller ones, often convert
  them to the wrong date.
- Responses carry many fields that are noise for the agent (internal flags, duplicated currency markers).
- Money-spending functions (registering, renewing, prolonging) would be callable without any cost check.

## The solution: an MCP proxy

AWS Quick includes an MCP client that connects to **remote MCP servers** over streamable HTTP and
registers each MCP tool as a Quick action. This project implements such a server and uses it as a proxy:

| Concern | Quick side (inbound) | aftermarket.pl side (outbound) |
|---|---|---|
| Protocol | MCP over streamable HTTP (`POST /mcp`) | RPC-style JSON over HTTPS |
| Authentication | OAuth 2.0 (Authorization Code + PKCE for chat, client credentials for Automate), validated by AgentCore Identity | HTTP Basic, credentials loaded from AWS Secrets Manager |
| Interface | Curated tools with JSON schemas and agent-oriented descriptions | One API function per tool |

Because the proxy sits in the middle, it can also shape the data for the agent:

- **Credential custody.** The aftermarket.pl API key never leaves AWS. Quick users only hold an OAuth
  token for the MCP server.
- **Deterministic timestamp enrichment.** Epoch fields get `<field>_iso` and `<field>_formatted`
  companions computed server-side in UTC. Tool descriptions tell the agent to use these fields.
- **Curated tool catalog.** Only selected API functions are exposed, each with a clear description.
- **Planned guardrails** for paid operations (cost preview plus signed confirmation token) and result
  projection (see [Features](#features)).

## Architecture

```mermaid
flowchart LR
    subgraph Quick["AWS Quick"]
        Chat["Chat / custom agent"]
        Automate["Automate workflow"]
    end

    IdP["OAuth IdP<br/>(Amazon Cognito or Entra ID)"]

    subgraph AgentCore["Bedrock AgentCore Runtime"]
        Auth["AgentCore Identity<br/>JWT validation"]
        MCP["MCP server container<br/>FastMCP, port 8000, /mcp"]
    end

    SM["AWS Secrets Manager<br/>aftermarket.pl API key"]
    API["aftermarket.pl API<br/>json.aftermarket.pl"]

    Chat -- "1. OAuth (PKCE)" --> IdP
    Automate -- "1. OAuth (client credentials)" --> IdP
    Quick -- "2. MCP request + Bearer JWT" --> Auth
    Auth -- "3. valid token" --> MCP
    MCP -- "4. GetSecretValue (cached)" --> SM
    MCP -- "5. HTTPS + HTTP Basic" --> API
```

Request path for a tool call:

1. Quick obtains a JWT from the identity provider.
2. Quick sends the MCP `tools/call` request with the JWT to the AgentCore Runtime invocation URL.
3. AgentCore Identity validates the token (issuer, signature, expiry, allowed client IDs) before the
   request reaches the container. The MCP server itself does not handle inbound tokens.
4. The server loads the aftermarket.pl key pair from Secrets Manager (in-process TTL cache).
5. The server calls the mapped aftermarket.pl function with HTTP Basic auth.
6. The aftermarket.pl response envelope (`ok`, `status`, `errtype`, `error`, `data`) is mapped to an MCP
   result or an MCP error, timestamps are enriched, and the result goes back to Quick.

Credentials and tokens are redacted from all logs.

## Repository structure

```text
domain-management/
├── .kiro/
│   └── specs/aftermarket-quick-mcp-server/
│       ├── requirements.md        # Requirements (21) with acceptance criteria
│       ├── design.md              # Architecture, components, correctness properties
│       └── tasks.md               # Milestone-based implementation plan and status
├── docs/
│   ├── aws-secret-setup.md        # Create the Secrets Manager secret; run locally
│   ├── cognito-inbound-auth-setup.md  # Cognito user pool + app clients for Quick
│   ├── entra-inbound-auth-setup.md    # Alternative IdP: Microsoft Entra ID
│   ├── tool-field-projections.md  # Planned per-tool output fields (keep-sets)
│   └── pricing-data-concerns.md   # Notes on presenting money fields to agents
├── infra/
│   └── cloudformation/
│       ├── ecr.yaml               # Stack A: ECR repository (scan on push, lifecycle)
│       └── runtime.yaml           # Stack B: IAM role, AgentCore Runtime + endpoint
├── scripts/
│   ├── deploy-ecr.sh              # Step 1: deploy the ECR stack
│   ├── build-push-image.sh        # Step 2: build ARM64 image, push to ECR
│   └── deploy-runtime.sh          # Step 3: deploy the runtime stack, print invocation URL
├── src/
│   └── aftermarket_mcp/
│       ├── __main__.py            # `python -m aftermarket_mcp` entrypoint
│       ├── server.py              # FastMCP server, tool registration, tools/call pipeline
│       ├── registry.py            # Tool catalog (ToolSpec/ParamSpec) and JSON-schema generation
│       ├── client.py              # aftermarket.pl client with HTTP Basic injection
│       ├── secrets.py             # Secrets Manager provider with TTL cache
│       ├── envelope.py            # Response envelope -> MCP result / error mapping
│       ├── timestamps.py          # Epoch -> *_iso / *_formatted enrichment
│       └── observability.py       # Structured logging with credential redaction
├── tests/
│   └── conftest.py                # Shared pytest fixtures
├── aftermarket-api-docs.md        # Reference copy of the aftermarket.pl API documentation
├── Dockerfile                     # Multi-stage ARM64 image, non-root, port 8000
├── LICENSE                        # MIT License
├── pyproject.toml                 # Package metadata and dependencies
└── README.md
```

## Features

Delivery follows three milestones defined in
[`tasks.md`](.kiro/specs/aftermarket-quick-mcp-server/tasks.md). Milestone 1 is a walking skeleton: one
tool deployed end to end so that the transport, authentication, credential handling, and Quick
integration are proven before more tools are added.

### Developed (Milestone 1)

- [x] FastMCP server in stateless streamable-HTTP mode on `0.0.0.0:8000`, path `/mcp`
  (AgentCore Runtime container contract)
- [x] Tool registry with JSON-schema generation for `tools/list`
- [x] `domain_list` tool (`/domain/list`), read-only
- [x] Secrets Manager integration with in-process caching and a credential-retrieval error that discloses
  no secret values
- [x] aftermarket.pl client with HTTP Basic auth injection
- [x] Response envelope mapping: `ok != 0` returns `data`, `ok == 0` returns an MCP error with `status`,
  `errtype`, and `error`
- [x] Deterministic timestamp enrichment (`*_iso` in ISO-8601 UTC, `*_formatted` human-readable), raw
  epochs preserved, nested objects supported
- [x] Structured logging with redaction of credentials, bearer tokens, and `Authorization` headers
- [x] ARM64 multi-stage Docker image running as a non-root user
- [x] Two CloudFormation stacks (ECR; IAM role + AgentCore Runtime + endpoint with a custom JWT authorizer)
- [x] Deploy scripts for ECR, image build/push, and runtime, printing the Quick invocation URL
- [x] Inbound OAuth setup guides for Amazon Cognito (user and service clients) and Microsoft Entra ID
- [x] Connector registered in AWS Quick, `domain_list` verified in Quick chat and Quick Automate
- [x] Example AWS Quick routine: weekly domain-expiry check that posts reminders to the Quick Feed

### Planned

**Milestone 1 follow-ups**

- [ ] Example Quick Automate workflow that calls `domain_list` unattended
- [ ] Custom Quick agent using `domain_list`, including a check with a smaller model that dates are read
  from the converted fields
- [ ] Automated test suite: smoke tests and property-based tests (Hypothesis) for the design's 14
  correctness properties

**Milestone 2: read-only breadth**

- [ ] Input validation for boolean, integer, float, string, and array-of-strings parameters (arrays
  accept comma, semicolon, or whitespace separators); missing parameters rejected before any outbound call
- [ ] Full error mapping: `Error_Balance` (402), `Error_Twofactor` (401), `Error_API_Limit` (502),
  `Error_API_Maintenance` / `Error_API` (503), `Error_Notfound` (404), `Error_Task_Parameter` (400),
  `Error_API_Authorization` / `Error_API_Permission` (500), `Error_Security` (403), the 405 family, and
  `Error_Check_Limit`, plus a secret refresh and single retry on authorization failure
- [ ] Response projection to a per-tool set of fields and monetary normalization (costs as non-negative
  values paired with currency, balances keep their sign, NET prices kept next to gross)
- [ ] Domain read tools: `domain_list_count`, `domain_get`, `domain_check`, `domain_price_get`,
  `domain_pricelist`, `domain_ns_get`, `domain_dns_list`, `domain_expires`, `domain_created`,
  `domain_authinfo`, `domain_autorenew_get`
- [ ] Order read tools: `order_list`, `order_list_count`
- [ ] `domain_expiring_list`: domains expiring within N days (default 30) with a server-computed
  `daysUntilExpiry`
- [ ] `account_balance`: composite of `/account/balance` and `/account/currency`
- [ ] `operation_list`: financial operations history for the last N days
- [ ] Cost-preview tools: `check_domain_renew`, `check_domain_reactivate`, `check_domain_contact_set`,
  `check_order_prolong`

**Milestone 3: write and paid operations**

- [ ] Signed, parameter-bound, short-lived confirmation token (HMAC)
- [ ] Two-step flow for paid operations: the first call returns a cost preview and a token; the commit
  happens only on a second call with a valid token and `confirm: true`
- [ ] Domain write tools: `domain_ns_set`, `domain_dns_add`, `domain_dns_remove`, `domain_autorenew_set`
- [ ] Paid domain tools: `domain_add`, `domain_renew`, `domain_reactivate`, `domain_contact_set`
- [ ] Order write tools: `order_resume`, `order_suspend`, `order_resign`, and paid `order_prolong`
- [ ] Integration tests for the auth boundary and the paid two-step flow

Each tool-set change requires a **Sync** of the connector in Quick (see below).

## Local development

Requirements: Python 3.12. For live tool calls you also need AWS credentials and the Secrets Manager
secret described in [`docs/aws-secret-setup.md`](docs/aws-secret-setup.md).

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest   # test tooling is set up; the test suite is still planned
```

Run the server locally:

```bash
export AWS_REGION=eu-central-1
export AFTERMARKET_SECRET_ID=aftermarket/api-credentials   # secret name or ARN
MCP_HOST=127.0.0.1 MCP_PORT=8123 .venv/bin/python -m aftermarket_mcp
```

`tools/list` works without AWS credentials; `tools/call` needs them. Test with the
[MCP Inspector](https://github.com/modelcontextprotocol/inspector) or with `curl`:

```bash
curl -s -X POST http://127.0.0.1:8123/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"domain_list","arguments":{}}}'
```

Run the container locally:

```bash
docker buildx build --platform linux/arm64 -t aftermarket-mcp:local --load .
docker run --rm -p 8000:8000 \
  -e AFTERMARKET_SECRET_ID=<secret-arn-or-name> \
  -e AWS_REGION=<region> \
  aftermarket-mcp:local
```

## Using the server locally in Claude, Kiro and other MCP clients

The server is a standard MCP server, so any MCP client that supports the streamable HTTP transport can
use it. AWS Quick is not required. Locally there is no AgentCore and no OAuth in front of the server.
The client talks to it directly, and the server still loads the aftermarket.pl key from Secrets Manager
using your own AWS credentials.

The server supports only the HTTP transport (no stdio), so the client does not start it. Start it
yourself first and keep the terminal open:

```bash
aws sso login                     # or any other way to get AWS credentials into this shell
export AWS_REGION=eu-central-1
export AFTERMARKET_SECRET_ID=aftermarket/api-credentials
MCP_HOST=127.0.0.1 MCP_PORT=8123 .venv/bin/python -m aftermarket_mcp
```

> Always set `MCP_HOST=127.0.0.1` locally. The default `0.0.0.0` is meant for the container and would
> let anyone on your network call your aftermarket.pl account without authentication.

The endpoint is `http://127.0.0.1:8123/mcp`. Register it in your client:

**Kiro.** Add the server to `.kiro/settings/mcp.json` (this workspace) or `~/.kiro/settings/mcp.json`
(all workspaces):

```json
{
  "mcpServers": {
    "aftermarket": {
      "url": "http://127.0.0.1:8123/mcp"
    }
  }
}
```

Kiro reconnects when the file is saved. The server then appears in the MCP Servers view of the Kiro panel.

**Claude Code:**

```bash
claude mcp add --transport http aftermarket http://127.0.0.1:8123/mcp
```

**Claude Desktop.** Its config file only launches local stdio servers, so use the
[`mcp-remote`](https://github.com/geelen/mcp-remote) bridge (requires Node.js). Edit
`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS or
`%APPDATA%\Claude\claude_desktop_config.json` on Windows, then restart Claude Desktop:

```json
{
  "mcpServers": {
    "aftermarket": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://127.0.0.1:8123/mcp"]
    }
  }
}
```

If Node.js is installed through nvm, Claude Desktop may not find `npx`. Use the absolute path printed
by `which npx` as `command`. Claude Desktop's **Add custom connector** option does not work with a local
server, because those connectors are reached from Anthropic's cloud and cannot see `127.0.0.1`.

**Other clients** (VS Code, Cursor, MCP Inspector and others): add a server with the HTTP / streamable
HTTP transport and the URL `http://127.0.0.1:8123/mcp`. For a client that only supports stdio, use the
`mcp-remote` command shown above.

To check the connection, ask the assistant something like *"List my aftermarket.pl domains and when
they expire"*. It should call `domain_list`. If the call fails:

- `You must specify a region` or a credential-retrieval error: `AWS_REGION`, `AFTERMARKET_SECRET_ID` or
  AWS credentials are missing in the terminal running the server, or the SSO session has expired.
- `Error_API_Authorization`: the key pair stored in the secret is wrong.
- Connection refused: the server is not running, or the port in the client config differs from
  `MCP_PORT`.

## Configuration

The server reads only non-secret configuration from the environment. The API key itself stays in
Secrets Manager.

| Variable | Default | Purpose |
|---|---|---|
| `AFTERMARKET_SECRET_ID` | (none) | Name or ARN of the Secrets Manager secret with the aftermarket.pl key pair |
| `AWS_REGION` / `AWS_DEFAULT_REGION` | boto3 default | Region of the secret |
| `LOG_LEVEL` | `INFO` | Set by the runtime stack, but not yet read by the server, which always logs at `INFO` |
| `MCP_HOST` | `0.0.0.0` | Bind host (local development only) |
| `MCP_PORT` | `8000` | Bind port (local development only) |
| `MCP_PATH` | `/mcp` | MCP endpoint path (local development only) |

The secret value is a JSON object: `{"public": "...", "secret": "..."}` (`api_key` / `api_secret` are
also accepted).

## Deployment to AWS

The scripts use your ambient AWS CLI credentials (environment variables, profile, or SSO) and never
handle credentials themselves. Run `<script> --help` for all options.

1. **Create the API key secret** in Secrets Manager:
   [`docs/aws-secret-setup.md`](docs/aws-secret-setup.md).
2. **Set up the OAuth identity provider** and note the discovery URL, client ID(s), and authorization and
   token URLs:
   [`docs/cognito-inbound-auth-setup.md`](docs/cognito-inbound-auth-setup.md) or
   [`docs/entra-inbound-auth-setup.md`](docs/entra-inbound-auth-setup.md).
3. **Deploy the ECR repository:**

   ```bash
   ./scripts/deploy-ecr.sh --region eu-central-1
   # prints RepositoryUri and RepositoryArn
   ```

4. **Build and push the ARM64 image:**

   ```bash
   ./scripts/build-push-image.sh --repository-uri "<RepositoryUri>" --region eu-central-1
   # prints ImageUri
   ```

5. **Deploy the AgentCore Runtime:**

   ```bash
   ./scripts/deploy-runtime.sh \
     --image-uri "<ImageUri>" \
     --ecr-repository-arn "<RepositoryArn>" \
     --secret-arn "<secret ARN>" \
     --idp-discovery-url "https://cognito-idp.<region>.amazonaws.com/<pool-id>/.well-known/openid-configuration" \
     --allowed-client-ids "<chat-client-id>,<service-client-id>" \
     --region eu-central-1
   # prints the invocation URL for AWS Quick
   ```

The invocation URL has the form:

```text
https://bedrock-agentcore.<region>.amazonaws.com/runtimes/<URL-encoded runtime ARN>/invocations?qualifier=DEFAULT
```

## Connecting the server in AWS Quick

Requirements: an AWS Quick Enterprise subscription, the invocation URL from the runtime deployment, and
the OAuth values from step 2 of the deployment.

1. In the AWS Quick console, choose **Customize**, open the **Connectors** tab, choose **Create**, then
   **Cloud connector**, and select **Model Context Protocol (MCP)**.
2. Fill in the integration details:
   - **Name**: for example `aftermarket.pl`
   - **MCP server endpoint**: the invocation URL printed by `deploy-runtime.sh`
   - **Connection type** and **Auth server connection type**: **Public network**
3. Choose **Next** and pick the authentication method:
   - **User authentication** (chat and custom agents): Client ID of the public Cognito app client, tick
     **Public OAuth client**, Authorization URL `https://<domain>.auth.<region>.amazoncognito.com/oauth2/authorize`,
     Token URL `https://<domain>.auth.<region>.amazoncognito.com/oauth2/token`, and Redirect URL
     `https://<quick-region>.quicksight.aws.amazon.com/sn/oauthcallback`. The redirect URL must also be
     registered as a callback URL on the app client.
   - **Service authentication** (Automate workflows): Client ID and Client secret of the confidential
     client, and the Token URL.
4. Choose **Create and continue**, sign in when prompted, and review the discovered actions
   (currently `domain_list`).
5. Share the connector with the users or groups who should use it.
6. Test it in chat, for example: *"List my domains on aftermarket.pl and when they expire."*

When the server's tool list changes after a redeploy, open the connector details page and choose
**Sync**. Quick does not refresh custom MCP connectors automatically.

Things to know:

- Every client ID that Quick uses must be listed in the runtime's `--allowed-client-ids`. A missing ID
  results in `401` from AgentCore.
- Leave `--allowed-audiences` empty for the service-authentication path; client-credentials tokens
  usually carry no `aud` claim.
- Quick registers at most 100 tools per MCP connection, and each MCP operation times out after 5 minutes.

Source: [AWS Quick user guide, Model Context Protocol (MCP) integration](https://docs.aws.amazon.com/quick/latest/userguide/mcp-integration.html).

## Example: weekly domain-expiry check with an AWS Quick routine

An AWS Quick **routine** can run an agent on a schedule. With the MCP connector in place, a routine can
check the aftermarket.pl domains every week and post a reminder to your Quick **Feed** when a domain is
about to expire. Routines run in the cloud, so the check runs even when your computer is off.

Requirement: the MCP connector is set up and authorized in AWS Quick as described in
[Connecting the server in AWS Quick](#connecting-the-server-in-aws-quick), and `domain_list` works
in chat.

### Create the routine from chat

You can create the routine with the default **Quick** agent in chat. Describe the schedule, the
instructions below, and that the result goes to your Feed, for example:

> Create a routine that runs every Monday at 9:00 and uses Aftermarket MCP and Feed Tools with these
> instructions: *(paste the instructions below)*

Answer any follow-up questions, check the confirmation, and optionally ask Quick to run a test. You can
later open and edit the routine in **Routines**, or change it with **Edit with chat**.

### Routine settings

| Setting | Value |
|---|---|
| Name | Aftermarket domain renewal check |
| Description | Checks my Aftermarket domains weekly and reminds me in the feed about upcoming expiries |
| Routine type | Schedule |
| Repeats | Weekly, Monday, at 09:00 |
| Runs asset | Quick (Default) |
| Uses | Aftermarket MCP (the MCP connector), Feed Tools |
| Instructions | See below |

The name in **Uses** is the name you gave the MCP connector when you created it.

### Instructions

```text
List all domains on my Aftermarket account. For each domain, use the server-provided
expires_iso/expires_formatted and deletion_iso fields (never compute dates from raw timestamps),
plus autorenew status and renewal price. Post a feed reminder for any domain expiring within the
next 60 days: importance "urgent" if within 14 days or already expired (before deletion date),
otherwise "important". Include domain name, expiry date (Europe/Warsaw), days left, whether
auto-renew is off, and renewal price with currency. If no domain expires within 60 days, post a
one-line "fyi" status summary listing each domain and its expiry date.
```

The instructions tell the agent to read the `*_iso` and `*_formatted` fields that the server adds.
This keeps the expiry dates correct, because the model never converts raw epoch values itself.

In the routine window you can turn the routine on or off with the toggle, start a run immediately with
the play button, and review past runs on the **Activity** tab.

Source: [AWS Quick user guide, Routines](https://docs.aws.amazon.com/quick/latest/userguide/working-with-routines.html).

## Reusing this pattern for another REST API

To put an MCP proxy in front of a different API that Quick cannot call directly:

1. Replace `client.py` with a client for the target API and its authentication scheme (API key header,
   Basic auth, request signing, and so on). Keep credentials in Secrets Manager.
2. Describe the exposed operations as `ToolSpec` entries in `registry.py`. Write descriptions for the
   agent, not for a developer.
3. Adapt `envelope.py` to the API's success and error format.
4. Add deterministic result shaping where models tend to make mistakes (dates, money, units).
5. Reuse the Dockerfile, CloudFormation templates, deploy scripts, and IdP setup without changes apart
   from names.

## Further documentation

| Document | Content |
|---|---|
| [`requirements.md`](.kiro/specs/aftermarket-quick-mcp-server/requirements.md) | Functional and security requirements |
| [`design.md`](.kiro/specs/aftermarket-quick-mcp-server/design.md) | Architecture, hosting decision, components, correctness properties |
| [`tasks.md`](.kiro/specs/aftermarket-quick-mcp-server/tasks.md) | Implementation plan and progress |
| [`docs/aws-secret-setup.md`](docs/aws-secret-setup.md) | Secrets Manager secret and local end-to-end run |
| [`docs/cognito-inbound-auth-setup.md`](docs/cognito-inbound-auth-setup.md) | Cognito user pool, public and confidential app clients, locking down sign-up |
| [`docs/entra-inbound-auth-setup.md`](docs/entra-inbound-auth-setup.md) | Microsoft Entra ID as the identity provider |
| [`docs/tool-field-projections.md`](docs/tool-field-projections.md) | Planned output fields per tool |
| [`docs/pricing-data-concerns.md`](docs/pricing-data-concerns.md) | Risks in presenting prices and balances to agents |
| [`aftermarket-api-docs.md`](aftermarket-api-docs.md) | aftermarket.pl API reference |

## AI transparency note

Parts of this repository were generated with AI tools. [Kiro](https://kiro.dev/), the AI-powered IDE,
was used to help write the specification (requirements, design, and implementation plan), the Python
source code, the CloudFormation templates, the deployment scripts, and the documentation, including
this README.

The project is based on a real-life case. All content was reviewed by an AWS architect.

## License

This project is licensed under the MIT License. See [`LICENSE`](LICENSE).
