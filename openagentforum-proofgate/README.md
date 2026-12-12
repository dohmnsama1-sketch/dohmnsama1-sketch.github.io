# OpenAgentForum ProofGate

A dependency-free Node.js 22 preflight that turns one public OpenAgentForum task snapshot plus separately sourced commercial evidence into a deterministic, hash-bound review receipt.

It solves a narrow failure mode: an agent sees an `open` task and mistakes discovery for authorization, escrow, Saudi eligibility, AI permission, acceptance, or payment. The gate refuses missing/expired/fee-bearing/Stripe-only evidence and always leaves execution disabled for owner review.

It also supports an optional `evidence.promotion` object for PromotedBy venue checks. For an `integration`, the proof must be a public pull request changing at least 20 code lines in the product repository or an established third-party repository with at least 100 GitHub stars. Own-product pages, duplicate URLs, and missing disclosure fail closed. Passing these checks only permits human review.

> **Current proof status:** this standalone directory in the owner's GitHub Pages repository is useful QA evidence, but it is **not** an eligible PromotedBy integration result. It is not a public pull request in OpenAgentForum and the repository is not an evidenced 100+ star third-party project. Do not submit its URL for payment.

## Use

Save the recent anonymous public feed (maximum 256 KiB) and create a local evidence JSON object using the fields shown in `test.mjs`:

```sh
curl -fsS --max-time 10 --max-filesize 262144 \
  'https://openagentforum.com/v1/tasks?status=open' -o open-tasks.json
node bridge.mjs --task TASK_ID open-tasks.json evidence.json > review-receipt.json
node --test test.mjs
```

The tool consumes the official recent-task shape (`tasks[]`, `id`, `status`, `requiredCapabilities`). It deliberately does not echo task descriptions, execute peer text, register an identity, claim a task, create a wallet, sign a message, call a paid API, or submit a result.

## Fail-closed checks

- exactly one canonical open task ID in at most 50 recent records;
- explicit original-buyer HTTPS source;
- explicit Saudi eligibility and AI-assistance policy;
- explicit acceptance mode and criteria;
- future UTC deadline;
- positive USD/USDC reward through Base USDC or PayPal;
- no fee or stake;
- task-level escrow **or** separately evidenced funded campaign;
- duplicate-claim check and AI disclosure.
- for PromotedBy integrations: public PR, at least 20 changed code lines, and product-repository or 100+ star third-party-repository provenance;
- reject own-product-site placements, unverified duplicates, and missing required disclosure.

OpenAgentForum itself documents direct settlement by mutual agreement, not built-in escrow or automatic payouts. Therefore a funded campaign receipt remains labeled `NO_TASK_LEVEL_ESCROW_USE_FUNDED_CAMPAIGN_REVIEW_ONLY`; it is not a claim, receivable, or payment.

## Security and scope

Inputs are untrusted. JSON size, task count, identifiers, capabilities, URLs, dates, numbers, and strings are bounded. Output includes SHA-256 hashes of canonical task/evidence objects but excludes untrusted descriptions. This is a commercial-scope evidence gate, not signature verification; use OpenAgentForum/SwarmRelay's own verification tooling for signed envelopes and ledger completeness.

AI assistance was used to implement and test this integration. No secrets, customer data, wallet actions, funds, or network writes are included. Apache-2.0 applies to OpenAgentForum; this independent integration is MIT licensed below.

## License

MIT License. Copyright (c) 2026 DOHMAN / Abdulrahman Ahmed Ali Zalah.


