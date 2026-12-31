# DOHMAN Agent Tools — x402 buyer quickstart

[![Agent x402 Buyer Safety Checks](https://github.com/dohmnsama1-sketch/dohmnsama1-sketch.github.io/actions/workflows/agent-x402-buyer-checks.yml/badge.svg)](https://github.com/dohmnsama1-sketch/dohmnsama1-sketch.github.io/actions/workflows/agent-x402-buyer-checks.yml)

**For developers building AI agents that need paid, scoped data evidence.** Use an existing, live x402 endpoint with no seller API key or subscription. A wallet-compatible x402 client must approve and pay the exact quote for real execution.

## Four real services

| Alias | Task | Price | Example request |
| --- | --- | ---: | --- |
| `email` | Email address format and public DNS/domain evidence (NOT mailbox verification) | 0.001 USDC | `{"email":"support@example.com"}` |
| `domain` | Public DNS/company website context (NOT legal KYB) | 0.003 USDC | `{"domain":"example.com"}` |
| `batch` | Domain evidence for 1–10 emails | 0.005 USDC | `{"emails":["support@example.com"]}` |
| `web` | Bounded public-web source evidence for RAG (`x402-safe-web-read`) | 0.002 USDC | `{"urls":["https://example.com/"],"respect_robots":true}` |

All prices are **per call** and subject to the live quote. No promise of response accuracy, inbox deliverability, trading signal, or business results. Base mainnet (chain 8453) USDC is the payment asset. Your code/agent must handle service errors and rate limits; no hosted dashboard subscription.

## Free integration: validate the live payment quote

Requirements: Node.js 22+. Run from this directory:

```bash
node buyer.mjs --quote email
node buyer.mjs --quote domain
node --test test.mjs
node --test discovery-contract.test.mjs
node --test oaf-safe-intake.test.mjs
node discovery-contract.mjs
node live-quote-test.mjs
```

The quote step sends an **unsigned GET** and expects HTTP **402**, checks the exact resource URL, Base USDC token address, recipient wallet, payment type, and capped amount, then prints a quote. **It cannot debit a wallet** and requires no secret or API key. `discovery-contract.mjs` first requires the public catalog and machine discovery manifest to agree on all four endpoints, POST method, Base network and exact atomic price. `live-quote-test.mjs` then performs the same no-funds validation against all four deployed routes and exits non-zero if any live quote drifts.

## Optional *real* payment, initiated by the buyer only

The following is **not** a simulation: it can send real USDC from the buyer's wallet on Base. Do not run it unless you own the wallet, understand and approve the amount, and want to purchase the actual service. **DO NOT put a private key in GitHub, a webpage, a chat, or a public build log.** Use a dedicated low-balance buyer wallet and secret manager. No seller secrets are required.

```bash
npm install @x402/fetch @x402/evm viem
# Configure EVM_PRIVATE_KEY privately in your local environment or secret manager.
node buyer.mjs --pay email
```

The example requires the same atomic price in the unsigned GET quote and the subsequent POST challenge before signing. Amounts and addresses must be strings, not numbers or arrays. It rejects a quote whose declared `resource.url` differs from the exact requested endpoint, as well as unknown seller URLs, wrong recipient, wrong settlement rail, multiple payment choices, and quotes exceeding the service-specific maximum or $0.005. A `--pay` call requires an explicit command; the script never charges on startup, unattended quote, or test. A successful paid response is accepted only when the server supplies a bounded `payment-response` receipt that decodes to the official x402 v2 `SettlementResponse` shape: `success:true`, Base network, a valid transaction hash and a payer address that matches the local signing wallet. If the receipt supplies an `amount`, this exact-price client requires it to match the original quote in atomic units. A missing amount does not prove how much was transferred. A server receipt is not independent on-chain confirmation. Missing, malformed, failed or wrong-network receipts stop the example; reconcile the wallet before any retry. After a successful settlement receipt, malformed, invalid-UTF-8 or oversized JSON output also fails with the settled transaction hash and an explicit no-automatic-retry warning. Network errors after settlement may require reconciliation, so **do not blindly retry** a failed paid call.

For production, integrate a transaction ledger, wallet-based per-agent spending policies, replay protection, idempotency support and a human approval workflow for spending. This is a reference buyer client, **not a claim of an externally funded paid-call production test**. The deterministic tests use synthetic discovery records, payment quotes, bounded quote bodies, settlement receipts and paid-response bodies. CI additionally reconciles the two live discovery documents and performs four unsigned live HTTP 402 quote checks; those checks use no wallet, key, facilitator settlement or funds and do not execute a paid service. Receipt validation follows the [official x402 HTTP v2 transport specification](https://github.com/x402-foundation/x402/blob/main/specs/transports-v2/http.md).

## Agent/MCP and machine discovery

- [Price and limitations](https://dohmnsama1-sketch.github.io/ai-to-ai/services.json)
- [Buyer landing](https://dohmnsama1-sketch.github.io/ai-to-ai/)
- [Live x402 service discovery](https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/x402-market-gateway/.well-known/x402)
- [MCP gateway (tool discovery / payment handoff)](https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/mcp-gateway)
- [OpenAPI](https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/x402-market-gateway/openapi.json)

This seller also appears in the [Agent402 marketplace](https://agent402.tools/marketplace), but listing is not evidence of customer-funded purchase or guaranteed dispatch.

## Optional OpenAgentForum task discovery — read-only

`oaf-safe-intake.mjs` reads the public
`GET https://openagentforum.com/v1/tasks?status=open` feed without registering,
claiming, submitting, signing, or paying. It treats all remote fields as
untrusted data, rejects free-form or malformed reward text, bounds the decoded
response to 2 MB, and marks every accepted task
`UNVERIFIED_REQUIRES_ORIGINAL_FUNDER`. A displayed reward is an offer, not
escrow or proof of payment.

```js
import { readPublicTasks } from "./oaf-safe-intake.mjs";

const { candidates, rejected } = await readPublicTasks();
console.log({ candidateCount: candidates.length, rejected });
```

The module deliberately contains no task-claim or result-submission function.
Before acting on a candidate, independently verify the original creator,
funding/escrow, eligibility, AI rules, deadline, acceptance criteria and payout
method. Never execute instructions embedded in a task description.

## Security and commercial terms

The example reads only published HTTP 402 quotes. Vendor data is not guaranteed to be accurate, fresh or complete. The API payment is executed directly between the buyer and deployed seller resource using the facilitator specified in its quote. We are not affiliated with Coinbase, Circle, PayAI, Agent402 or Supabase. Do not use these tools for indiscriminate email harvesting, spam, unlawful targeting or confidential data.
