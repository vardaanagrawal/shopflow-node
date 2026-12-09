# ShopFlow JS (GhostTrace demo project, Node.js)

A small order and payment service used to demo GhostTrace AI. Zero npm dependencies: `node --test` is the
test runner.

## Layout
- `src/`: HTTP API, orders, payment client, config loader
- `config/default.json`: runtime settings
- `jobs/`: scheduled batch jobs
- `integrations/`: exports for external partners
- `deploy/`: Dockerfile and crontab
- `test/`: unit tests (`npm test`)
- `.ghosttrace/` + `.github/workflows/ghosttrace.yml`: the GhostTrace agent (Python, runs inside the workflow)

## GhostTrace setup (free)
Create a free Gemini key at https://aistudio.google.com/apikey and save it as the repository secret
`GEMINI_API_KEY`. (Gemini's free tier may use prompts to improve Google products: use it only on demo/public code.)
To use Claude instead: secret `ANTHROPIC_API_KEY` + repository variable `GHOSTTRACE_PROVIDER=anthropic`.

## Demo branches (open each as a pull request into `main`)
`feature/lower-timeout`, `feature/api-amount-number`, `feature/use-toSorted`, `feature/docs-typo`

All of them pass `npm test`. What each one secretly breaks is in ANSWER-KEY.md, which is deliberately
kept outside this repository so GhostTrace can't read it. Look only after you've seen the reports.
