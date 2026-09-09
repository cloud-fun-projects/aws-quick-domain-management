# Design Document

## Overview

The Aftermarket Quick MCP Server is a remote Model Context Protocol (MCP) server that bridges Amazon Quick to the aftermarket.pl domain-marketplace REST API. Quick speaks OAuth 2.0 and cannot send custom `Authorization` headers, while aftermarket.pl requires HTTP Basic authentication; the server resolves this mismatch by authenticating Quick with OAuth + PKCE inbound, and injecting HTTP Basic authentication outbound using a single shared API key pair held in AWS Secrets Manager.

The server exposes a curated, static set of first-class MCP tools (Domain Management read/write, Order Processing read/write, and four cost-preview `/check/*` tools). Every money-spending write (a Paid_Operation) is guarded by a cost-check-before-commit flow that surfaces a Cost_Preview and requires explicit User_Confirmation before the committing call is made. All aftermarket responses share a uniform JSON envelope (`ok`, `status`, `error`, `data`, `errtype`), which the server maps to MCP tool results and errors.

The server is implemented in Python using the Python MCP SDK (FastMCP) and the official aftermarket.pl Python client library, and is exposed over remote streamable HTTP transport. It is hosted on AWS Bedrock AgentCore Runtime, a managed service purpose-built to host MCP servers as containerized workloads, which also offloads inbound OAuth/JWT validation to its managed AgentCore Identity layer.

**Requirements coverage:** This overview frames Requirements 1–21. Detailed mappings appear per section below.

### Technology Stack

- **Language / runtime:** Python 3.12
- **MCP framework:** Python MCP SDK (FastMCP), configured for **stateless streamable HTTP** (`stateless_http=True`) and using its tool registration/discovery for `tools/list` and `tools/call`
- **Hosting target:** AWS Bedrock AgentCore Runtime (managed container host for MCP servers). The container exposes the MCP streamable-HTTP endpoint at `0.0.0.0:8000/mcp` (the default path for official MCP SDKs like FastMCP), listens on `0.0.0.0`, exposes port `8000`, and exposes `/mcp` as a `POST` endpoint supporting `tools/list` and `tools/call`
- **Transport mode:** stateless streamable HTTP. AgentCore Runtime requires stateless servers; the platform provides session isolation and automatically adds the `Mcp-Session-Id` header for connection continuity (stateful mode exists only for elicitation/sampling/progress notifications, which this server does not need)
- **Aftermarket client:** official `aftermarketpl` library (import/usage: `aftermarketpl.Client(...).send(...)`; wraps Basic-auth HTTP calls to `https://json.aftermarket.pl/`)
- **Secrets:** AWS Secrets Manager via `boto3`
- **Validation:** `pydantic` / `jsonschema` for input validation and JSON-schema generation
- **Inbound auth:** JWT/OAuth 2.0 bearer validation performed by the managed **AgentCore Identity** layer ahead of the MCP server (IdP discovery URL + allowed audiences/clients). Quick-side flows remain OAuth 2.0 Authorization Code + PKCE (S256), RFC 8707 Resource Indicators, and RFC 9728 Protected Resource Metadata

## Phased Delivery

The design below covers the complete feature (all 16 requirements). Delivery is sequenced incrementally as a **walking skeleton** followed by additive breadth, so that the transport, auth, credential, and Quick-integration plumbing is proven end-to-end before the catalog and the paid-operation flow are filled in. All shared infrastructure — MCP streamable-HTTP transport, inbound OAuth/JWT via AgentCore Identity, Secrets Manager credential retrieval + Basic-auth injection, the uniform envelope/error mapper, and the CloudFormation stack — is built once in Milestone 1 and inherited by every tool added later. Milestones 2–3 are therefore largely additive: new `ToolSpec` descriptors plus, for paid operations, the confirmation orchestrator.

### Milestone 1 — Walking skeleton (PRIORITY, build first)

A single working tool, **`domain_list`** (mapped to `/domain/list`), deployed on AgentCore Runtime via CloudFormation, with the full vertical slice wired end-to-end:

- MCP streamable-HTTP server (FastMCP, stateless) serving `POST /mcp` on `0.0.0.0:8000`.
- Inbound OAuth/JWT validated by AgentCore Identity.
- Secrets Manager retrieval + HTTP Basic-auth injection to `https://json.aftermarket.pl/domain/list`.
- Envelope success/error mapping.
- `tools/list` + `tools/call`.

**Goal:** register the MCP server as a connector in Amazon Quick and verify `domain_list` works in **both** Quick chat **and** a Quick Automate workflow.

This milestone deliberately **excludes** the cost-check/confirmation flow, all write/paid operations, input-validation breadth, and the rest of the catalog. It exists to prove the transport, auth, credential, and Quick-integration plumbing as fast as possible.

Timestamp enrichment is a small cross-cutting addition that applies from `domain_list` onward (its responses embed expiry epochs), so it is relevant to this milestone; it does not change the phased delivery structure.

*Primarily exercises Requirements 1 (`domain_list` only), 7, 9, 10, 11, 12, 14, and 16 (embedded expiry-epoch enrichment on `domain_list`).*

### Milestone 2 — Read-only breadth

Add the remaining Domain Management read tools and Order Processing read tools, plus the four `/check/*` cost-preview tools. Complete the full envelope/error-type mapping and input validation.

*Primarily exercises the rest of Requirement 1, and Requirements 3, 5, 7, 8, 13, 15.*

### Milestone 3 — Write + paid operations

Add the Domain Management write tools and Order Processing write tools, and enable the cost-check-before-commit + explicit-confirmation flow (signed confirmation token) for all Paid_Operations — including `402` `Error_Balance` and `401` `Error_Twofactor` handling.

*Primarily exercises Requirements 2, 4, 6.*

The phasing is a delivery sequence layered over the design; it removes no requirement, component, or catalog entry. Every requirement remains owned by the overall design and is in scope for the completed feature.

## Hosting Decision

The hosting question compares four options: **AWS Bedrock AgentCore Runtime**, **Fargate (behind an ALB)**, **API Gateway + Lambda**, and **AWS Lambda Function URL**. The deciding factors are the combination of streamable HTTP transport with an MCP session, inbound OAuth/JWT validation, and a documented Quick integration path.

### Analysis

**Streamable HTTP + MCP session.** The MCP streamable HTTP transport establishes a session (via the `Mcp-Session-Id` header) and can hold a long-lived response stream on which the server pushes messages. This favors a host that streams natively without proxy buffering and that handles session continuity cleanly.

- **AgentCore Runtime:** Purpose-built to host MCP servers as containerized workloads. It expects the container to expose the MCP streamable-HTTP endpoint at `0.0.0.0:8000/mcp` (the default for official MCP SDKs like FastMCP), listen on `0.0.0.0`, expose port `8000`, and serve `/mcp` as a `POST` endpoint supporting `tools/list` and `tools/call`. It requires **stateless** streamable-HTTP servers (`stateless_http=True`) and provides session isolation itself, automatically adding the `Mcp-Session-Id` header for connection continuity. Streaming is native (no proxy buffer, no 30-second cap), and the runtime scales to zero when idle.
- **Fargate + ALB:** A persistent container process holds the streamed response naturally. ALB supports long-lived HTTP connections with generous idle timeouts. A capable fit, but self-managed: container image lifecycle, task scaling, load balancer, and inbound token validation are all owned by the team, and there is always-on baseline cost.
- **API Gateway + Lambda:** HTTP API adds a proxy in front of Lambda. API Gateway imposes a 30-second integration timeout and buffers responses, which is hostile to long-lived streamed responses. This remains the weakest fit for streamable HTTP.
- **Lambda Function URL:** Supports response streaming, but each invocation is stateless and time-boxed (15-minute max), with no shared in-memory process across invocations. Long-lived session semantics are awkward and the per-request duration model fights the "hold a stream open" pattern.

**Inbound OAuth/JWT.** With Fargate or Lambda, inbound token validation (signature, issuer, audience, expiry) is a component the team must build and operate. AgentCore Runtime offloads this to the managed **AgentCore Identity** layer, which validates JWT/OAuth 2.0 bearer tokens against a configured IdP discovery URL with allowed audiences and allowed clients (and supports IAM SigV4 inbound), rejecting invalid/missing/expired tokens with `401` **before** requests reach the MCP server.

**Stateless requirement aligns with the confirmation design.** AgentCore Runtime's stateless requirement is not a burden here: the confirmation flow already uses a signed, parameter-bound `confirmation_token` rather than server-side pending state, so no session-scoped pending-confirmation table is required. The stateless convention reinforces this design.

**Documented Quick integration.** There is a first-party, documented AWS pattern for connecting an AgentCore Runtime-hosted MCP server to Amazon Quick (AWS ML blog "Connect an AgentCore Runtime hosted MCP server to Amazon Quick", and "Integrating AWS API MCP Server with Amazon Quick using Amazon Bedrock AgentCore Runtime"). Quick can connect directly to the AgentCore-hosted MCP server, optionally fronted by an **AgentCore Gateway** (JWT inbound, OAuth client outbound). The Gateway is an optional fronting layer, not required for this design.

**Deployment model.** Author with the MCP Python SDK (FastMCP); scaffold with the AgentCore CLI (`agentcore create --protocol MCP`; `agentcore deploy`) or deploy a prebuilt ECR container image. Deployment yields an agent runtime ARN; clients invoke via `https://bedrock-agentcore.<region>.amazonaws.com/runtimes/<encoded-arn>/invocations?qualifier=DEFAULT`. Network mode is **Public** for testing and **VPC** for production.

### Recommendation

**Use AWS Bedrock AgentCore Runtime as the primary host, with AWS Fargate behind an ALB as the fallback.**

Rationale, grounded in the requirements:
- Requirement 12 (remote streamable HTTP transport over a public endpoint) is satisfied natively: AgentCore Runtime serves streamable HTTP at `/mcp` with no API Gateway 30-second buffer and no awkward Lambda per-invocation session model.
- Requirement 11 (Quick-facing OAuth/PKCE) is largely offloaded to the managed AgentCore Identity layer, which validates inbound JWT/OAuth bearer tokens (signature, issuer, audience, expiry) against a configured IdP discovery URL and rejects unauthorized requests with `401` before dispatch — removing the need to hand-roll token validation.
- The confirmation orchestration (Requirement 6) is stateless by design (signed, parameter-bound tokens), which matches AgentCore Runtime's stateless requirement exactly; no external session store is needed.
- Secrets Manager remains the outbound-credential mechanism (Requirement 9); credential retrieval and caching run inside the container using the AgentCore Runtime execution role.
- A first-party documented Quick + MCP integration path reduces integration risk.

**Tradeoffs (stated honestly):** AgentCore Runtime is a newer, AWS-specific managed service, so it carries a shorter track record and some vendor lock-in. It also imposes container/transport conventions (`0.0.0.0:8000/mcp`, stateless streamable HTTP) — but the stateless convention aligns with the confirmation-token design rather than fighting it, so it is not a real burden. **Fargate + ALB is the fallback** for teams that prefer to avoid a newer AWS-specific service or need capabilities outside AgentCore's container model; it is a capable persistent-process host but requires self-managed inbound token validation, scaling, and load balancing. **API Gateway + Lambda is still not recommended** because its response buffering and 30-second timeout conflict directly with streamable HTTP. **Lambda Function URL** remains a weaker fallback: it can stream but forces session semantics into an awkward per-invocation model.

*Future option:* outbound credentials could later move from Secrets Manager to AgentCore Identity credential providers; this design retains Secrets Manager for the aftermarket.pl API key.

*Satisfies Requirement 12; supports Requirements 6, 9, 11.*

### Infrastructure as Code

All AWS resources for this system are defined and deployed with **AWS CloudFormation in YAML**. The deployment is grounded in the native first-party AgentCore resources, so no custom resources or wrappers are required for the runtime itself. The deployment is **split into two templates** so that the long-lived container registry and the frequently-changing runtime evolve independently:

- **`AWS::BedrockAgentCore::Runtime`** — the MCP server runtime. The properties this design uses:
  - `AgentRuntimeArtifact` — the container image in ECR holding the FastMCP MCP server, supplied via the `ImageUri` parameter (the already-pushed image).
  - `AuthorizerConfiguration` — inbound JWT/OAuth via `CustomJWTAuthorizer`: the IdP discovery URL plus allowed clients/audiences (RFC 8707 audience binding).
  - `ProtocolConfiguration` = `MCP`.
  - `NetworkConfiguration` — `Public` for test, `VPC` for production, driven by the `NetworkMode` parameter.
  - `EnvironmentVariables` — non-secret configuration, including the `AFTERMARKET_SECRET_ID` pointer, aftermarket base URL, and log level.
  - `RoleArn` — the execution role (below).
  - `Tags`.
- **`AWS::BedrockAgentCore::RuntimeEndpoint`** — the invocable endpoint qualifier for the runtime.

**Two-template split — CloudFormation-managed resources for this system:**

**Template A — ECR stack** (deployed first, rarely changes, long-lived infrastructure):

| Resource | CloudFormation type | Purpose |
|---|---|---|
| ECR repository | `AWS::ECR::Repository` | Stores the MCP server container image; scan-on-push enabled, lifecycle policy to expire old tags. Outputs `RepositoryUri` and `RepositoryArn` |

**Template B — Runtime stack** (deployed after the image is pushed; changes often with new image tags / auth tweaks):

| Resource | CloudFormation type | Purpose |
|---|---|---|
| AgentCore Runtime | `AWS::BedrockAgentCore::Runtime` | Hosts the MCP streamable-HTTP server (`0.0.0.0:8000/mcp`, stateless) |
| AgentCore Runtime Endpoint | `AWS::BedrockAgentCore::RuntimeEndpoint` | Invocable endpoint for Quick to connect |
| IAM execution role | `AWS::IAM::Role` | Scoped to `secretsmanager:GetSecretValue` on the single secret ARN, and to `ecr:BatchGetImage` / `ecr:GetDownloadUrlForLayer` on the ECR repository ARN passed in as a parameter |
| Inbound-auth authorizer | `AuthorizerConfiguration` (`CustomJWTAuthorizer`) on the Runtime | Cognito or other OIDC IdP discovery URL + allowed audiences/clients |

The Secrets Manager secret holding the aftermarket.pl API key pair (`public`, `secret`) is **not created** by either template; it is referenced by the `SecretArn` parameter on the runtime stack (Template B).

**Loose coupling by parameters, not Export/ImportValue.** The runtime stack (B) references the ECR repository through parameters rather than cross-stack exports: the deploy script reads `RepositoryUri` and `RepositoryArn` from Template A's outputs and passes them into Template B as the `ImageUri` (pushed image) and the ECR repository ARN parameter (used to scope the execution role's `ecr:BatchGetImage` / `ecr:GetDownloadUrlForLayer` permissions). Because there is no `Export`/`ImportValue` dependency, the two stacks stay independent and can be deleted in isolation.

**Deploy sequence: A → push image → B.** Splitting the templates removes the chicken-and-egg problem of a single stack (no placeholder image is ever needed): deploy Template A to create the repository, build and push the image, then deploy Template B referencing the pushed image. This linear flow also matches lifecycle boundaries — the repository is long-lived, while the runtime changes often with new image tags and auth adjustments — and it prevents a runtime redeploy from affecting the repository.

Templates are **modular and parameterized** — parameters for environment (`test`/`prod`), container image URI (`ImageUri`), ECR repository ARN, secret ARN (`SecretArn`), IdP discovery URL, allowed client IDs, and network mode (`NetworkMode`: `Public`/`VPC`) — so the same templates promote cleanly between environments and align with the phased delivery above (the Milestone 1 stacks are extended, not replaced, in later milestones).

CloudFormation was chosen for the maturity of first-party AgentCore resource coverage and team familiarity; Terraform (a native AgentCore resource is still on the provider roadmap, with `awscc`/community modules available today) and AWS CDK were considered.

*Supports Requirements 9, 11, 12.*

## Architecture

### Component Diagram

```
                         ┌──────────────────────────────────────────────────────┐
                         │                    Amazon Quick                        │
                         │              (chat + Automate, MCP client)             │
                         └───────────────┬───────────────────────┬──────────────┘
                                         │ OAuth 2.0 + PKCE       │ MCP over
                                         │ (S256, RFC 8707/9728)  │ streamable HTTP
                                         ▼                        ▼
   ┌──────────────────────────────────────────────────────────────────────────────┐
   │        AgentCore Identity (platform-managed inbound auth, ahead of MCP)         │
   │  - validates JWT / OAuth 2.0 bearer (signature, issuer, audience, expiry)       │
   │  - configured IdP discovery URL + allowed audiences + allowed clients           │
   │  - (also supports IAM SigV4 inbound); rejects invalid/missing/expired -> 401     │
   │  - optional AgentCore Gateway fronting layer (JWT inbound, OAuth client outbound)│
   └───────────────────────────────────┬────────────────────────────────────────────┘
                                        │ (only authorized requests pass through)
                                        ▼
   ┌───────────────────────────────────────────────────────────────────────────────┐
   │            MCP_Server  (container hosted on AWS Bedrock AgentCore Runtime)       │
   │            listens 0.0.0.0:8000, POST /mcp, stateless streamable HTTP            │
   │                                                                                 │
   │                                ┌──────────────────────────────────────────┐    │
   │                                │         MCP Transport Layer               │    │
   │                                │  - streamable HTTP endpoint (/mcp, POST)  │    │
   │                                │  - stateless (Mcp-Session-Id added by     │    │
   │                                │    the AgentCore Runtime platform)        │    │
   │                                │  - tools/list / tools/call dispatch       │    │
   │                                └───────────────┬──────────────────────────┘    │
   │                                                ▼                               │
   │                              ┌──────────────────────────────────┐               │
   │                              │        Tool Registry              │               │
   │                              │  - static tool definitions        │               │
   │                              │  - JSON-schema generation          │               │
   │                              │  - tool -> API function mapping     │              │
   │                              └───────────────┬──────────────────┘               │
   │                                              ▼                                    │
   │        ┌───────────────────┐   ┌──────────────────────────┐                     │
   │        │  Input Validator   │──▶│  Cost-Check / Confirmation │                    │
   │        │ - type coercion     │  │  Orchestrator              │                    │
   │        │ - required fields    │ │  - detects Paid_Operation   │                   │
   │        │ - array separators   │ │  - surfaces Cost_Preview    │                   │
   │        └───────────────────┘   │  - confirmation token store  │                  │
   │                                 └──────────────┬───────────────┘                 │
   │                                                ▼                                   │
   │        ┌──────────────────────────┐   ┌────────────────────────────┐             │
   │        │  Envelope + Error Mapper  │◀──│  Aftermarket API Client     │            │
   │        │  - ok!=0 -> data result    │  │  - Basic-auth injection      │           │
   │        │  - ok==0 -> MCP error       │ │  - base URL + fn append      │           │
   │        │  - errtype/status mapping   │ │  (official python library)   │           │
   │        └──────────────────────────┘   └───────────┬─────────────────┘            │
   │                                                     │                              │
   │        ┌──────────────────────────┐                │                              │
   │        │  Secrets Manager Integ.   │◀───────────────┘ (provides credentials)      │
   │        │  - fetch + cache + rotate  │                                             │
   │        └───────────┬──────────────┘                                              │
   └────────────────────┼─────────────────────────────────────────────────────────────┘
                        │                                    │
                        ▼                                    ▼
             ┌────────────────────┐              ┌──────────────────────────────┐
             │ AWS Secrets Manager │              │  aftermarket.pl REST API      │
             │  (API_Credentials)  │              │  https://json.aftermarket.pl/ │
             └────────────────────┘              └──────────────────────────────┘

   Cross-cutting: Observability / Logging (structured logs with credential redaction)
```

### Component Responsibilities

| Component | Responsibility | Requirements |
|---|---|---|
| AgentCore Identity (platform-managed inbound auth) | Validates inbound JWT/OAuth 2.0 bearer tokens (signature, issuer, audience, expiry) against a configured IdP discovery URL with allowed audiences/clients (also supports IAM SigV4 inbound); rejects invalid/missing/expired requests with `401` before any request reaches the MCP server or triggers an outbound call. **Configured, not hand-coded.** | 11 |
| MCP Transport Layer | Exposes MCP over **stateless** streamable HTTP at `POST /mcp` on `0.0.0.0:8000`; the AgentCore Runtime platform provides session isolation and adds `Mcp-Session-Id`; dispatches `tools/list`/`tools/call`; usable from Quick chat and Automate | 12, 14, 15 |
| Tool Registry | Holds the fixed set of curated tool definitions, generates JSON schemas, maps each tool to one aftermarket function | 1, 2, 3, 4, 5, 14, 15 |
| Input Validator | Validates/coerces parameters per documented data types, checks required params, handles array-of-strings separators | 13 |
| Cost-Check/Confirmation Orchestrator | Detects Paid_Operations, surfaces Cost_Preview, enforces explicit confirmation before committing | 5, 6 |
| Aftermarket API Client | Calls aftermarket functions with injected Basic auth against the base URL | 1, 2, 3, 4, 5, 10 |
| Envelope + Error Mapper | Maps the uniform envelope to MCP results (success) and errors (failure), including specific errtype/status mapping | 1, 7, 8 |
| Timestamp Enrichment | On successful results only, deterministically converts known Epoch_Timestamp fields to ISO-8601 UTC + human-readable Converted_Date fields alongside the raw value; leaves non-epoch/missing values untouched | 16 |
| Response Projection & Monetary Normalization | On successful results only, deterministically shapes the data before return: normalizes monetary values (cost/price forced non-negative and paired with currency, NET retained alongside gross, balance/running-balance keeps sign), then projects each result to the tool's Keep_Set (conditional fields only when non-empty). Runs after timestamp enrichment; error envelopes are untouched. `account_balance` is a **composite** (two API calls: `/account/balance` + `/account/currency`) | 17, 18 |
| Secrets Manager Integration | Retrieves (via the AgentCore Runtime execution role), caches, and handles rotation of API_Credentials; never leaks values | 9 |
| Observability / Logging | Structured logging with credential redaction | 9 |

### Request Flow (non-paid tool)

1. Quick sends an MCP `tools/call` request over streamable HTTP to the AgentCore Runtime endpoint with an OAuth/JWT bearer token.
2. AgentCore Identity validates the token (signature, issuer, audience, expiry) against the configured IdP discovery URL and allowed audiences/clients before the request reaches the MCP server. If invalid, missing, or expired, it rejects the request with `401`; the MCP server is never invoked and no outbound call is made.
3. Transport Layer (inside the container) dispatches the authorized request to the tool handler via the Tool Registry.
4. Input Validator validates and coerces parameters. On failure, an MCP error result is returned; no outbound call is made.
5. Aftermarket API Client fetches credentials (from Secrets cache), injects Basic auth, and calls the mapped function.
6. Envelope + Error Mapper converts the envelope: `ok != 0` returns `data`; `ok == 0` returns a mapped MCP error.
7. On success, the returned `data` passes through Timestamp Enrichment, which adds Converted_Date (`*_iso` / `*_formatted`) fields alongside any known Epoch_Timestamp values before the result is returned to Quick.

### Request Flow (Paid_Operation)

1. Steps 1–4 as above.
2. Orchestrator detects the tool is a Paid_Operation and inspects whether a valid confirmation token is present.
3. If absent: the orchestrator calls the corresponding `/check/*` cost-preview function, returns the Cost_Preview plus a `confirmation_token` to Quick, and withholds the committing call.
4. Quick surfaces the cost to the user and re-invokes the committing tool with `confirm: true` and the `confirmation_token`.
5. If a valid, unexpired token is present: the orchestrator calls the committing function and returns the mapped result.

## Components and Interfaces

Code examples use Python (the chosen implementation language).

### Tool Registry and JSON-Schema Generation

Each curated tool is declared as a static descriptor. Descriptors are the single source of truth for `listTools` (discovery) and for parameter validation. JSON schemas are generated from the parameter specs so that the tool list stays consistent for the duration of a Quick registration (Requirement 15).

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

class ParamType(Enum):
    BOOLEAN = "boolean"
    INTEGER = "integer"
    FLOAT = "float"
    STRING = "string"
    ARRAY_OF_STRINGS = "array_of_strings"

@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: ParamType
    required: bool
    description: str

@dataclass(frozen=True)
class ToolSpec:
    name: str                       # MCP tool name, e.g. "domain_check"
    api_function: str               # aftermarket function, e.g. "/domain/check"
    description: str
    params: tuple[ParamSpec, ...]
    is_paid: bool = False           # true for Paid_Operations
    check_function: Optional[str] = None  # e.g. "/check/domain/renew"
    # Response Projection & Monetary Normalization config (see that section):
    keep_set: tuple[str, ...] = ()          # curated output fields; single source of truth (Req 17)
    conditional_fields: frozenset = frozenset()  # Keep_Set fields kept only when non-empty (ns3/ns4/note/tags)
    money_spec: Optional["MoneySpec"] = None     # cost/price (force-positive) vs balance (keep-sign) + currency (Req 18)

def json_schema_for(tool: ToolSpec) -> dict:
    """Generate a JSON schema (input schema) for an MCP tool from its params."""
    props, required = {}, []
    for p in tool.params:
        props[p.name] = _json_type(p)      # maps ParamType -> JSON schema fragment
        if p.required:
            required.append(p.name)
    schema = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return schema
```

The registry exposes a fixed list; changing it requires a redeploy and an administrator reconnect/MCP synchronization in Quick (Requirement 15). The `listTools` handler returns each tool's name, description, and generated input schema (Requirements 1.3, 2.3, 3.3, 4.3, 5.3, 14.3).

*Satisfies Requirements 1, 2, 3, 4, 5, 14, 15.*

### Curated Tool Catalog (MVP)

| MCP tool | API function | Kind | Paid | Check function |
|---|---|---|---|---|
| domain_list | /domain/list | DM read | no | – |
| domain_list_count | /domain/list/count | DM read | no | – |
| domain_get | /domain/get | DM read | no | – |
| domain_check | /domain/check | DM read | no | – |
| domain_price_get | /domain/price/get | DM read | no | – |
| domain_pricelist | /domain/pricelist | DM read | no | – |
| domain_ns_get | /domain/ns/get | DM read | no | – |
| domain_dns_list | /domain/dns/list | DM read | no | – |
| domain_expires | /domain/expires | DM read | no | – |
| domain_created | /domain/created | DM read | no | – |
| domain_authinfo | /domain/authinfo | DM read | no | – |
| domain_autorenew_get | /domain/autorenew/get | DM read | no | – |
| domain_add | /domain/add | DM write | **yes** | (register – see note) |
| domain_renew | /domain/renew | DM write | **yes** | /check/domain/renew |
| domain_reactivate | /domain/reactivate | DM write | **yes** | /check/domain/reactivate |
| domain_ns_set | /domain/ns/set | DM write | no | – |
| domain_dns_add | /domain/dns/add | DM write | no | – |
| domain_dns_remove | /domain/dns/remove | DM write | no | – |
| domain_autorenew_set | /domain/autorenew/set | DM write | no | – |
| domain_contact_set | /domain/contact/set | DM write | **yes** (paid contact change) | /check/domain/contact/set |
| order_list | /order/list | OP read | no | – |
| order_list_count | /order/list/count | OP read | no | – |
| order_resume | /order/resume | OP write | no | – |
| order_suspend | /order/suspend | OP write | no | – |
| order_resign | /order/resign | OP write | no | – |
| order_prolong | /order/prolong | OP write | **yes** | /check/order/prolong |
| check_domain_renew | /check/domain/renew | cost preview | no | – |
| check_domain_reactivate | /check/domain/reactivate | cost preview | no | – |
| check_domain_contact_set | /check/domain/contact/set | cost preview | no | – |
| check_order_prolong | /check/order/prolong | cost preview | no | – |

Note on registration: the requirements list domain registration as a Paid_Operation (Requirement 6.5) but the four cost-preview tools (Requirement 5.1) do not include a registration check. The design surfaces the cost of a registration by using `/domain/check` (availability + price signal) as the preview step for `domain_add`; the two-step confirmation still applies. This is called out as a design decision, not an added `/check/*` tool, keeping cost-preview coverage limited to the four listed functions (Requirement 5.4).

*Satisfies Requirements 1.1, 2.1, 3.1, 4.1, 5.1, 5.4, 6.5.*

### Refined read tools (projected + monetary-normalized)

This refinement round adds Response_Projection and Monetary_Normalization (below) to five read tools and introduces three **new** tools into the catalog: `domain_expiring_list`, `account_balance`, and `operation_list`. The existing catalog rows above are unchanged; `domain_list` and `order_list` remain the same MCP tools mapped to the same functions, now with a declared Keep_Set. The per-field Keep_Sets are the single source of truth in `docs/tool-field-projections.md` (approved); the table below summarizes each tool's projection rather than duplicating every field.

Legend: `(date)` = timestamp enrichment adds `_iso`/`_formatted` companions (Req 16); `(abs)` = forced non-negative (Req 18.1); `*` = Conditional_Field, included only when non-empty (Req 17.3); `(keep-sign)` = balance retains its sign (Req 18.3).

| MCP tool | API function | New? | Keep_Set (summary — authoritative detail in `docs/tool-field-projections.md`) |
|---|---|---|---|
| `domain_list` | `/domain/list` | existing | `name`, `ext`, `status`, `source`, `registry`, `expires`(date), `deletion`(date), `added`(date), `autorenew`, `autorenewDays`, `ns1`, `ns2`, `ns3*`, `ns4*`, `renewalPrice` + `renewalPriceNet` + `renewalPriceCurrency`, `cost`(abs) + `costNet`(abs) + `costCurrency`, `note*`, `tags*` — information-rich |
| `domain_expiring_list` | `/domain/list` (filtered) | **NEW** | `name`, `ext`, `status`, `expires`(date), `deletion`(date), `autorenew`, `autorenewDays`, `renewalPrice` + `renewalPriceNet` + `renewalPriceCurrency`, plus server-computed `daysUntilExpiry` — renewal-focused. Param `days` (int, default 30); server-side filter keeps domains whose `expires` falls within the next N days (UTC) |
| `order_list` | `/order/list` | existing | **PROPOSED / unverified**: order id, domain/`name`, operation type, status, dates(date), `cost`(abs) + costNet(abs) + currency. Field names must be verified against a live `/order/list` response at implementation (Req 3 tool set unchanged) |
| `account_balance` | `/account/balance` + `/account/currency` | **NEW** | Composite of two API calls returning `{ balance, currency }`; `balance` **(keep-sign)** — force-positive rule does NOT apply |
| `operation_list` | `/operation/list` | **NEW** | **PROPOSED / unverified**: operation id, date(date), type/description, amount(abs) + net(abs) + currency, related domain, balance-after `(keep-sign)`. Param `days` (int, optional). Field names must be verified against a live `/operation/list` response at implementation |

`domain_expiring_list`, `account_balance`, and `operation_list` are **new tools added to the catalog** in this round. `domain_list` and `order_list` keep their existing catalog rows and mappings; only their output shaping (projection + normalization) is added.

**Computed field — `domain_expiring_list.daysUntilExpiry`.** Each returned item carries a server-computed `daysUntilExpiry` integer: the deterministic, UTC-based whole-day count from the current time to the item's `expires` Epoch_Timestamp. This follows the same "don't make the model compute dates" philosophy as timestamp enrichment — the server does the date arithmetic once, deterministically, rather than relying on the agent to derive days-to-expiry from an epoch (Requirement 19.3). The same server-side, UTC-based `expires`-within-N-days test drives the tool's filter (Requirement 19.1).

*Satisfies Requirements 17.5, 18.5, 19.1, 19.2, 19.3, 19.4, 19.5, 20.1, 20.2, 21.1, 21.2, 21.3, 21.4.*

### Inbound Authentication (AgentCore Identity, platform-provided)

Inbound OAuth 2.0 / JWT validation is **offloaded to the managed AgentCore Identity layer** rather than hand-coded in the server. AgentCore Identity sits ahead of the MCP server and validates each inbound bearer token — signature, issuer, audience, and expiry — against a configured IdP discovery URL, with an explicit list of allowed audiences and allowed clients (it also supports IAM SigV4 inbound). Invalid, missing, or expired tokens are rejected with `401` before the request reaches the container, so no outbound call can be made for an unauthorized request (Requirement 11.3).

This means the design **configures** inbound auth rather than implementing token validation:

- Configure the AgentCore Runtime inbound authorizer with the IdP discovery URL (Amazon Cognito or another OIDC IdP), the allowed audiences, and the allowed client IDs. AgentCore Identity performs the signature/issuer/audience/expiry checks (Requirement 11.3).
- On the Quick side, the OAuth flow remains Authorization Code + PKCE (S256); Quick obtains a bearer token from the configured IdP (Requirement 11.1). When Quick presents an RFC 8707 Resource Indicator, the token's audience is bound to this resource server, which AgentCore Identity validates via the allowed-audiences configuration (Requirement 11.2).
- RFC 9728 Protected Resource Metadata and, where applicable, PKCE/RFC 8707 concerns are those of the Quick-side client and the configured IdP; the previously custom authorizer component is no longer hand-rolled.

Configuration sketch (conceptual, not application code):

```text
AgentCore Runtime inbound auth (JWT/OAuth):
  discovery_url:     https://<idp>/.well-known/openid-configuration   # e.g. Cognito user pool
  allowed_audiences: [ "<this-resource-server-audience>" ]            # RFC 8707 binding
  allowed_clients:   [ "<quick-client-id>" ]
  # invalid / missing / expired token -> 401 before dispatch
```

Optionally, an **AgentCore Gateway** can front the runtime (JWT inbound, OAuth client outbound); it is not required for this design.

*Satisfies Requirement 11.*

### Aftermarket API Client with Basic-Auth Injection

The client wraps the official aftermarket.pl Python library, distributed on PyPI as `aftermarketpl` (`pip install aftermarketpl`; source fork: https://github.com/cloud-fun-projects/aftermarketpl-api-python). On each call it obtains the current `API_Credentials` (public, secret) from the Secrets integration and passes them to the library as `aftermarketpl.Client(api_key, api_secret)`, then dispatches the mapped function via `client.send(api_function, params)`. The library's `api_key`/`api_secret` pair maps directly onto the HTTP Basic credentials (public = username/login, secret = password) used against `https://json.aftermarket.pl/`; credentials remain sourced from the Secrets provider and are never hard-coded.

Because the library is ~7 years old and may not cover every function, the wrapper MUST also provide a **raw-HTTP fallback**: for any function the library cannot handle, it issues a direct HTTPS call to `https://json.aftermarket.pl/<function>` using HTTP Basic auth (public value as username, secret value as password), sending `params` as form or JSON and parsing the same uniform JSON envelope. The wrapper exposes a single internal interface — `call(api_function, params) -> Envelope` — regardless of whether the call is dispatched through the `aftermarketpl` library or the raw-HTTP fallback, so the rest of the server is unaffected; both paths return a normalized `Envelope`.

```python
import aftermarketpl

class AftermarketClient:
    BASE_URL = "https://json.aftermarket.pl/"

    def __init__(self, secrets: SecretsProvider):
        self._secrets = secrets

    def call(self, api_function: str, params: dict) -> "Envelope":
        creds = self._secrets.get()             # {public, secret}, cached
        try:
            # official library: api_key/api_secret map to Basic public/secret
            client = aftermarketpl.Client(creds.public, creds.secret)
            raw = client.send(api_function, params)   # POST base_url + api_function
        except Exception:
            # raw-HTTP fallback for functions the library cannot handle:
            # direct HTTPS POST to BASE_URL + api_function with HTTP Basic auth
            # (public = username, secret = password); params as form/JSON.
            raw = self._raw_send(creds, api_function, params)
        return Envelope.from_raw(raw)             # normalized envelope from either path
```

*Satisfies Requirements 10.1, 10.2; supports 1.2, 2.2, 3.2, 4.2, 5.2.*

### Secrets Manager Integration (caching and rotation)

Credentials are fetched from AWS Secrets Manager and cached in-process with a TTL. Rotation is handled by treating an authorization failure from aftermarket (`Error_API_Authorization`) as a cache-invalidation trigger: the provider re-fetches the current secret version and retries once. A background TTL refresh (e.g., 5–15 minutes) reduces the chance of using a stale secret after a scheduled rotation.

```python
class SecretsProvider:
    def __init__(self, secret_id: str, ttl_seconds: int = 600):
        self._secret_id, self._ttl = secret_id, ttl_seconds
        self._cache = None
        self._fetched_at = 0.0

    def get(self) -> "Credentials":
        if self._cache is None or self._expired():
            self._cache = self._fetch()          # boto3 get_secret_value (AWSCURRENT)
            self._fetched_at = now()
        return self._cache

    def invalidate(self):
        self._cache = None                       # forces refetch on next get()
```

- Retrieval from the Secrets_Store (Requirement 9.1); single shared pair for all calls (Requirement 9.2).
- On retrieval failure, the caller surfaces a credential-retrieval MCP error **without** disclosing credential values (Requirement 9.4).
- Cached values and errors never include secret values (Requirement 9.3).

Retrieval uses the **AgentCore Runtime execution role**, scoped to `secretsmanager:GetSecretValue` on the single secret ARN. Rotation notes: the long-lived container process benefits from in-process caching; the `AWSCURRENT`/`AWSPENDING` staging labels are respected by always reading `AWSCURRENT`, and the invalidate-on-auth-failure path covers the window immediately after a rotation flips the current version.

*Satisfies Requirement 9.*

### Cost-Check / Confirmation Orchestrator (confirmation flow design)

MCP tool calls are individually dispatched and the server does not rely on Quick holding conversational state between calls, so confirmation is represented explicitly with a **two-step tool pattern backed by a signed confirmation token** rather than hidden server session state. This is exactly what AgentCore Runtime's **stateless** streamable-HTTP requirement (`stateless_http=True`) calls for: because the confirmation token is signed and parameter-bound, no server-side pending-state table is needed, so the flow is correct on the stateless AgentCore Runtime host (and equally on the Fargate fallback).

**Two-step pattern:**

1. **Preview step.** A Paid_Operation tool invoked *without* a valid `confirmation_token` does not commit. The orchestrator calls the mapped `/check/*` function (or `/domain/check` for registration), then returns:
   - the Cost_Preview `data` (projected cost), and
   - a `confirmation_token` that binds the tool name and the exact validated parameters and carries a short expiry.
2. **Commit step.** The same tool invoked with `confirm: true` and the returned `confirmation_token` is committed only if the token is valid, unexpired, and its bound parameters match the current call.

```python
@dataclass
class Confirmation:
    tool: str
    params_hash: str      # hash of canonicalized validated params
    issued_at: float
    expires_at: float

def issue_token(tool: str, params: dict) -> str:
    payload = Confirmation(tool, hash_params(params), now(), now() + TTL)
    return sign(payload)          # HMAC with a server key; opaque to Quick

def check_token(token: str, tool: str, params: dict) -> bool:
    c = verify(token)             # signature + not expired
    return c and c.tool == tool and c.params_hash == hash_params(params)

def handle_paid(tool: ToolSpec, params: dict, token: Optional[str], confirm: bool):
    if confirm and token and check_token(token, tool.name, params):
        env = client.call(tool.api_function, params)     # commit
        return map_result(env)
    preview = client.call(tool.check_function, params)   # cost preview
    if preview.ok == 0:
        return map_error(preview)
    return {
        "requires_confirmation": True,
        "cost_preview": preview.data,
        "confirmation_token": issue_token(tool.name, params),
    }
```

- Surfaces the Cost_Preview before committing (Requirement 6.1).
- Requires User_Confirmation before the committing call (6.2) and withholds the committing call until confirmation is received (6.3).
- On confirmation, calls the committing function and returns `data` (6.4).
- Applies to registration, renewal, reactivation, paid contact change, and order prolong (6.5).

The signed token means no server-side pending-state table is strictly required; binding to `params_hash` prevents a confirmation from being reused for different parameters. The token is opaque to Quick and contains no credential material.

*Satisfies Requirements 5, 6.*

### Input Validator (validation strategy)

Validation runs after authorization and before any outbound call. For each provided parameter the validator checks it against the documented data type and coerces to the wire representation the aftermarket API expects (all values are transmitted as strings/JSON per the API docs):

| Documented type | Accepted inputs | Coercion / rule |
|---|---|---|
| boolean | `true`/`false`, `1`/`0`, `"true"`/`"false"` | `0` and `false` → false; all others → true |
| integer | string parseable as integer (`0`, `333`, `-10`) | reject `abc`, `1e3`, `0x2F`, `1.25` |
| float | string parseable as number (`1.20`); integers accepted | reject non-numeric |
| string | any string | pass through |
| array of strings | string separated by commas, semicolons, or whitespace; or a JSON array | split on `[,;\s]+`, trim empties |

```python
import re

def coerce_array_of_strings(value) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    parts = re.split(r"[,;\s]+", str(value).strip())
    return [p for p in parts if p]

def validate(tool: ToolSpec, params: dict) -> dict:
    validated = {}
    for spec in tool.params:
        if spec.name not in params or params[spec.name] in (None, ""):
            if spec.required:
                raise ValidationError(f"missing required parameter: {spec.name}")
            continue
        validated[spec.name] = _coerce(spec.type, params[spec.name])  # raises on bad type
    return validated
```

- Validates each provided parameter against its documented type (Requirement 13.1).
- Verifies every required parameter is present (13.2).
- On type failure or missing required param, returns an MCP error identifying the offending parameter and withholds the outbound call (13.3).
- Handles array-of-strings with comma/semicolon/whitespace separators (13.4).

*Satisfies Requirement 13.*

### Envelope + Error Mapper

Every aftermarket response is parsed into an `Envelope`. Mapping rules:

- `ok != 0` → return the `data` field to Quick as the tool result (Requirement 7.1).
- `ok == 0` → return an MCP error result that includes `status`, `errtype`, and `error` (Requirement 7.2), with specific errtype/status handling per the table below.

```python
@dataclass
class Envelope:
    ok: int
    status: int
    error: str
    data: object
    errtype: str

    @staticmethod
    def from_raw(raw: dict) -> "Envelope":
        return Envelope(raw.get("ok", 0), raw.get("status", 0),
                        raw.get("error", ""), raw.get("data"),
                        raw.get("errtype", ""))

def map_result(env: Envelope):
    if env.ok != 0:
        return env.data
    return map_error(env)
```

#### Error Mapping Table

| errtype | status | MCP error meaning surfaced to Quick | Requirement |
|---|---|---|---|
| `Error_Check_Limit` | 405 | Too many domains submitted for checking (check-limit) | 1.4 |
| `Error_Balance` | 402 | Insufficient account funds | 8.1 |
| `Error_Twofactor` | 401 | Twofactor authorization required | 8.2 |
| `Error_API_Limit` | 502 | Request limit exceeded | 8.3 |
| `Error_API_Maintenance` / `Error_API` | 503 | Maintenance / service condition | 8.4 |
| `Error_Notfound` | 404 | No matching object found | 8.5 |
| `Error_Task_Parameter` | 400 | Invalid parameter value | 8.6 |
| `Error_API_Authorization` | 500 | Authorization failure (no credential values disclosed) | 8.7, 9.3 |
| `Error_API_Permission` | 500 | Function not permitted for the API credentials | 8.8 |
| `Error_Security` | 403 | Operation not permitted on target object | 8.9 |
| 405 family (`Error_Domain_*`, `Error_Contact_*`, `Error_Host_*`, others) | 405 | Passthrough of `errtype` + `error` | 8.10 |
| any other `ok == 0` | any | Generic error including `status`, `errtype`, `error` | 7.2 |

The mapper redacts credential values in all error text (relevant for `Error_API_Authorization`), consistent with Requirement 9.3. `Error_API_Authorization` additionally triggers a Secrets cache invalidation and a single retry (see Secrets section).

On the **success path only** (`ok != 0`), the `data` returned by `map_result` is passed through the Timestamp Enrichment step (below) before it becomes the MCP tool result; error envelopes (`ok == 0`) are returned unchanged and never enriched.

*Satisfies Requirements 1.4, 7, 8; supports 9.3.*

### Timestamp Enrichment (deterministic epoch conversion)

The Aftermarket_API returns time-valued fields as Unix epoch integers (Epoch_Timestamp) — for example the scalar epoch from `/domain/expires`, `/domain/created`, `/future/expires`, `/future/created`, and `/time/get`, plus epoch fields embedded inside `/domain/get` and `/domain/list` style responses. During live agent testing a smaller model hallucinated wrong human dates from raw epochs while a larger model was correct; to make date handling reliable for Quick automation the server converts epochs **deterministically server-side** rather than relying on the agent to compute them (Requirement 16).

**What it does.** A deterministic enrichment step walks a successful result's `data` and, for each recognized epoch field, adds Converted_Date fields **alongside** the raw value — it never replaces the raw epoch. For a field named e.g. `expires` it adds:

- `expires_iso` — an ISO-8601 UTC date-time ending in `Z` (Requirement 16.1), and
- `expires_formatted` — a human-readable formatted date-time string (Requirement 16.2).

The original `expires` epoch is preserved unchanged (Requirement 16.3).

**Deterministic UTC conversion.** Conversion uses `datetime.datetime.fromtimestamp(value, tz=timezone.utc)`, so the output is locale- and timezone-independent and reproducible on any host (Requirement 16.7). The ISO value is emitted via `.isoformat()` normalized to end in `Z`; the formatted string is a fixed `strftime` pattern in UTC.

**Known-field set (single source of truth).** The recognized epoch field names are held in one configurable, extensible set/list and matched **case-insensitively**. It includes at least the scalar epoch returned by `/domain/expires`, `/domain/created`, `/future/expires`, `/future/created`, and `/time/get`, plus embedded epoch fields in `/domain/get` and `/domain/list` style responses (field names such as `expires`, `created`, `expire`, `expiration`, and similar) (Requirement 16.4). This set is the single place to extend as more timestamp-returning tools are added; nothing else needs to change.

**Robustness (no fabricated dates).** If a value is missing, `null`, or not integer-parseable as an epoch, the enrichment leaves the raw value unchanged and emits **no** converted field for it (Requirement 16.6). The walk handles both shapes the API returns:

- **Top-level scalar** `data` — e.g. `/domain/expires` returns just the epoch. When `data` is a bare scalar the tool's mapped field name is used as the key so `<field>_iso` / `<field>_formatted` can be attached to the enclosing result object.
- **Nested dict/list structures** — e.g. `/domain/list` returns arrays of dicts; the walk recurses into dict values and list elements, converting recognized keys wherever they appear.

**Placement in the pipeline.** Enrichment sits between the AftermarketClient/Envelope and the value returned to Quick. `map_result` returns `data` on success; the enrichment then transforms that `data`. It applies **only** to successful (`ok != 0`) results — error envelopes are unaffected (consistent with the Envelope + Error Mapper note above).

```python
import datetime
from datetime import timezone

# Single source of truth: recognized epoch field names (case-insensitive), extensible.
EPOCH_FIELDS = {"expires", "created", "expire", "expiration", "time", "date"}

def _to_converted(value):
    """Return (iso, formatted) for an integer-parseable epoch, or None otherwise."""
    try:
        epoch = int(value)          # rejects None, "", non-numeric, floats-as-text handled per policy
    except (TypeError, ValueError):
        return None
    dt = datetime.datetime.fromtimestamp(epoch, tz=timezone.utc)   # deterministic UTC
    iso = dt.isoformat().replace("+00:00", "Z")
    formatted = dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    return iso, formatted

def enrich_timestamps(data, fields=EPOCH_FIELDS):
    """Add <field>_iso / <field>_formatted alongside known epoch fields, never replacing raw."""
    lower = {f.lower() for f in fields}
    if isinstance(data, dict):
        out = dict(data)
        for key, val in data.items():
            if key.lower() in lower:
                conv = _to_converted(val)
                if conv is not None:                 # skip missing/null/non-epoch -> no fabricated date
                    out[f"{key}_iso"], out[f"{key}_formatted"] = conv
            else:
                out[key] = enrich_timestamps(val, fields)   # recurse into nested structures
        return out
    if isinstance(data, list):
        return [enrich_timestamps(item, fields) for item in data]
    return data                                      # bare scalar / non-container: unchanged here

def enrich_scalar_epoch(data, field_name, fields=EPOCH_FIELDS):
    """For tools whose data is a bare epoch scalar (e.g. /domain/expires): wrap with converted fields."""
    if field_name.lower() in {f.lower() for f in fields}:
        conv = _to_converted(data)
        if conv is not None:
            iso, formatted = conv
            return {field_name: data, f"{field_name}_iso": iso, f"{field_name}_formatted": formatted}
    return data
```

The tool handler (in `server.py`) applies enrichment to the value `map_result` returns on success:

```python
def handle_tool(tool: ToolSpec, params: dict):
    env = client.call(tool.api_function, params)
    result = map_result(env)                 # data on success, mapped error on failure
    if env.ok != 0:                          # enrich successful results only
        # scalar-epoch tools (e.g. domain_expires) name their epoch field explicitly;
        # structured tools (domain_get / domain_list) recurse over dict/list data.
        if tool.epoch_scalar_field:
            result = enrich_scalar_epoch(result, tool.epoch_scalar_field)
        else:
            result = enrich_timestamps(result)
    return result
```

This keeps the enrichment consistent with the existing `envelope.py` (`Envelope`, `map_result`) and the `server.py` tool handler: `map_result` is unchanged, and enrichment is a thin, additive transform applied to its successful output.

**Tool-description guidance.** MCP tool descriptions for timestamp-returning tools MUST instruct the agent to use the server-provided `*_iso` / `*_formatted` fields and to never compute dates from the raw epoch (Requirement 16.5). This guidance is carried in the registry `ToolSpec` descriptions for those tools (e.g. `domain_expires`, `domain_created`, `domain_get`, `domain_list`, and the `/future/*` and `/time/get` tools when added), so discovery (`listTools`) surfaces it to Quick.

*Satisfies Requirement 16.*

### Response Projection & Monetary Normalization (deterministic result shaping)

Two deterministic "shape the successful data" steps run **after** timestamp enrichment and **before** the result is returned to Quick. They apply **only** to successful results (`ok != 0`); error envelopes are returned unshaped, exactly like timestamp enrichment. The full success-path pipeline order is:

```
map_result (data on success) -> timestamp enrichment -> monetary normalization -> response projection -> return
```

Like timestamp enrichment, this is a **cross-cutting decision every current and future tool follows**: each tool declares its Keep_Set and monetary config once, and the two shaping steps are applied uniformly. The authoritative per-tool field detail lives in `docs/tool-field-projections.md` (approved); this section describes the mechanism, not every field.

**Response projection (Requirement 17).** Each tool declares a **Keep_Set** — a curated field list that is the single source of truth for that tool's output. A `project(data, keep_set, conditional)` step reduces each result object to its Keep_Set, dropping every other field. Conditional fields (e.g. `ns3`/`ns4`/`note`/`tags`) are included only when non-empty (Requirement 17.3). Projection works over the tool's data shape: a single object is projected directly; a list of objects is projected per item (recurse). Timestamp-enrichment companions (`<field>_iso`/`<field>_formatted`) for kept date fields are retained. The Keep_Sets are specified in `docs/tool-field-projections.md`; the registry `ToolSpec` carries each tool's `keep_set` + `conditional_fields` (see Tool Registry). On the success path, projection runs **last** so it operates over the already-enriched, already-normalized object (Requirements 17.1, 17.2). `order_list` uses its Keep_Set without changing the Requirement 3 tool set (Requirement 17.5).

**Monetary normalization (Requirement 18).** A `normalize_money(data, spec)` step, driven by a small per-tool `MoneySpec`, applies:

- **cost/price fields** are converted to absolute (non-negative) values — the API returns some as negatives (e.g. `cost = -115.62`) (Requirement 18.1);
- each amount is kept **paired with its currency field** (Requirement 18.2);
- **NET** price fields are **retained alongside** their gross counterparts (e.g. `renewalPriceNet` beside `renewalPrice`, `costNet` beside `cost`) (Requirement 18.4);
- **balance / running-balance** fields **preserve their sign** — they are not forced positive, because a negative balance is meaningful (amount owed) (Requirement 18.3).

The `MoneySpec` per tool lists which fields are cost/price (force-positive), which are balance (keep-sign), and which currency field pairs with each amount. `order_list` and `operation_list` apply normalization per `docs/tool-field-projections.md` (Requirements 18.5, 21.3); `account_balance`'s `balance` is keep-sign (Requirement 20.2).

```python
from dataclasses import dataclass, field

@dataclass(frozen=True)
class MoneySpec:
    positive_fields: frozenset = frozenset()   # cost/price -> abs() (e.g. cost, costNet, renewalPrice, amount)
    keep_sign_fields: frozenset = frozenset()  # balance / running-balance -> sign preserved
    currency_fields: frozenset = frozenset()   # currency fields kept paired with amounts

def normalize_money(data, spec: MoneySpec):
    """Force cost/price fields non-negative; leave balance fields' sign intact; keep currency paired.
    Success-path only; recurses into nested dicts/lists like enrich_timestamps."""
    if isinstance(data, dict):
        out = {}
        for key, val in data.items():
            if key in spec.positive_fields and isinstance(val, (int, float)):
                out[key] = abs(val)                    # cost/price -> non-negative (Req 18.1)
            elif key in spec.keep_sign_fields:
                out[key] = val                         # balance -> preserve sign (Req 18.3)
            else:
                out[key] = normalize_money(val, spec)  # recurse; currency fields pass through paired (18.2)
        return out
    if isinstance(data, list):
        return [normalize_money(item, spec) for item in data]
    return data

def project(data, keep_set, conditional=frozenset()):
    """Reduce each result object to its Keep_Set; conditional fields kept only when non-empty (Req 17.3).
    Single object -> project directly; list -> project per item (recurse)."""
    if isinstance(data, list):
        return [project(item, keep_set, conditional) for item in data]
    if isinstance(data, dict):
        out = {}
        for key in data:
            base = key.rsplit("_iso", 1)[0].rsplit("_formatted", 1)[0]  # keep enrichment companions of kept fields
            keep_field = key in keep_set or base in keep_set
            if not keep_field:
                continue
            val = data[key]
            if (key in conditional or base in conditional) and _is_empty(val):
                continue                                # conditional field empty -> omit (Req 17.3)
            out[key] = val
        return out
    return data                                         # bare scalar (e.g. account_balance already wrapped)

def _is_empty(v):
    return v is None or v == "" or v == [] or v == {}
```

The tool handler (in `server.py`) chains the two new steps after enrichment on the success path, extending the handler shown in the Timestamp Enrichment section:

```python
def handle_tool(tool: ToolSpec, params: dict):
    env = client.call(tool.api_function, params)
    result = map_result(env)                       # data on success, mapped error on failure
    if env.ok != 0:                                # shape successful results only; errors untouched
        # 1) timestamp enrichment (existing)
        if tool.epoch_scalar_field:
            result = enrich_scalar_epoch(result, tool.epoch_scalar_field)
        else:
            result = enrich_timestamps(result)
        # 2) monetary normalization (Req 18)
        if tool.money_spec:
            result = normalize_money(result, tool.money_spec)
        # 3) response projection (Req 17) — runs last, over enriched+normalized data
        if tool.keep_set:
            result = project(result, tool.keep_set, tool.conditional_fields)
    return result
```

This stays consistent with the existing `envelope.py` (`Envelope`, `map_result`) and `server.py` handler: `map_result` is unchanged, and both steps are thin, additive, success-path-only transforms — the same shape as timestamp enrichment. `account_balance` is the one composite: its handler calls both `/account/balance` and `/account/currency`, assembles `{ balance, currency }` (balance keep-sign), and skips the force-positive rule for `balance`.

*Satisfies Requirements 17, 18; supports 19.4, 19.5, 20.1, 20.2, 21.3.*

### Observability / Logging with credential redaction

Structured JSON logs are emitted for each request: tool name, validated parameter *keys* (not sensitive values), outcome, `status`/`errtype` on error, and latency. A redaction filter guarantees:

- API_Credentials (public and secret) are never logged (Requirement 9.3).
- OAuth bearer tokens and confirmation tokens are redacted.
- Basic `Authorization` header values are never logged.

```python
REDACT_KEYS = {"authorization", "password", "secret", "public", "token",
               "confirmation_token", "api_key"}

def redact(record: dict) -> dict:
    return {k: ("***" if k.lower() in REDACT_KEYS else v) for k, v in record.items()}
```

*Satisfies Requirement 9.3; supports operability across all requirements.*

## Data Models

### Envelope
`{ ok: int, status: int, error: str, data: any, errtype: str }` — the uniform aftermarket response (Response_Envelope).

### Credentials
`{ public: str, secret: str }` — the single shared API key pair; sourced from Secrets Manager; never serialized to Quick or logs.

### ToolSpec / ParamSpec
Static descriptors defining the curated tool catalog and driving JSON-schema generation and validation (see Tool Registry). Each `ToolSpec` also carries its `keep_set`, `conditional_fields`, and `money_spec` for result shaping.

### MoneySpec
`{ positive_fields: set, keep_sign_fields: set, currency_fields: set }` — per-tool monetary config driving Monetary_Normalization: which fields are cost/price (forced non-negative), which are balance/running-balance (sign preserved), and which currency fields stay paired with amounts (see Response Projection & Monetary Normalization).

### Account balance composite result
`{ balance: number, currency: str }` — the `account_balance` tool's assembled result from `/account/balance` (bare number, sign preserved) + `/account/currency`.

### Confirmation
`{ tool: str, params_hash: str, issued_at: float, expires_at: float }` — bound inside a signed, opaque `confirmation_token`.

### MCP Tool Result / Error
- Success: the aftermarket `data` value.
- Error: `{ status, errtype, error }` plus a human-readable message; for Paid_Operation previews: `{ requires_confirmation: true, cost_preview, confirmation_token }`.

## Error Handling

- **Authorization errors (inbound):** missing/invalid/expired OAuth or JWT → rejected with `401` by the managed AgentCore Identity layer before dispatch, so the MCP server is never invoked and no outbound call is made (Req 11.3).
- **Validation errors:** bad type / missing required param → MCP error identifying the parameter, no outbound call (Req 13.3).
- **Credential retrieval errors:** Secrets fetch fails → MCP error identifying credential-retrieval failure, no values disclosed (Req 9.4).
- **Aftermarket envelope errors:** `ok == 0` → mapped per the error table (Req 7, 8).
- **Balance / twofactor as first-class outcomes:** `Error_Balance` (402) and `Error_Twofactor` (401) return distinct, actionable MCP errors (Req 8.1, 8.2).
- **Auth failure recovery:** `Error_API_Authorization` invalidates the secrets cache and retries once before surfacing an error.

## Security Considerations

- **Credential isolation:** API_Credentials live only in Secrets Manager and the server's in-memory cache; never returned to Quick, never logged (Req 9.1–9.4).
- **Inbound auth:** validated by the managed AgentCore Identity layer (JWT/OAuth 2.0 bearer — signature, issuer, audience, expiry — against a configured IdP discovery URL with allowed audiences/clients; IAM SigV4 also supported), rejecting invalid/missing/expired tokens with `401` before dispatch. Quick-side OAuth uses PKCE (S256); RFC 8707 Resource Indicator audience binding is enforced through the allowed-audiences configuration (Req 11).
- **Network mode:** Public network mode is used for testing; **VPC network mode is used for production** to keep the runtime off the public internet path where required.
- **Least privilege:** the **AgentCore Runtime execution role** is scoped to `secretsmanager:GetSecretValue` on the single secret ARN.
- **Transport:** HTTPS end-to-end; outbound Basic auth only ever sent to `https://json.aftermarket.pl/` (Req 10.2).
- **Confirmation integrity:** confirmation tokens are HMAC-signed and parameter-bound, preventing replay against different parameters (Req 6).
- **Untrusted input:** all Quick-supplied parameters are validated/coerced before outbound use (Req 13); no parameter is used to construct the outbound function path (path comes from the static registry).
- **Log hygiene:** redaction filter strips secrets, tokens, and auth headers (Req 9.3).

## Testing Strategy

**Dual approach:** property-based tests for universal logic (validation, array parsing, envelope mapping, token binding) and example/integration tests for specific behaviors and external wiring.

- **Property tests** (≥100 iterations each): input type validation and coercion, array-of-strings separator handling, envelope→result/error mapping across all `ok`/`errtype` combinations, confirmation-token round-trip and parameter binding, timestamp-enrichment round-trip (known epoch fields, scalar and nested, plus non-epoch/missing values producing no converted field), response-projection + monetary-normalization on successful results (output contains only Keep_Set fields with conditional fields present only when non-empty, cost/price fields non-negative and paired with currency, balance fields sign-preserved, and error results returned unshaped), and `domain_expiring_list` filter + `daysUntilExpiry` correctness (only domains with `expires` within N UTC days are returned, and `daysUntilExpiry` equals the deterministic UTC days-to-expiry). Tagged `Feature: aftermarket-quick-mcp-server, Property {n}`.
- **Example / unit tests:** each error-type row in the mapping table with a representative envelope; missing-required-parameter cases; credential-retrieval-failure path.
- **Integration tests (1–3 examples, mocked aftermarket + Secrets):** rejection of unauthorized requests at the inbound-auth boundary (AgentCore Identity configuration; validated in a local harness by asserting no dispatch/outbound call occurs for a missing/invalid token); Basic-auth header injection; Paid_Operation two-step flow (preview then commit); `tools/list` returns the fixed catalog.
- **Smoke tests:** container starts, listens on `0.0.0.0:8000`, and serves stateless streamable HTTP at `POST /mcp`; inbound-auth configuration (discovery URL, allowed audiences/clients) is present; secrets loadable at startup.

External services (aftermarket API, Secrets Manager, OAuth authorization server) are mocked; PBT targets the server's own logic, not third-party behavior.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Success envelope yields data result

*For any* aftermarket Response_Envelope with a nonzero `ok`, mapping it to an MCP tool result produces exactly the envelope's `data` value.

**Validates: Requirements 1.2, 2.2, 3.2, 4.2, 5.2, 7.1**

### Property 2: Error envelope yields an error carrying status, errtype, and error

*For any* Response_Envelope with `ok == 0`, the mapped MCP result is an error result that includes the envelope's `status`, `errtype`, and `error` values, and for any `errtype` listed in the error-mapping table the error surfaces that entry's category.

**Validates: Requirements 1.4, 7.2, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10**

### Property 3: Tool schemas describe name, description, and parameters

*For any* tool in the curated catalog, the generated JSON schema includes the tool name and description and defines an input property for every parameter spec, marking exactly the required parameters as required.

**Validates: Requirements 1.3, 2.3, 3.3, 4.3, 5.3, 14.3**

### Property 4: Paid operations never commit without a valid confirmation token

*For any* Paid_Operation invocation, when no valid parameter-bound confirmation token is present the server calls only the cost-preview function and returns the Cost_Preview plus a confirmation token (never the committing function); when a valid, unexpired token bound to the same parameters is present the server calls the committing function and returns its `data`.

**Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5**

### Property 5: Confirmation token round-trip and parameter binding

*For any* Paid_Operation tool and validated parameter set, a freshly issued confirmation token verifies successfully for that same tool and parameters, and fails verification for any different tool or any altered parameter set.

**Validates: Requirements 6.2, 6.3**

### Property 6: Input validation accepts well-typed values and rejects the rest without calling out

*For any* parameter and value, the validator accepts the value when it conforms to the documented data type (boolean, integer, float, string, array of strings) and, when a value fails type validation or a required parameter is absent, returns an error that identifies the offending parameter and makes no outbound call to the Aftermarket_API.

**Validates: Requirements 13.1, 13.2, 13.3**

### Property 7: Array-of-strings parsing is separator-invariant

*For any* list of non-empty string tokens, joining the tokens with commas, semicolons, or whitespace and then parsing the result produces the same list of tokens.

**Validates: Requirements 13.4**

### Property 8: Outbound requests are well-formed with injected Basic auth

*For any* MCP tool that reaches the Aftermarket API Client, the outbound HTTP request targets `https://json.aftermarket.pl/` with the tool's mapped function name appended and carries HTTP Basic authentication built from the API_Credentials public value as login and secret value as password.

**Validates: Requirements 10.1, 10.2**

### Property 9: Unauthorized requests are rejected with no outbound call

*For any* MCP request lacking a valid OAuth/JWT authorization, the request is rejected at the inbound-auth boundary (the managed AgentCore Identity layer returns `401`), so the MCP server is not dispatched and no call is made to the Aftermarket_API.

**Validates: Requirements 11.3**

### Property 10: Credentials never appear in results, errors, or logs

*For any* tool invocation and its produced outputs (tool result, error result, and emitted log records), the API_Credentials public and secret values do not appear.

**Validates: Requirements 9.3, 8.7**

### Property 11: Every curated tool is discoverable

*For any* tool in the fixed catalog, it appears in the `listTools` response and is invocable via `callTool`.

**Validates: Requirements 14.3, 15.1**

### Property 12: Timestamp enrichment round-trips known epochs and never fabricates dates

*For any* successful result value and any known epoch field within it (whether a top-level scalar or embedded in nested dicts/lists): if the field's value is an integer-parseable Epoch_Timestamp, enrichment adds an ISO-8601 UTC string (ending in `Z`) and a human-readable formatted string alongside the field, the ISO string parses back to the exact same instant (round-trip), and the original raw epoch value is preserved unchanged; and if the value is missing, null, or not integer-parseable, enrichment adds no converted field for it and leaves the raw value unchanged.

**Validates: Requirements 16.1, 16.2, 16.3, 16.6, 16.7**

*Note: Requirements 16.4 (the known epoch field set) and 16.5 (tool-description guidance) are covered by the configurable field-set (single source of truth) and the timestamp-returning tools' `ToolSpec` descriptions in the design, rather than by a universal property.*

### Property 13: Successful results are projected and monetary-normalized; errors are returned unshaped

*For any* successful tool result (`ok != 0`), the returned object contains only the tool's Keep_Set fields (each Conditional_Field present only when its value is non-empty), every cost/price field is non-negative and accompanied by its currency field, and every balance / running-balance field preserves its original sign; and *for any* error result (`ok == 0`), the result is returned unshaped (neither projected nor monetary-normalized).

**Validates: Requirements 17.1, 17.2, 17.3, 18.1, 18.2, 18.3, 18.4**

### Property 14: Expiring-list filtering and days-until-expiry are correct and UTC-deterministic

*For any* set of domains and any window `days` (defaulting to 30), the `domain_expiring_list` result includes exactly those domains whose `expires` Epoch_Timestamp falls within the next `days` days from the current time in UTC, and each returned item's `daysUntilExpiry` equals the deterministic UTC whole-day count from the current time to that item's `expires`.

**Validates: Requirements 19.1, 19.3**
