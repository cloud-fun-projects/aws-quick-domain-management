# Implementation Plan: Aftermarket Quick MCP Server

## Overview

The implementation is sequenced as a **walking skeleton first, then additive breadth**, exactly matching the design's "Phased Delivery" section. Milestone 1 builds a single tool (`domain_list`) end-to-end — FastMCP stateless streamable HTTP, Secrets Manager + Basic-auth injection, envelope mapping, containerization, CloudFormation deployment on AgentCore Runtime, inbound OAuth/JWT, and Quick registration verified in **both** chat and Automate. All shared plumbing is built once here and inherited by later milestones. Milestone 2 adds read-only breadth (remaining read tools + four `/check/*` previews, full error mapping, full input validation). Milestone 3 adds write + paid operations with the signed confirmation-token two-step flow.

Implementation language: **Python 3.12** (chosen in the design; no language selection needed).

Tasks marked `[MANUAL]` require console/manual steps and may need the user (Quick connector registration, Cognito/OIDC setup, and chat/Automate verification). Coding agents should prepare all artifacts and instructions for these steps.

Property-based tests reference the 14 Correctness Properties in the design and are tagged `Feature: aftermarket-quick-mcp-server, Property {n}`.

## Tasks

---

## MILESTONE 1 — Walking skeleton (BUILD FIRST)

Single tool `domain_list` (`/domain/list`), deployed on AgentCore Runtime via CloudFormation, verified in Quick chat AND Quick Automate. Excludes: cost-check/confirmation, write/paid ops, full validation breadth, rest of catalog.

- [x] 1. Scaffold Python 3.12 project and FastMCP stateless server
  - [x] 1.1 Create project structure and dependencies
    - Create Python 3.12 project layout (`src/aftermarket_mcp/`, `tests/`, `pyproject.toml`)
    - Add dependencies: MCP Python SDK (FastMCP), `aftermarketpl-api-python`, `boto3`, `pydantic`/`jsonschema`
    - Configure test tooling (pytest + a property-based testing library such as Hypothesis)
    - _Requirements: 12.1_

  - [x] 1.2 Implement FastMCP stateless streamable-HTTP server entrypoint
    - Configure FastMCP with `stateless_http=True`, listen on `0.0.0.0:8000`, serve `POST /mcp`
    - Wire `tools/list` and `tools/call` dispatch
    - _Requirements: 12.1, 12.2, 14.3, 15.1_

  - [ ]* 1.3 Write smoke test that the server starts and serves /mcp
    - Assert the container/app listens on `0.0.0.0:8000` and responds to `POST /mcp` for `tools/list`
    - _Requirements: 12.1, 12.2_

- [x] 2. Minimal Tool Registry with `domain_list` and schema generation
  - [x] 2.1 Implement ToolSpec/ParamSpec descriptors and JSON-schema generation
    - Implement `ParamType`, `ParamSpec`, `ToolSpec` dataclasses and `json_schema_for(tool)`
    - Register the single `domain_list` ToolSpec mapped to `/domain/list` with its params
    - Return name, description, and generated input schema from `listTools`
    - _Requirements: 1.1, 1.3, 14.3, 15.1_

  - [ ]* 2.2 Write property test for tool schema generation
    - **Property 3: Tool schemas describe name, description, and parameters**
    - **Validates: Requirements 1.3, 14.3** (M1 scope: only `domain_list` present; the remaining schema requirements 2.3, 3.3, 4.3, 5.3 are re-covered when those tools are added in tasks 16–18 and 23–24)
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 3`

  - [ ]* 2.3 Write property test for tool discoverability
    - **Property 11: Every curated tool is discoverable**
    - **Validates: Requirements 14.3, 15.1**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 11`

- [x] 3. Secrets Manager integration (fetch + in-process cache)
  - [x] 3.1 Implement SecretsProvider with caching and invalidate()
    - Implement `get()` with TTL cache reading `AWSCURRENT` via `boto3` `get_secret_value`
    - Implement `invalidate()` for auth-failure refetch; expose `Credentials {public, secret}`
    - On retrieval failure, raise a typed error mapped to a credential-retrieval MCP error that discloses no values
    - _Requirements: 9.1, 9.2, 9.4_

  - [ ]* 3.2 Write unit test for credential-retrieval-failure path
    - Assert a Secrets fetch failure yields a credential-retrieval error with no secret values in the message
    - _Requirements: 9.4_

- [x] 4. Aftermarket API client with Basic-auth injection
  - [x] 4.1 Implement AftermarketClient wrapping the official library
    - Wrap `aftermarketpl-api-python`; on each call fetch credentials, inject HTTP Basic (public=login, secret=password)
    - Target base URL `https://json.aftermarket.pl/` with the mapped function name appended
    - _Requirements: 10.1, 10.2, 1.2_

  - [ ]* 4.2 Write property test for well-formed outbound request with Basic auth
    - **Property 8: Outbound requests are well-formed with injected Basic auth**
    - **Validates: Requirements 10.1, 10.2**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 8`

- [x] 5. Envelope mapping sufficient for `domain_list`
  - [x] 5.1 Implement Envelope model and success/error mapper (baseline)
    - Implement `Envelope.from_raw`, `map_result`: `ok != 0` returns `data`; `ok == 0` returns an MCP error including `status`, `errtype`, `error`
    - _Requirements: 7.1, 7.2_

  - [ ]* 5.2 Write property test for success-envelope mapping
    - **Property 1: Success envelope yields data result**
    - **Validates: Requirements 7.1 (domain_list slice of 1.2)**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 1`

- [x] 6. Wire `domain_list` end-to-end and add credential-redaction logging
  - [x] 6.1 Connect registry → client → mapper for domain_list callTool
    - Implement the `tools/call` handler path for `domain_list` (no validation breadth, no paid flow)
    - _Requirements: 1.2, 7.1, 14.3_

  - [x] 6.2 Add structured logging with credential/token redaction
    - Implement `redact()` and structured request logs (tool name, param keys, outcome, status/errtype, latency)
    - Ensure API credentials, bearer tokens, and Authorization headers are never logged
    - _Requirements: 9.3_

  - [ ]* 6.3 Write property test that credentials never appear in outputs
    - **Property 10: Credentials never appear in results, errors, or logs**
    - **Validates: Requirements 9.3, 8.7**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 10`

  - [ ]* 6.4 Write integration test for Basic-auth injection (mocked aftermarket + Secrets)
    - Assert `domain_list` produces an outbound call with injected Basic auth and maps `data` back
    - _Requirements: 10.1, 1.2, 7.1_

- [x] 6A. Deterministic timestamp enrichment (Milestone 1) — applies to `domain_list` now
  - [x] 6A.1 Implement deterministic timestamp enrichment
    - Create a module (e.g., `src/aftermarket_mcp/timestamps.py`) implementing `enrich_timestamps(data, fields)` and `enrich_scalar_epoch(data, field_name, fields)` per the design
    - Convert known epoch fields to `<field>_iso` (ISO-8601 UTC ending in `Z`) and `<field>_formatted` (human-readable UTC string) **alongside** the raw value (never replacing it), using `datetime.fromtimestamp(v, tz=timezone.utc)`
    - Use a single configurable, case-insensitive `EPOCH_FIELDS` set (`expires`, `created`, `expire`, `expiration`, and the `/time/get` and `/future/*` fields); recurse into nested dicts/lists
    - Leave missing/null/non-integer-parseable values unchanged with NO fabricated field
    - Wire enrichment into the server tool handler so SUCCESSFUL (`ok != 0`) results pass through enrichment before being returned; error envelopes (`ok == 0`) are unaffected
    - Applies to `domain_list` (embedded expiry epochs) now, and to `domain_expires`/`domain_created`/`domain_get`/`future`/`time` tools when added (Tasks 16, and any future/time tools)
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.6, 16.7_

  - [x] 6A.2 Add timestamp guidance to timestamp-returning tool descriptions
    - Update the registry `ToolSpec` descriptions for tools that return timestamps (currently `domain_list`; later `domain_expires`/`domain_created`/`domain_get`, `future/*`, `time/get`) to instruct the agent to use the `*_iso`/`*_formatted` fields and never compute dates from raw epochs
    - _Requirements: 16.5_

  - [ ]* 6A.3 Write property test for timestamp enrichment
    - **Property 12: Timestamp enrichment round-trips known epochs and never fabricates dates**
    - **Validates: Requirements 16.1, 16.2, 16.3, 16.6, 16.7**
    - Assert: for any integer epoch in a known field (scalar or nested), an ISO-8601 UTC string is added that parses back to the same instant, the raw value is preserved, and non-epoch/missing values get no converted field
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 12`

- [x] 7. Checkpoint - Milestone 1 local verification
  - Ensure all tests pass, ask the user if questions arise.
  - [x]* 7.1 Verify locally with the MCP Inspector
    - Run the server locally; use the MCP Inspector to confirm `tools/list` shows `domain_list` and `tools/call` returns data
    - _Requirements: 12.1, 14.3_

- [x] 8. Containerize the MCP server (ARM64)
  - [x] 8.1 Author an ARM64-compatible Dockerfile
    - Base on a Python 3.12 image; install deps; expose `8000`; run the FastMCP server on `0.0.0.0:8000`
    - _Requirements: 12.1, 12.2_

  - [ ]* 8.2 Write a container smoke test
    - Build the image; assert the container starts, listens on `0.0.0.0:8000`, and serves `POST /mcp`
    - _Requirements: 12.1, 12.2_

- [x] 9. CloudFormation stacks for AgentCore Runtime deployment (YAML, split into two templates)
  - [x] 9.1 Author the two parameterized CloudFormation templates
    - **Template A — ECR stack (`infra/cloudformation/ecr.yaml`), deployed first:** contains only `AWS::ECR::Repository` (scan-on-push enabled, lifecycle policy); outputs `RepositoryUri` and `RepositoryArn`
    - **Template B — Runtime stack (`infra/cloudformation/runtime.yaml`), deployed after the image is pushed:** contains `AWS::IAM::Role` (execution role scoped to `secretsmanager:GetSecretValue` on the single secret ARN **and** ECR pull permissions scoped to the `EcrRepositoryArn` parameter); `AWS::BedrockAgentCore::Runtime` (`ContainerConfiguration.ContainerUri` from the `ImageUri` parameter, `ProtocolConfiguration`=MCP, `CustomJWTAuthorizer` inbound auth via IdP discovery URL + allowed client IDs/audiences, `AFTERMARKET_SECRET_ID` env pointer, `NetworkMode`); `AWS::BedrockAgentCore::RuntimeEndpoint`
    - The runtime stack references the ECR repo **by parameter** (`ImageUri`, `EcrRepositoryArn`), NOT via `Export`/`ImportValue`; the Secrets Manager secret is **referenced by `SecretArn`** (not created)
    - Parameterize Template B: environment (`test`/`prod`), `ImageUri` (pushed image), `EcrRepositoryArn` (from Template A), `SecretArn`, IdP discovery URL, allowed client IDs, network mode (`Public`/`VPC`)
    - _Requirements: 9.1, 9.2, 11.1, 11.2, 11.3, 12.1, 12.2_

  - [x] 9.2 Build and push the container image to ECR
    - The ECR repository now comes from Template A: deploy `ecr.yaml` first, then build the ARM64 image and push it to the stack's `RepositoryUri`; capture the resulting image URI/tag for `runtime.yaml`'s `ImageUri` parameter
    - _Requirements: 12.2_

- [x] 10. [MANUAL] Inbound auth (Cognito/OIDC) setup
  - Create/configure a Cognito user pool (or other OIDC IdP) and an app client for Quick (Authorization Code + PKCE, S256)
  - Record the discovery URL, allowed audiences (RFC 8707 binding), and allowed client IDs; wire them into the Runtime `AuthorizerConfiguration` parameters
  - _Requirements: 11.1, 11.2, 11.3_

- [x] 11. Deploy the stack and obtain the Runtime endpoint
  - [x] 11.1 Author a bash script to deploy the two CloudFormation stacks
    - Create an executable bash script (e.g., `scripts/deploy-stack.sh`) that deploys the two Milestone 1 CloudFormation templates in order (from Task 9.1: `infra/cloudformation/ecr.yaml` then `infra/cloudformation/runtime.yaml`) and prints the AgentCore Runtime ARN and invocation endpoint on success
    - Use `set -euo pipefail`, a usage/comment header, and rely on the ambient AWS CLI credential chain (env vars / named profile / active SSO) — the script MUST NOT embed, prompt for, or manage AWS credentials (the user provides them manually in the terminal)
    - Accept parameters via env vars and/or CLI flags with documented defaults, failing fast with a clear message when a required value is missing: stack names, AWS region, Environment (`test`/`prod`), container image URI/tag, secret ARN, IdP discovery URL, allowed client IDs, network mode (`Public`/`VPC`)
    - Preflight: verify `aws` CLI is present and `aws sts get-caller-identity` succeeds; verify both template files exist (clear message pointing to Task 9.1 if absent); run `aws cloudformation validate-template` on both templates
    - Deploy in order: (1) deploy `ecr.yaml` (stack A) idempotently with `aws cloudformation deploy`, then read its outputs (`RepositoryUri`/`RepositoryArn`) via `aws cloudformation describe-stacks --query`; (2) image build/push into that `RepositoryUri` happens per Task 9.2; (3) deploy `runtime.yaml` (stack B) idempotently passing `ImageUri` + `EcrRepositoryArn` (from stack A) + `SecretArn` + IdP discovery URL + allowed client IDs + network mode via `--parameter-overrides`
    - Use `--capabilities CAPABILITY_NAMED_IAM` for the runtime stack (the ECR stack needs no IAM capability); pass `--region` and tags to both `aws cloudformation deploy` calls
    - After the runtime deploy, read stack outputs via `aws cloudformation describe-stacks --query` and print the Runtime ARN and the canonical invocation URL `https://bedrock-agentcore.<region>.amazonaws.com/runtimes/<URL-encoded-ARN>/invocations?qualifier=DEFAULT` (URL-encode the ARN in the script); never echo secrets; use safe quoting; verify with `bash -n` and shellcheck if available
    - _Requirements: 9.1, 12.2_

  - [x] 11.2 [MANUAL] Run the deploy script and capture the Runtime endpoint
    - With AWS credentials set in the terminal, run `scripts/deploy-stack.sh` with the required parameters; confirm the stack reaches CREATE/UPDATE_COMPLETE and record the AgentCore Runtime ARN / invocation endpoint for the Quick connector registration (Task 12)
    - Depends on Task 9.1 (template), Task 9.2 (image in ECR), and Task 10 (Cognito/OIDC discovery URL + allowed client IDs)
    - _Requirements: 12.2_

- [x] 12. [MANUAL] Register in Amazon Quick and verify `domain_list` (Milestone 1 definition of done)
  - Register the MCP server as a connector in Amazon Quick using the Runtime endpoint and OAuth config
  - Verify `domain_list` works in **Quick chat**
  - Verify `domain_list` works in a **Quick Automate workflow**
  - _Requirements: 14.1, 14.2, 14.3, 11.1_

- [x] 13. Checkpoint - Milestone 1 complete (walking skeleton proven end-to-end)
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 13A. [MANUAL] Build a Quick Automate workflow using the MCP server
  - In Amazon Quick, create an Automate workflow that invokes the aftermarket MCP server's `domain_list` tool (unattended execution).
  - Verify the workflow runs and returns the account's domains, and that the server-provided converted date fields (`expires_iso` / `expires_formatted`, `deletion_iso`, etc.) are used rather than raw epochs.
  - Note: Quick Automate typically uses SERVICE authentication (service-to-service OAuth), which may require a confidential (service) client in the IdP; if using the user-auth connector only, confirm whether Automate can use it or whether a service connector is needed. Record which auth mode the workflow used.
  - _Requirements: 14.2, 14.3, 16.5_

- [ ] 13B. [MANUAL] Build a customized Quick Agent using the MCP server
  - In Amazon Quick, create/customize an Agent (interactive chat) that uses the aftermarket MCP server's `domain_list` tool.
  - Verify the Agent can list domains conversationally and correctly reports dates using the converted (`*_iso` / `*_formatted`) fields, including with a smaller/faster model (the timestamp-hallucination check from the design's Requirement 16 rationale).
  - Note: interactive chat/agents typically use USER authentication (OAuth Authorization Code + PKCE). Record which auth mode the Agent used and whether the shared connector covered both surfaces.
  - _Requirements: 14.1, 14.3, 16.5_

---

## MILESTONE 2 — Read-only breadth

Add remaining read tools + four `/check/*` cost-preview tools; complete full envelope/error-type mapping and input validation. Note: adding tools requires an admin reconnect/MCP sync in Quick (Requirement 15).

- [ ] 14. Complete input validation strategy
  - [ ] 14.1 Implement the Input Validator with type coercion and array parsing
    - Implement `validate(tool, params)` and `_coerce` for boolean/integer/float/string/array-of-strings
    - Implement `coerce_array_of_strings` splitting on `[,;\s]+` (commas, semicolons, whitespace) and JSON arrays
    - Verify required params present; on failure return an MCP error identifying the parameter and withhold the outbound call
    - Wire the validator into the `tools/call` path before any outbound call
    - _Requirements: 13.1, 13.2, 13.3, 13.4_

  - [ ]* 14.2 Write property test for validation accept/reject behavior
    - **Property 6: Input validation accepts well-typed values and rejects the rest without calling out**
    - **Validates: Requirements 13.1, 13.2, 13.3**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 6`

  - [ ]* 14.3 Write property test for separator-invariant array parsing
    - **Property 7: Array-of-strings parsing is separator-invariant**
    - **Validates: Requirements 13.4**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 7`

  - [ ]* 14.4 Write unit tests for missing-required-parameter cases
    - Assert missing required params produce parameter-identifying errors and no outbound call
    - _Requirements: 13.2, 13.3_

- [ ] 15. Complete envelope error-type mapping (full table)
  - [ ] 15.1 Implement full errtype/status mapping in the Error Mapper
    - Map every error-table row: `Error_Balance`/402, `Error_Twofactor`/401, `Error_API_Limit`/502, `Error_API_Maintenance`|`Error_API`/503, `Error_Notfound`/404, `Error_Task_Parameter`/400, `Error_API_Authorization`/500, `Error_API_Permission`/500, `Error_Security`/403, 405-family (`Error_Domain_*`/`Error_Contact_*`/`Error_Host_*`) passthrough, `Error_Check_Limit`/405, and generic `ok==0`
    - Redact credential values in all error text; on `Error_API_Authorization` invalidate the Secrets cache and retry once
    - _Requirements: 1.4, 7.2, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 9.3_

  - [ ]* 15.2 Write property test for error-envelope mapping across all errtypes
    - **Property 2: Error envelope yields an error carrying status, errtype, and error**
    - **Validates: Requirements 1.4, 7.2, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 2`

  - [ ]* 15.3 Write example/unit tests for each error-type row
    - One representative envelope per row in the error-mapping table asserting the surfaced category
    - _Requirements: 1.4, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10_

- [ ] 16A. Response projection & monetary normalization module (cross-cutting result shaping)
  - [ ] 16A.1 Implement the shaping module
    - Create a shaping module with a `project(data, keep_set, conditional_fields)` function that reduces each success result object to the tool's Keep_Set, recurses over a list of objects, drops all non-kept fields, and includes conditional fields only when non-empty
    - Add a `normalize_money(data, money_spec)` function: cost/price fields → absolute non-negative; keep each amount paired with its currency field; retain NET price fields alongside gross; balance / running-balance fields PRESERVE sign
    - Extend the registry `ToolSpec` to carry `keep_set`, `conditional_fields`, and `money_spec` (per design)
    - Wire the success-path pipeline in the tool handler to run in order: `map_result` → `enrich_timestamps` → `normalize_money` → `project` → return; error envelopes (`ok == 0`) are returned unshaped
    - Keep-sets and money-specs come from `docs/tool-field-projections.md`
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 18.1, 18.2, 18.3, 18.4_

  - [ ]* 16A.2 Write property test for result shaping
    - **Property 13: successful results contain only Keep_Set fields (conditional only when non-empty), cost/price fields are non-negative and currency-paired, balances preserve sign; errors returned unshaped**
    - **Validates: Requirements 17.1, 17.2, 17.3, 18.1, 18.2, 18.3, 18.4**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 13`

- [ ] 16. Add remaining Domain Management read tools
  - [ ] 16.1 Register remaining DM read ToolSpecs and wire callTool
    - Add `domain_list_count`, `domain_get`, `domain_check`, `domain_price_get`, `domain_pricelist`, `domain_ns_get`, `domain_dns_list`, `domain_expires`, `domain_created`, `domain_authinfo`, `domain_autorenew_get` with params and schemas
    - `domain_check` surfaces `Error_Check_Limit` as a check-limit error
    - Timestamp-returning tools here (`domain_expires`, `domain_created`, `domain_get`) MUST be covered by the `EPOCH_FIELDS` set / enrichment (Task 6A) and carry the timestamp tool-description guidance (see Requirement 16); use `epoch_scalar_field` wiring for the bare-scalar tools (`domain_expires`, `domain_created`)
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 16_

  - [ ]* 16.2 Write unit tests for DM read tools including check-limit
    - Assert data passthrough and the `domain_check` check-limit error condition
    - _Requirements: 1.2, 1.4_

- [ ] 16B. Apply projection + monetary normalization to `domain_list`
  - Configure `domain_list`'s Keep_Set and conditional fields (`ns3`/`ns4`/`note`/`tags` conditional) and `money_spec` (`renewalPrice`/`renewalPriceNet` + currency force-positive; costs abs; NET retained) per `docs/tool-field-projections.md`, so the deployed tool now returns the curated, normalized shape
  - Note: depends on Task 16A.1
  - After config, re-verify `domain_list` output locally (projection drops noise, NET prices present, no negative costs)
  - _Requirements: 17.1, 17.3, 17.4, 18.1, 18.2, 18.4_

- [ ] 17. Add Order Processing read tools
  - [ ] 17.1 Register OP read ToolSpecs and wire callTool
    - Add `order_list` and `order_list_count` with params and schemas
    - _Requirements: 3.1, 3.2, 3.3_

  - [ ] 17.2 Apply projection + monetary normalization to `order_list`
    - Configure `order_list` Keep_Set and `money_spec` per `docs/tool-field-projections.md`
    - Note: the `order_list` keep-set is PROVISIONAL and MUST be verified/adjusted against a live `/order/list` response at implementation
    - _Requirements: 17.5, 18.5_

- [ ] 17A. Add `domain_expiring_list` tool (renewal view)
  - [ ] 17A.1 Register and wire the `domain_expiring_list` tool
    - Register the `domain_expiring_list` ToolSpec mapped to `/domain/list`, with an optional `days` integer param (default 30)
    - Implement server-side filtering to domains whose `expires` epoch falls within the next N days (UTC)
    - Add a server-computed `daysUntilExpiry` integer per item (deterministic, UTC days from now to `expires` — same "don't make the model compute" philosophy as timestamp enrichment)
    - Apply timestamp enrichment (Req 16), monetary normalization, and projection using the renewal Keep_Set (incl. net renewal price + currency) per `docs/tool-field-projections.md`
    - Note: depends on Task 16A.1 and Task 6A.1
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5_

  - [ ]* 17A.2 Write property test for expiring-list filtering and day computation
    - **Property 14: domain_expiring_list filtering + daysUntilExpiry correctness (UTC-deterministic)**
    - **Validates: Requirements 19.1, 19.3**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 14`

- [ ] 17B. Add `account_balance` composite tool
  - Register `account_balance` ToolSpec that composes TWO Aftermarket_API calls — `/account/balance` and `/account/currency` — into a single result `{ balance, currency }`
  - Balance PRESERVES sign (`money_spec` marks `balance` as keep-sign, not force-positive); no params
  - Note: this is the composite pattern (two API calls behind one tool) and pairs with `domain_expiring_list` net prices + the 402 `Error_Balance` outcome
  - _Requirements: 20.1, 20.2_

- [ ] 17C. Add `operation_list` tool (financial operations history)
  - [ ] 17C.1 Register and wire the `operation_list` tool
    - Register `operation_list` ToolSpec mapped to `/operation/list`, with an optional `days` integer param bounding history to the last N days
    - Apply timestamp enrichment, monetary normalization (transaction amounts abs + currency; any running-balance field keeps sign), and projection per the `operation_list` Keep_Set in `docs/tool-field-projections.md`
    - Note: the `operation_list` keep-set and field names are PROVISIONAL and MUST be verified against a live `/operation/list` response at implementation
    - Note: depends on Task 16A.1
    - _Requirements: 21.1, 21.2, 21.3, 21.4_

- [ ] 18. Add four cost-preview `/check/*` tools
  - [ ] 18.1 Register cost-preview ToolSpecs and wire callTool
    - Add `check_domain_renew`, `check_domain_reactivate`, `check_domain_contact_set`, `check_order_prolong` mapped to their `/check/*` functions, returning projected cost from `data`
    - Keep cost-preview coverage limited to these four functions (exclude operation history)
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [ ] 19. [MANUAL] Reconnect/MCP-sync in Quick for the expanded tool set
  - Trigger an administrator reconnect or MCP synchronization in Quick so the new read/preview tools take effect
  - _Requirements: 15.1, 15.2_

- [ ] 20. Checkpoint - Milestone 2 complete
  - Ensure all tests pass, ask the user if questions arise.

---

## MILESTONE 3 — Write + paid operations

Add write tools and the cost-check-before-commit + explicit-confirmation flow using the signed, parameter-bound `confirmation_token` two-step pattern. Handle 402 `Error_Balance` and 401 `Error_Twofactor` as first-class outcomes.

- [ ] 21. Implement the signed confirmation-token mechanism
  - [ ] 21.1 Implement Confirmation model, issue/verify token, and param binding
    - Implement `Confirmation`, `hash_params` (canonicalized validated params), `issue_token` (HMAC-signed, opaque, short expiry), `check_token` (signature + not expired + tool + params_hash match)
    - _Requirements: 6.2, 6.3_

  - [ ]* 21.2 Write property test for confirmation-token round-trip and binding
    - **Property 5: Confirmation token round-trip and parameter binding**
    - **Validates: Requirements 6.2, 6.3**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 5`

- [ ] 22. Implement the Cost-Check/Confirmation Orchestrator
  - [ ] 22.1 Implement the two-step preview/commit flow (handle_paid)
    - No valid token → call `/check/*` (or `/domain/check` for registration), return `requires_confirmation`, `cost_preview`, and `confirmation_token`; withhold commit
    - Valid unexpired bound token + `confirm: true` → call the committing function and return `data`
    - Treat registration, renewal, reactivation, paid contact change, and order prolong as Paid_Operations
    - Ensure 402 `Error_Balance` and 401 `Error_Twofactor` surface as first-class MCP errors on commit
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 8.1, 8.2_

  - [ ]* 22.2 Write property test that paid ops never commit without a valid token
    - **Property 4: Paid operations never commit without a valid confirmation token**
    - **Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5**
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 4`

- [ ] 23. Add Domain Management write tools
  - [ ] 23.1 Register non-paid DM write ToolSpecs and wire callTool
    - Add `domain_ns_set`, `domain_dns_add`, `domain_dns_remove`, `domain_autorenew_set` with params and schemas
    - _Requirements: 2.1, 2.2, 2.3_

  - [ ] 23.2 Register paid DM write ToolSpecs through the orchestrator
    - Add `domain_add` (`is_paid`, preview via `/domain/check`), `domain_renew` (`/check/domain/renew`), `domain_reactivate` (`/check/domain/reactivate`), `domain_contact_set` (`/check/domain/contact/set`)
    - Route these through `handle_paid` for the two-step flow
    - _Requirements: 2.1, 2.2, 2.3, 6.1, 6.2, 6.3, 6.4, 6.5_

- [ ] 24. Add Order Processing write tools
  - [ ] 24.1 Register non-paid OP write ToolSpecs and wire callTool
    - Add `order_resume`, `order_suspend`, `order_resign` with params and schemas
    - _Requirements: 4.1, 4.2, 4.3_

  - [ ] 24.2 Register paid OP write ToolSpec through the orchestrator
    - Add `order_prolong` (`is_paid`, `/check/order/prolong`); route through `handle_paid`
    - _Requirements: 4.1, 4.3, 6.1, 6.2, 6.3, 6.4, 6.5_

- [ ] 25. Integration tests for auth boundary and the paid two-step flow
  - [ ]* 25.1 Write integration test for unauthorized-request rejection
    - **Property 9: Unauthorized requests are rejected with no outbound call**
    - **Validates: Requirements 11.3**
    - In a local harness, assert a missing/invalid token yields no dispatch and no outbound call
    - Tag: `Feature: aftermarket-quick-mcp-server, Property 9`

  - [ ]* 25.2 Write integration test for the Paid_Operation two-step flow (mocked aftermarket + Secrets)
    - Assert preview returns cost + token and withholds commit; commit occurs only with a valid bound token
    - _Requirements: 6.1, 6.2, 6.3, 6.4_

  - [ ]* 25.3 Write integration test that tools/list returns the fixed full catalog
    - Assert all curated tools are present and stable
    - _Requirements: 15.1, 14.3_

- [ ] 26. [MANUAL] Reconnect/MCP-sync in Quick and verify write/paid flows
  - Trigger admin reconnect/MCP sync; verify a non-paid write and a paid two-step (preview → confirm) flow in Quick chat and Automate
  - _Requirements: 15.1, 15.2, 6.1, 6.4, 14.1, 14.2_

- [ ] 27. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional (tests) and can be skipped for a faster MVP, but they cover all 14 correctness properties and each error-type row.
- Tasks marked `[MANUAL]` require console/manual steps (Cognito/OIDC setup, stack deploy, Quick connector registration, chat/Automate verification) and may need the user.
- Tasks 13A/13B are the hands-on Quick chat+Automate validation for Requirement 14 (usable in both Quick chat and Quick Automate) against the deployed connector.
- Milestone 1 is intentionally minimal: it proves transport, auth, credential, and Quick-integration plumbing end-to-end with a single tool before breadth is added.
- Milestones 2–3 are largely additive (new ToolSpecs + the confirmation orchestrator); shared infrastructure from Milestone 1 is extended, not replaced.
- Each task references specific requirements for traceability; every requirement (1–21) and every correctness property (1–14) is covered by at least one task.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.1", "4.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "2.3", "3.2", "4.2", "5.1"] },
    { "id": 3, "tasks": ["5.2", "6.1"] },
    { "id": 4, "tasks": ["6.2"] },
    { "id": 5, "tasks": ["6.3", "6.4", "6A.1", "6A.2", "7.1", "8.1"] },
    { "id": 6, "tasks": ["6A.3", "8.2", "9.1"] },
    { "id": 7, "tasks": ["9.2"] },
    { "id": 8, "tasks": ["11.1", "14.1", "15.1", "16A.1"] },
    { "id": 9, "tasks": ["11.2", "14.2", "14.3", "14.4", "15.2", "15.3", "16.1", "17.1", "18.1", "16B", "17.2", "17A.1", "17B", "17C.1"] },
    { "id": 10, "tasks": ["16.2", "16A.2", "17A.2"] },
    { "id": 11, "tasks": ["21.1"] },
    { "id": 12, "tasks": ["21.2", "22.1"] },
    { "id": 13, "tasks": ["22.2", "23.1", "23.2", "24.1", "24.2"] },
    { "id": 14, "tasks": ["25.1", "25.2", "25.3"] }
  ]
}
```
