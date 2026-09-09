# Tool Field Projections: domain_list, domain_expiring_list, order_list, account_balance, operation_list

Purpose: decide which fields each tool returns to the agent. The raw `/domain/list` response
has ~95 fields per domain, most of them noise. Projecting to a curated subset reduces token
cost and stops the agent reasoning over irrelevant data.

**Cross-cutting design decisions established here** (all current and future tools follow them):

1. **Response projection** — each tool returns a curated field subset, not the raw API payload.
   Each tool defines its own keep-set (below).
2. **Timestamp enrichment** (existing, Req 16) — known epoch fields also get `_iso` (ISO-8601 UTC)
   and `_formatted` companions; the raw epoch is preserved.
3. **Price-sign normalization (NEW)** — the API returns some monetary values as NEGATIVE numbers
   (e.g. `cost = -115.62`, `purchasePrice = -15`). These are confusing to an agent/user. Any
   monetary field the tools return is normalized to a NON-NEGATIVE (absolute) value before it
   reaches the agent. (Applies to prices/costs; a currency field always accompanies an amount.)

Legend: ✅ keep · ❌ drop · (date) = server adds `_iso`/`_formatted` · (abs) = value normalized to
positive per rule #3.

Two tools, two projections:
- **`domain_list`** — the "get information about my domains" tool. INFORMATION-RICH: it may return
  more fields, since its job is to answer questions about domains.
- **`domain_expiring_list`** — the RENEWAL-MANAGEMENT tool. Leaner: only domains expiring within N
  days (default 30), focused on the fields needed to decide/act on renewals.

Both include NET prices (per requirement).

---

## `domain_list` — information-rich projection

| # | Field | Example | Keep? | Rationale |
|---|-------|---------|:-----:|-----------|
| 1 | `name` | `blackstairs.art` | ✅ | Primary identifier |
| 2 | `ext` | `art` | ✅ | TLD |
| 3 | `nameIDN` | `blackstairs.art` | ❌ | Duplicate of name unless IDN |
| 4 | `utfname` | `blackstairs.art` | ❌ | Duplicate of name |
| 5 | `expires` | `1804978799` | ✅ (date) | Renewal date |
| 6 | `deletion` | `1807567199` | ✅ (date) | Drop-dead date if not renewed |
| 7 | `added` | `1773404832` | ✅ (date) | Registration date |
| 8 | `time` | `1773401231` | ❌ | Internal record timestamp |
| 9 | `status` | `none` | ✅ | Domain status |
| 10 | `autorenew` | `false` | ✅ | Auto-renew on/off |
| 11 | `autorenewDays` | `30` | ✅ | Days-before-expiry autorenew triggers |
| 12 | `registry` | `Keysystems` | ✅ | Registry backend |
| 13 | `ns1` | `ns1.zenbox.pl` | ✅ | Nameserver 1 |
| 14 | `ns2` | `ns2.aftermarket.pl` | ✅ | Nameserver 2 |
| 15 | `ns3` | `""` | ✅* | Include only when non-empty |
| 16 | `ns4` | `""` | ✅* | Include only when non-empty |
| 17 | `renewalPrice` | `115.62` | ✅ | Renewal cost (gross) |
| 18 | `renewalPriceNet` | `94` | ✅ | Renewal cost (NET) — required |
| 19 | `renewalPriceCurrency` | `PLN` | ✅ | Currency (always paired with amount) |
| 20 | `cost` | `-115.62` | ✅ (abs) | What was paid so far (gross); shown positive |
| 21 | `costNet` | `-94` | ✅ (abs) | What was paid so far (NET); shown positive |
| 22 | `costCurrency` | `PLN` | ✅ | Currency for cost |
| 23 | `note` | `""` | ✅* | User note — include when non-empty |
| 24 | `tags` | `""` | ✅* | User tags — include when non-empty |
| 25 | `source` | `register` | ✅ | How acquired (register/buy/…) — context |
| — | `contactId` | `154154` | ❌ | Internal id |
| — | `created` | (sometimes) | ❌ | Overlaps `added` |
| — | marketplace block (`marketPrice`, `marketMinPrice`, `marketRental`, `marketStatus`, `marketViews`, `marketCurrency`, `marketHirePlanId`, `minprice`, `price`, `priceReseller`) | `0`/`none` | ❌ | Marketplace listing data; 0 for non-listed domains |
| — | purchase block (`purchasePrice`, `purchasePriceNet`, `purchaseCurrency`) | `0`/`-15` | ❌ | Marketplace purchase price; mostly 0 |
| — | parking block (`parking`, `parkingEarnings`, `parkingCurrency`, `parkingClicks`, `parkingViews`, `parkingKeyword`) | `am`/`0` | ❌ | Parking config/metrics |
| — | metrics (`clicks`, `views`, `watching`, `catching`, `tocatch`, `pendingOffers`, `offers7/15/30/60/90/180/360`, `revenue`) | `0` | ❌ | Engagement/offer counters — noise |
| — | name traits (`length`, `letters`, `numbers`, `hyphens`, `idn`, `keyword`) | — | ❌ | Derivable / low value |
| — | flags (`hidden`, `hasOption`, `inGroup`, `isGroup`, `isFunctional`, `isRegional`, `isRented`, `isExternal`, `national`, `private`, `active`, `internal`, `method`) | `false` | ❌ | Internal/UI flags |
| — | ids/internal (`md5`, `memberId`, `syncedId`, `template`, `header`, `advertId`, `advertDetails`) | — | ❌ | Internal |
| — | redirect (`redirType`, `redirUrl`) | `none`/`""` | ❌ | Redirect config |
| — | categories (`cat1`..`cat4`, `category`) | `""` | ❌ | Marketplace categories |
| — | rental (`rentalPercent`, `rentalRulesId`) | `0` | ❌ | Rental config |
| — | currency dupes (`rcurrency`, `currency`) | `PLN`/`""` | ❌ | Redundant |
| — | `dummy1`..`dummy4` | `""` | ❌ | Filler |

`✅*` = conditional: include the field only when it has a non-empty value (keeps the response
clean for the common empty case while preserving real data).

### `domain_list` KEEP set (summary)

```
name, ext, status, source, registry,
expires (+expires_iso/_formatted), deletion (+deletion_iso/_formatted), added (+added_iso/_formatted),
autorenew, autorenewDays,
ns1, ns2, ns3*, ns4*,
renewalPrice, renewalPriceNet, renewalPriceCurrency,     # renewal cost (gross + NET) + currency
cost (abs), costNet (abs), costCurrency,                  # amount paid so far (shown positive)
note*, tags*                                             # * only when non-empty
```

---

## `domain_expiring_list` — renewal-management projection

New tool built on `/domain/list`, then filtered server-side to domains **expiring within N days**
(parameter, default **30**). Leaner projection focused on the renewal decision. Filtering is on the
`expires` date (the renewal date). `deletion` is still returned as the true drop-dead date.

| # | Field | Keep? | Rationale |
|---|-------|:-----:|-----------|
| 1 | `name` | ✅ | Which domain |
| 2 | `ext` | ✅ | TLD |
| 3 | `expires` | ✅ (date) | When it expires — the filter field; drives urgency |
| 4 | `deletion` | ✅ (date) | Final date to still recover it if missed |
| 5 | `autorenew` | ✅ | If true, may not need manual action |
| 6 | `autorenewDays` | ✅ | When autorenew would kick in |
| 7 | `renewalPrice` | ✅ | Cost to renew (gross) |
| 8 | `renewalPriceNet` | ✅ | Cost to renew (NET) — required |
| 9 | `renewalPriceCurrency` | ✅ | Currency (paired with the amounts) |
| 10 | `status` | ✅ | Status may block/allow renewal |
| — | (a computed) `daysUntilExpiry` | ❔ | PROPOSED: server-computed integer days from now to `expires`, so the agent doesn't do date math. Deterministic, UTC-based. Recommend ✅ |
| — | everything else | ❌ | Not needed for the renewal decision |

### `domain_expiring_list` KEEP set (summary)

```
name, ext, status,
expires (+expires_iso/_formatted), deletion (+deletion_iso/_formatted),
autorenew, autorenewDays,
renewalPrice, renewalPriceNet, renewalPriceCurrency,
daysUntilExpiry   (proposed computed field)
```

Parameters:
- `days` (integer, optional, default `30`) — return domains whose `expires` is within the next N
  days from now (UTC).

---

## Decisions applied (from your direction)

- ✅ `domain_list` is information-rich (broader keep-set); `domain_expiring_list` is lean/renewal-focused.
- ✅ NET prices included in BOTH tools (`renewalPriceNet`, and `costNet` in `domain_list`).
- ✅ Price-sign normalization: negative monetary values (`cost`, `costNet`, and any negative price)
  are returned as POSITIVE (absolute) values, with the currency field alongside.
- ✅ `domain_expiring_list` filters on `expires`, default window 30 days.

## Confirmed decisions

1. **`daysUntilExpiry`** on `domain_expiring_list` — ✅ INCLUDED. Server-computed integer (days from
   now to `expires`, UTC-based), so the agent never does date math.
2. **Conditional fields (`✅*`)** — include `ns3`/`ns4`/`note`/`tags` ONLY when non-empty.
3. **`source`** in `domain_list` — ✅ KEEP.
4. **`hostingSignal` / parked-vs-used inference** — DEFERRED to a later round (it is an inference from
   NS/redirect, and DNS-based usage inspection via `/domain/dns/list` is out of scope for now). This
   round covers only real projected fields.

## `order_list` — projection (/order/list)

`/order/list` returns "the list of ordered operations" — the queue of account operations
(e.g. registrations, renewals, reactivations, transfers) that can be suspended/resumed
(`/order/suspend`, `/order/resume`, `/order/resign`, `/order/prolong` act on these). This tool
answers "what operations are queued/pending on my account and what will they cost?"

> IMPORTANT: I do not have a live `/order/list` response sample, so the field names below are a
> PROPOSAL inferred from the API docs and the order lifecycle. This projection must be VERIFIED and
> adjusted against a real response when the tool is implemented (Task 17). The three cross-cutting
> rules still apply: project to a keep-set, enrich epoch fields (`_iso`/`_formatted`), and normalize
> negative monetary values to positive (+ currency).

Proposed keep-set (verify names on implementation):

| Field (proposed) | Keep? | Rationale |
|---|:-----:|-----------|
| order id / operation id | ✅ | Identify the order (for resume/suspend/prolong/resign) |
| `name` / domain | ✅ | Which domain the operation is for |
| operation type | ✅ | register / renew / reactivate / transfer, etc. |
| status | ✅ | e.g. active / suspended / pending — drives what you can do |
| created / ordered date | ✅ (date) | When the order was placed |
| scheduled / expiry / deadline date (if present) | ✅ (date) | When it will run / must be acted on |
| cost (gross) | ✅ (abs) | Order cost — shown positive |
| cost net | ✅ (abs) | NET cost — required |
| cost currency | ✅ | Currency (paired with amounts) |
| internal ids / flags / dummies / marketplace fields | ❌ | Same noise categories as domain_list |

Parameters: none required for the MVP (list all orders). Pagination/filters can be added later if
the real response supports them.

## `account_balance` — composite (/account/balance + /account/currency)

Answers "can I afford these renewals?" — the affordability half of the renewal flow, pairing with
`domain_expiring_list` (which carries net renewal prices) and the `402 Error_Balance` outcome.

`/account/balance` returns a BARE number (docs example: `data: 120.75`), and `/account/currency`
returns the account currency code. This tool is a small COMPOSITE that calls both and returns a
single, self-describing object so the amount is never shown without its currency:

```
{ "balance": 120.75, "currency": "PLN" }
```

Rules note: balance **keeps its sign** — a negative balance is meaningful (amount owed / overdraft),
so the price-sign normalization (force-positive) rule does NOT apply to `balance`. Currency pairing
still applies. No parameters.

---

## `operation_list` — projection (/operation/list)

Returns "the list of financial operations" — the account's transaction history (charges, top-ups,
adjustments). A reporting/audit view of spend.

> Note: this REVERSES the earlier clarify-phase decision to exclude operation history from the MVP —
> included now by explicit request. As with `order_list`, I have no live `/operation/list` response
> sample, so the fields below are a PROPOSAL to be VERIFIED and adjusted against a real response at
> implementation. The three cross-cutting rules apply (projection, timestamp enrichment, price-sign
> normalization + currency pairing).

Proposed keep-set (verify names on implementation):

| Field (proposed) | Keep? | Rationale |
|---|:-----:|-----------|
| operation id | ✅ | Identify the transaction |
| date / created | ✅ (date) | When it happened |
| type / description | ✅ | What the operation was (charge, top-up, renewal, …) |
| amount (gross) | ✅ (abs) | Transaction amount — shown positive |
| amount net (if present) | ✅ (abs) | NET amount |
| currency | ✅ | Currency (paired with amounts) |
| related domain / name (if present) | ✅ | What the operation was for |
| balance-after (if present) | ✅ | Running balance — keeps SIGN (like account_balance) |
| internal ids / flags / dummies | ❌ | Same noise categories as domain_list |

Parameters:
- `days` (integer, optional) — bound the history to the last N days to control volume. Propose a
  sensible default (e.g. 30) once the real response/volume is known; confirm at implementation.

Sign note: transaction `amount` is normalized to POSITIVE (per the price-sign rule); a `balance-after`
field, if present, KEEPS its sign (same reasoning as `account_balance`).

## How this gets applied (once approved)

- Two deterministic "shape the successful data" steps run after timestamp enrichment, before return:
  (a) price-sign normalization, (b) field projection to the tool's keep-set.
- Established as cross-cutting design decisions; every future tool defines its own keep-set and
  inherits the timestamp + price-sign rules.
- I will thread this into the design (a "Response Projection & Normalization" component + per-tool
  keep-sets) and the tasks (update `domain_list`; add `domain_expiring_list`; confirm `order_list`).
