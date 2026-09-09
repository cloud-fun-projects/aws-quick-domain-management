# Requirements Document

## Introduction

This document specifies the requirements for the Aftermarket Quick MCP Server: a remote Model Context Protocol (MCP) server that bridges the aftermarket.pl domain-marketplace REST API to Amazon Quick, enabling use in both Quick chat and Quick Automate workflows.

Amazon Quick's native REST connector supports OAuth 2.0 only and disallows custom Authorization headers, while aftermarket.pl requires HTTP Basic authentication. Direct integration is therefore impossible, and a remote MCP server is the sanctioned bridge. The MCP Server holds the aftermarket.pl API credentials, injects HTTP Basic authentication on outbound calls, and exposes a curated set of first-class operations to Amazon Quick as MCP tools defined with JSON schemas.

The Minimum Viable Product (MVP) covers read and write operations across two functional domains — Domain Management and Order Processing — plus cost-preview (proforma) operations. Every money-spending write operation must surface a cost preview and obtain explicit user confirmation before committing.

The server is implemented in Python (Python MCP SDK plus the official aftermarket.pl Python client library) and exposes a remote streamable HTTP transport. The design selected AWS Bedrock AgentCore Runtime as the host (with Fargate + ALB as fallback).

## Glossary

- **MCP_Server**: The remote Model Context Protocol server specified by this document. It acts as the MCP server and as an HTTP client of the aftermarket.pl REST API.
- **Quick**: Amazon Quick, acting as the MCP client that registers and invokes the tools exposed by the MCP_Server. Includes both Quick chat and Quick Automate surfaces.
- **Aftermarket_API**: The aftermarket.pl REST API, base URL `https://json.aftermarket.pl/`, RPC-style with the function name appended to the base URL, authenticated via HTTP Basic authentication.
- **MCP_Tool**: A curated, first-class operation exposed by the MCP_Server to Quick, defined with a JSON schema for discovery (listTools) and invocation (callTool), each mapped to one Aftermarket_API function.
- **API_Credentials**: The single shared aftermarket.pl API key pair (public value and secret value) used as HTTP Basic login and password for all outbound calls to the Aftermarket_API.
- **Secrets_Store**: AWS Secrets Manager, the store holding the API_Credentials.
- **Response_Envelope**: The uniform JSON structure returned by every Aftermarket_API function, containing the fields `ok`, `status`, `error`, `data`, and `errtype`. A nonzero `ok` indicates success and `data` holds the result; on error `data` is null and `status`, `errtype`, and `error` are populated.
- **Cost_Preview**: The result of an Aftermarket_API `/check/*` function, representing the projected cost of a money-spending operation (proforma).
- **Paid_Operation**: A money-spending write MCP_Tool: domain registration, domain renewal, domain reactivation, paid contact change, or order prolong.
- **User_Confirmation**: An explicit, affirmative approval provided by the requester through Quick to proceed with a Paid_Operation after a Cost_Preview has been surfaced.
- **PKCE**: Proof Key for Code Exchange using the S256 code challenge method, per RFC 7636, used by Quick to authenticate to the MCP_Server.
- **Streamable_HTTP_Transport**: The remote MCP streamable HTTP transport (not Server-Sent Events, not stdio) used between Quick and the MCP_Server.
- **Epoch_Timestamp**: An integer-parseable Unix epoch value (seconds since 1970-01-01T00:00:00Z) returned by the Aftermarket_API in time-valued fields such as those from `/domain/expires`, `/domain/created`, `/future/expires`, `/future/created`, and `/time/get`.
- **Converted_Date**: A server-computed representation of an Epoch_Timestamp, consisting of an ISO-8601 UTC date-time value (ending in `Z`) and a human-readable formatted date-time string, added alongside the original Epoch_Timestamp in the MCP_Tool result.
- **Response_Projection**: The deterministic, server-side reduction of a successful MCP_Tool result to a curated, per-tool subset of fields (the tool's Keep_Set), excluding fields not in that set, before the result is returned to Quick.
- **Keep_Set**: The curated set of output fields that a given MCP_Tool returns under Response_Projection. Each MCP_Tool defines its own Keep_Set, which is the single source of truth for that tool's output fields and is specified per tool in `docs/tool-field-projections.md`.
- **Conditional_Field**: A Keep_Set field that is included in the MCP_Tool result only when it has a non-empty value, and omitted otherwise.
- **Monetary_Normalization**: The deterministic, server-side treatment of monetary values in a successful MCP_Tool result whereby a cost or price value is returned as a non-negative (absolute) value paired with its currency field, while an account-balance or running-balance value preserves its sign.
- **Monetary_Field**: A field in a successful MCP_Tool result that carries a cost, price, transaction amount, account balance, or running-balance value.

## Requirements

### Requirement 1: Curated Domain Management read tools

**User Story:** As a Quick user, I want read-only domain management tools, so that I can inspect domains, availability, and pricing without incurring cost.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose the following read MCP_Tools, each mapped to one Aftermarket_API function: `/domain/list`, `/domain/list/count`, `/domain/get`, `/domain/check`, `/domain/price/get`, `/domain/pricelist`, `/domain/ns/get`, `/domain/dns/list`, `/domain/expires`, `/domain/created`, `/domain/authinfo`, and `/domain/autorenew/get`.
2. WHEN Quick invokes a Domain Management read MCP_Tool with valid parameters, THE MCP_Server SHALL call the mapped Aftermarket_API function and return the `data` field of the Response_Envelope to Quick.
3. THE MCP_Server SHALL define each Domain Management read MCP_Tool with a JSON schema describing the tool name, description, and input parameters.
4. IF Quick invokes the `/domain/check` MCP_Tool with more domains than the Aftermarket_API accepts and the Aftermarket_API returns error type `Error_Check_Limit`, THEN THE MCP_Server SHALL return an error result to Quick that identifies the check-limit condition.

### Requirement 2: Curated Domain Management write tools

**User Story:** As a Quick user, I want domain management write tools, so that I can register, renew, and configure domains through Quick.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose the following write MCP_Tools, each mapped to one Aftermarket_API function: `/domain/add`, `/domain/renew`, `/domain/reactivate`, `/domain/ns/set`, `/domain/dns/add`, `/domain/dns/remove`, `/domain/autorenew/set`, and `/domain/contact/set`.
2. WHEN Quick invokes a non-paid Domain Management write MCP_Tool with valid parameters, THE MCP_Server SHALL call the mapped Aftermarket_API function and return the `data` field of the Response_Envelope to Quick.
3. THE MCP_Server SHALL define each Domain Management write MCP_Tool with a JSON schema describing the tool name, description, and input parameters.

### Requirement 3: Curated Order Processing read tools

**User Story:** As a Quick user, I want order listing tools, so that I can review ordered operations through Quick.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose the following read MCP_Tools, each mapped to one Aftermarket_API function: `/order/list` and `/order/list/count`.
2. WHEN Quick invokes an Order Processing read MCP_Tool with valid parameters, THE MCP_Server SHALL call the mapped Aftermarket_API function and return the `data` field of the Response_Envelope to Quick.
3. THE MCP_Server SHALL define each Order Processing read MCP_Tool with a JSON schema describing the tool name, description, and input parameters.

### Requirement 4: Curated Order Processing write tools

**User Story:** As a Quick user, I want order management write tools, so that I can resume, suspend, resign, and prolong orders through Quick.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose the following write MCP_Tools, each mapped to one Aftermarket_API function: `/order/resume`, `/order/suspend`, `/order/resign`, and `/order/prolong`.
2. WHEN Quick invokes the `/order/resume`, `/order/suspend`, or `/order/resign` MCP_Tool with valid parameters, THE MCP_Server SHALL call the mapped Aftermarket_API function and return the `data` field of the Response_Envelope to Quick.
3. THE MCP_Server SHALL define each Order Processing write MCP_Tool with a JSON schema describing the tool name, description, and input parameters.

### Requirement 5: Cost preview (proforma) tools

**User Story:** As a Quick user, I want cost-preview tools, so that I can see the projected cost of a money-spending operation before committing.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose the following Cost_Preview MCP_Tools, each mapped to one Aftermarket_API function: `/check/domain/renew`, `/check/domain/reactivate`, `/check/domain/contact/set`, and `/check/order/prolong`.
2. WHEN Quick invokes a Cost_Preview MCP_Tool with valid parameters, THE MCP_Server SHALL call the mapped Aftermarket_API function and return the projected cost from the `data` field of the Response_Envelope to Quick.
3. THE MCP_Server SHALL define each Cost_Preview MCP_Tool with a JSON schema describing the tool name, description, and input parameters.
4. THE MCP_Server SHALL limit Cost_Preview coverage to the four `/check/*` functions listed in Acceptance Criterion 1 and SHALL exclude operation history from the MVP.

### Requirement 6: Cost-check-before-commit and explicit confirmation for paid operations

**User Story:** As a Quick user, I want to see the cost and explicitly confirm before any money is spent, so that I never incur unexpected charges.

#### Acceptance Criteria

1. WHEN Quick invokes a Paid_Operation, THE MCP_Server SHALL surface the corresponding Cost_Preview to the requester before committing the Paid_Operation.
2. WHEN a Cost_Preview has been surfaced for a Paid_Operation, THE MCP_Server SHALL require User_Confirmation before calling the committing Aftermarket_API function.
3. WHILE User_Confirmation for a Paid_Operation has not been received, THE MCP_Server SHALL withhold the committing call to the Aftermarket_API.
4. WHEN User_Confirmation for a Paid_Operation is received, THE MCP_Server SHALL call the committing Aftermarket_API function and return the `data` field of the Response_Envelope to Quick.
5. THE MCP_Server SHALL treat domain registration, domain renewal, domain reactivation, paid contact change, and order prolong as Paid_Operations subject to the cost-check-before-commit flow.

### Requirement 7: Aftermarket JSON envelope mapping

**User Story:** As a Quick user, I want consistent tool results, so that successful operations return usable data and failures are clearly signaled.

#### Acceptance Criteria

1. WHEN the Aftermarket_API returns a Response_Envelope with a nonzero `ok` value, THE MCP_Server SHALL return the `data` field to Quick as the MCP_Tool result.
2. IF the Aftermarket_API returns a Response_Envelope with an `ok` value of zero, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that includes the `status`, `errtype`, and `error` values from the Response_Envelope.

### Requirement 8: Aftermarket error type mapping

**User Story:** As a Quick user, I want specific error conditions surfaced clearly, so that I understand and can act on balance, twofactor, rate limit, maintenance, and other failures.

#### Acceptance Criteria

1. IF the Aftermarket_API returns error type `Error_Balance` with status 402, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies insufficient account funds as the cause.
2. IF the Aftermarket_API returns error type `Error_Twofactor` with status 401, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies that twofactor authorization is required.
3. IF the Aftermarket_API returns error type `Error_API_Limit` with status 502, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies that the request limit was exceeded.
4. IF the Aftermarket_API returns error type `Error_API_Maintenance` or `Error_API` with status 503, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies a maintenance or service condition.
5. IF the Aftermarket_API returns error type `Error_Notfound` with status 404, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies that no matching object was found.
6. IF the Aftermarket_API returns error type `Error_Task_Parameter` with status 400, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies the invalid parameter condition.
7. IF the Aftermarket_API returns error type `Error_API_Authorization` with status 500, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies an authorization failure without disclosing the API_Credentials values.
8. IF the Aftermarket_API returns error type `Error_API_Permission` with status 500, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies that the invoked function is not permitted for the API_Credentials.
9. IF the Aftermarket_API returns error type `Error_Security` with status 403, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies that the operation is not permitted on the target object.
10. IF the Aftermarket_API returns an error type in the 405 family (including `Error_Domain_*`, `Error_Contact_*`, and `Error_Host_*`), THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that includes the returned `errtype` and `error` values.

### Requirement 9: Secure server-side credential handling

**User Story:** As a security-conscious operator, I want the API credentials protected server-side, so that they are never exposed to Quick or its users.

#### Acceptance Criteria

1. THE MCP_Server SHALL retrieve the API_Credentials from the Secrets_Store.
2. THE MCP_Server SHALL use a single shared API_Credentials pair for all outbound calls to the Aftermarket_API.
3. THE MCP_Server SHALL exclude the API_Credentials values from all MCP_Tool results, error results, and logs returned to or accessible by Quick.
4. IF the API_Credentials cannot be retrieved from the Secrets_Store, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies a credential-retrieval failure without disclosing credential values.

### Requirement 10: HTTP Basic authentication injection

**User Story:** As a Quick user, I want the server to authenticate to aftermarket.pl for me, so that I can call operations without handling credentials.

#### Acceptance Criteria

1. WHEN the MCP_Server calls an Aftermarket_API function, THE MCP_Server SHALL inject HTTP Basic authentication using the API_Credentials public value as the login and the API_Credentials secret value as the password.
2. THE MCP_Server SHALL send each Aftermarket_API request to the base URL `https://json.aftermarket.pl/` with the mapped function name appended.

### Requirement 11: Quick-facing OAuth with PKCE

**User Story:** As an administrator, I want Quick to authenticate to the MCP server using OAuth with PKCE, so that access to the tools is authorized.

#### Acceptance Criteria

1. THE MCP_Server SHALL authenticate Quick using OAuth with PKCE using the S256 code challenge method.
2. WHERE Quick presents a Resource Indicator per RFC 8707, THE MCP_Server SHALL accept the Resource Indicator during the OAuth flow.
3. IF an MCP request to the MCP_Server lacks a valid OAuth authorization, THEN THE MCP_Server SHALL reject the request with an authorization error and SHALL withhold any call to the Aftermarket_API.

### Requirement 12: Remote streamable HTTP transport

**User Story:** As an administrator, I want the server exposed over remote streamable HTTP, so that Quick can connect to it as a remote MCP client.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose its MCP interface over the Streamable_HTTP_Transport.
2. THE MCP_Server SHALL serve the Streamable_HTTP_Transport over a public internet endpoint reachable by Quick.

### Requirement 13: Input validation per documented data types

**User Story:** As a Quick user, I want my inputs validated before an outbound call, so that malformed requests fail fast with a clear message.

#### Acceptance Criteria

1. WHEN Quick invokes an MCP_Tool, THE MCP_Server SHALL validate each provided parameter against its documented Aftermarket_API data type of boolean, integer, float, string, or array of strings.
2. WHEN Quick invokes an MCP_Tool, THE MCP_Server SHALL verify that every required parameter of the mapped Aftermarket_API function is present.
3. IF a provided parameter fails data-type validation or a required parameter is absent, THEN THE MCP_Server SHALL return an MCP_Tool error result to Quick that identifies the invalid or missing parameter and SHALL withhold the call to the Aftermarket_API.
4. WHEN an MCP_Tool parameter is documented as an array of strings, THE MCP_Server SHALL accept values separated by commas, semicolons, or whitespace.

### Requirement 14: Usability in Quick chat and Quick Automate

**User Story:** As a Quick user, I want the tools available in both chat and Automate, so that I can use them interactively and in workflows.

#### Acceptance Criteria

1. THE MCP_Server SHALL register each MCP_Tool such that Quick can invoke the tool from Quick chat.
2. THE MCP_Server SHALL register each MCP_Tool such that Quick can invoke the tool from a Quick Automate workflow.
3. THE MCP_Server SHALL expose each MCP_Tool through the MCP discovery (listTools) and invocation (callTool) operations.

### Requirement 15: Static tool list operational constraint

**User Story:** As an administrator, I want the tool list to be stable, so that Quick's registered actions remain consistent until an intentional reconnect.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose a fixed set of MCP_Tools that remains constant for the duration of a Quick registration.
2. WHERE the set of MCP_Tools is changed, THE MCP_Server SHALL require an administrator reconnect or MCP synchronization in Quick for the changed set to take effect.

### Requirement 16: Deterministic timestamp conversion

**User Story:** As a Quick user or automation, I want epoch timestamps converted to unambiguous dates by the server, so that agents and workflows never have to compute dates from epochs and cannot get them wrong.

#### Acceptance Criteria

1. WHERE an Aftermarket_API Response_Envelope or its `data` field contains a known Epoch_Timestamp field, THE MCP_Server SHALL enrich the MCP_Tool result with a corresponding ISO-8601 date-time value in UTC ending in `Z` (for example, a `<field>_iso` field), computed deterministically server-side.
2. WHERE an Epoch_Timestamp is converted, THE MCP_Server SHALL provide a human-readable formatted date-time string for that Epoch_Timestamp alongside the ISO-8601 value.
3. WHEN the MCP_Server converts an Epoch_Timestamp, THE MCP_Server SHALL preserve the original raw Epoch_Timestamp value in the MCP_Tool result and SHALL add the Converted_Date fields without replacing the raw value.
4. THE MCP_Server SHALL treat the set of known Epoch_Timestamp fields as including at least the epoch values returned by `/domain/expires`, `/domain/created`, `/future/expires`, `/future/created`, and `/time/get`, and any Epoch_Timestamp fields embedded in `/domain/get` and `/domain/list` style responses.
5. THE MCP_Server SHALL define the MCP_Tool description and metadata for each MCP_Tool that returns an Epoch_Timestamp to instruct the agent to use the server-provided Converted_Date fields and to refrain from computing dates from raw Epoch_Timestamp values.
6. IF a value expected to be an Epoch_Timestamp is missing, null, or not integer-parseable as an Epoch_Timestamp, THEN THE MCP_Server SHALL leave the raw value unchanged and SHALL omit the Converted_Date fields for that value.
7. THE MCP_Server SHALL perform each Epoch_Timestamp conversion using UTC as the reference timezone so that the Converted_Date is unambiguous and independent of host locale and timezone.

### Requirement 17: Response projection to a curated per-tool field subset

**User Story:** As a Quick user or agent, I want tools to return only the relevant fields, so that results are signal rather than noise and are cheaper to reason over.

#### Acceptance Criteria

1. THE MCP_Server SHALL apply Response_Projection to each MCP_Tool's successful result data, projecting it to that tool's Keep_Set and excluding fields not in that tool's Keep_Set, before returning the result to Quick.
2. WHEN an Aftermarket_API Response_Envelope has a nonzero `ok` value, THE MCP_Server SHALL apply Response_Projection to the result; and IF a Response_Envelope has an `ok` value of zero, THEN THE MCP_Server SHALL leave the error result unaffected by Response_Projection.
3. WHERE a Keep_Set field is a Conditional_Field, THE MCP_Server SHALL include that field in the MCP_Tool result only when the field has a non-empty value.
4. THE MCP_Server SHALL define each MCP_Tool's Keep_Set as the single source of truth for that tool's output fields, extensible per tool, as specified in `docs/tool-field-projections.md`.
5. THE MCP_Server SHALL apply Response_Projection to the `order_list` MCP_Tool result using the `order_list` Keep_Set specified in `docs/tool-field-projections.md`, without altering the tool set defined in Requirement 3.

### Requirement 18: Monetary value normalization

**User Story:** As a Quick user or agent, I want monetary values presented unambiguously, so that I do not misread negative values or amounts shown without a currency.

#### Acceptance Criteria

1. WHERE a Monetary_Field is a cost or price value, THE MCP_Server SHALL normalize the value to a non-negative (absolute) value before returning it to Quick.
2. WHERE a monetary amount is returned, THE MCP_Server SHALL include the associated currency field alongside the amount.
3. WHERE a Monetary_Field is an account-balance or running-balance value, THE MCP_Server SHALL preserve the sign of the value and SHALL return the value unchanged in sign.
4. WHERE the Aftermarket_API provides a NET price field in addition to a gross price field, THE MCP_Server SHALL return the NET price field alongside the gross field (for example, renewal price net and cost net).
5. THE MCP_Server SHALL apply Monetary_Normalization to the `order_list` MCP_Tool result per `docs/tool-field-projections.md`, without altering the tool set defined in Requirement 3.

### Requirement 19: Expiring-domains renewal tool

**User Story:** As a Quick user managing renewals, I want a tool that lists only the domains expiring within a given number of days, so that I can decide on and act on renewals.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose a `domain_expiring_list` MCP_Tool mapped to the Aftermarket_API `/domain/list` function, filtered server-side to domains whose `expires` Epoch_Timestamp falls within the next N days from the current time in UTC.
2. THE `domain_expiring_list` MCP_Tool SHALL accept an optional `days` integer parameter and SHALL default the value to 30 when the parameter is not provided.
3. WHEN the MCP_Server returns a `domain_expiring_list` item, THE MCP_Server SHALL include a server-computed `daysUntilExpiry` integer representing the number of days from the current time to the `expires` Epoch_Timestamp, computed UTC-based.
4. THE MCP_Server SHALL apply Response_Projection using the renewal-focused Keep_Set specified in `docs/tool-field-projections.md`, timestamp enrichment per Requirement 16, and Monetary_Normalization to the `domain_expiring_list` results.
5. THE `domain_expiring_list` result SHALL include the net renewal price and its associated currency.

### Requirement 20: Account balance composite tool

**User Story:** As a Quick user or agent, I want the current account balance with its currency, so that I can judge whether I can afford operations such as renewals and understand an `Error_Balance` outcome.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose an `account_balance` MCP_Tool that combines the Aftermarket_API `/account/balance` and `/account/currency` functions into a single result containing the balance amount and its currency (for example, `{ balance, currency }`).
2. WHERE the `account_balance` result contains the balance value, THE MCP_Server SHALL preserve the sign of the balance value and SHALL return the value unchanged in sign.

### Requirement 21: Financial operations history tool

**User Story:** As a Quick user, I want a list of my financial operations (transaction history), so that I can review account spend.

#### Acceptance Criteria

1. THE MCP_Server SHALL expose an `operation_list` MCP_Tool mapped to the Aftermarket_API `/operation/list` function.
2. THE `operation_list` MCP_Tool SHALL accept an optional `days` integer parameter that bounds the returned history to the last N days.
3. THE MCP_Server SHALL apply Response_Projection using the `operation_list` Keep_Set specified in `docs/tool-field-projections.md`, timestamp enrichment per Requirement 16, and Monetary_Normalization (transaction amounts non-negative with currency; any running-balance value preserves its sign) to the `operation_list` results.
4. THE MCP_Server SHALL treat the `operation_list` Keep_Set field names as provisional and subject to verification against a live `/operation/list` response at implementation, as noted in `docs/tool-field-projections.md`.
