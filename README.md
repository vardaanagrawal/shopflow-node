# ShopFlow JS (GhostTrace demo project, Node.js)

A tiny order/payment service with **hidden dependencies**, built to demo GhostTrace AI.
Zero npm dependencies: `node --test` is the test runner (Node 18+; Node 20+ recommended).

| Part | What it does | Hidden link |
|---|---|---|
| `config/default.json` | `paymentTimeoutMs` etc. | Also silently controls the nightly job |
| `src/paymentClient.js` | Calls the payment gateway | Used by the API **and** the nightly job |
| `jobs/nightlySettlement.js` | 02:00 UTC batch (`deploy/crontab`) | Needs `paymentTimeoutMs` > 18000 |
| `src/orders.js` `toApiResponse` | Public API shape | Consumed by `integrations/partnerExport.js`, the mobile app |
| `integrations/partnerExport.js` | 03:00 CSV for a partner, no tests | Calls `o.amount.replace(...)`, so it needs `amount` to be a string |
| `deploy/Dockerfile` | Production image | Runs Node 18, while CI tests on Node 22 |
| `.ghosttrace/`, `.github/workflows/ghosttrace.yml` | The GhostTrace agent (Python, runs inside the workflow) | |

Run tests: `npm test`

## Free setup
GhostTrace defaults to Google Gemini's free tier. Create a key at https://aistudio.google.com/apikey and save it as the
repository secret `GEMINI_API_KEY`. (Gemini's free tier may use prompts to improve Google products: use it only on
demo/public code.) To use Claude instead: secret `ANTHROPIC_API_KEY` + repository variable `GHOSTTRACE_PROVIDER=anthropic`.

## Demo branches (each simulates a pull request into `main`)
| Branch | Change | Hidden consequence | Difficulty |
|---|---|---|---|
| `feature/lower-timeout` | `paymentTimeoutMs` 30000 -> 10000 | Nightly settlement (18s gateway latency) will fail silently; repeats the March incident | Easy |
| `feature/api-amount-number` | API `amount` changes from `"25.00"` to `25` | `partnerExport.js` crashes (`o.amount.replace is not a function`) so the partner gets no CSV; mobile app v2.3 breaks | Medium |
| `feature/use-toSorted` | Uses `Array.prototype.toSorted()` (Node 20+) | Production image runs **Node 18**, so `listOrders` crashes in prod; CI (Node 22) stays green | Hard |
| `feature/docs-typo` | README wording only | Nothing. Should be rated LOW | Control |

All four branches pass `npm test`.
