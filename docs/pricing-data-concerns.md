# Open Concern: Pricing / Money Data Presentation to Agents

> Status: **note / not yet implemented**. This captures a data-correctness risk observed
> in the live `/domain/list` response so it is not lost. It is the money analog of the
> deterministic timestamp conversion already implemented (see Requirement 16 / the
> Timestamp Enrichment component). No requirement or code change has been made for this yet.

## The worry

Users will ask agents questions about the money fields ("what will it cost to renew these?",
"how much have I spent?", "which is cheapest?"). If an agent **guesses or does arithmetic
itself** instead of reading exact values, we risk miscalculations with real financial
consequences — wrong renewal budgets, mis-summed totals, dropped or mismatched currency,
or confusing net vs gross. This is especially dangerous in the Milestone 3 paid /
cost-check flow, where amounts are surfaced to the user *before money is actually spent*.

## What the data actually contains

Observed in a live `/domain/list` domain object (all amounts were `PLN` in the sample):

| Field | Example | Meaning |
|---|---|---|
| `cost` | -115.62 | Amount paid so far (GROSS, incl. VAT). **Negative = outflow/charge.** |
| `costNet` | -94 | Same, NET of VAT |
| `costCurrency` | "PLN" | Currency for `cost` / `costNet` |
| `renewalPrice` | 115.62 | Cost to renew (GROSS) — what will actually be charged |
| `renewalPriceNet` | 94 | Renewal cost (NET, pre-VAT) |
| `renewalPriceCurrency` | "PLN" | Currency for renewal prices |
| `purchasePrice` / `purchasePriceNet` | 0 (or -15 / -35) | Marketplace purchase price |
| `purchaseCurrency` | "PLN" | Currency for purchase price |
| `price`, `minprice` | 0 | Generic / minimum price slots |
| `marketPrice`, `marketMinPrice`, `marketRental` | 0 | Marketplace listing prices |
| `marketCurrency` | "PLN" | Currency for market fields |
| `priceReseller` | 0 | Reseller price |
| `revenue`, `parkingEarnings` | 0 | Earnings (sales / parking) |
| `parkingCurrency` | "PLN" | Currency for parking earnings |
| `rcurrency`, `currency` | "PLN" / "" | Other currency indicators |

## Specific traps for an agent

1. **Currency is separate from the amount.** Every amount lives in one field and its currency
   in another (`cost`→`costCurrency`, `renewalPrice*`→`renewalPriceCurrency`,
   market fields→`marketCurrency`, etc.). An agent must associate them correctly and must
   never present a bare number (e.g. show "115.62 PLN", never "$115.62" or "115.62").
2. **Sign matters.** `cost` and `purchasePrice` can be **negative** (an outflow), while
   `renewalPrice` is positive. Do not read a negative cost as income or a discount.
3. **Net vs gross.** Every price has a `*Net` twin (VAT-exclusive). `renewalPrice` (gross) is
   what gets charged; `renewalPriceNet` is pre-VAT. Polish VAT is ~23%, so choosing the wrong
   one is a material error. For "what will I be charged", use the GROSS field.
4. **0 usually means "not applicable", not "free".** Marketplace fields (`marketPrice`,
   `minprice`, `revenue`, ...) are 0 when the domain is not listed for sale — not zero cost.
5. **No arithmetic by the model.** Totals, conversions, and comparisons should be based on the
   exact field values, not estimated. If the model sums across domains, it must sum the exact
   numbers and keep a single, consistent currency (all PLN in the sample, but do not assume).

## Options to address (for later decision)

Mirroring the timestamp fix:

- **A. Enrich money fields (recommended when we tackle it):** add a deterministic,
  currency-paired display string alongside each raw amount, e.g.
  `renewalPrice_display: "115.62 PLN"`, computed server-side. Agents read a self-describing
  value; the raw number + currency are preserved. Cheapest way to remove ambiguity.
- **B. Tool-description guidance only:** instruct agents to always pair an amount with its
  currency field, prefer the GROSS field for "what you'll be charged", treat negatives as
  outflows and 0 as not-applicable, and never invent currency or do loose math.
- **C. Both A and B** (enrichment for machine-safety + guidance for behavior).

## Where this bites

Most critical in **Milestone 3** (the `/check/*` cost-preview + paid confirmation flow), where a
cost is shown to the user before committing a charge. Worth resolving before that flow is built.
If addressed, it should become a first-class requirement (like Requirement 16) with a design
component and a task + property test (e.g. "money display string always includes the correct
paired currency and preserves the exact amount").
