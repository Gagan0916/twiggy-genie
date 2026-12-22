# Initial inspection and remediation order

**Review date** 21 December 2026. Public source Gagan0916/twiggy-genie at 3a04db91beecabc88c0ace8793a308335a600d41. The original local commit c800251 contains the same 39 file blobs. The connector verified each blob. The local checkout and disposable databases are the only test targets. No cloud credentials or customer records are required.

## Observations before implementation

The frontend starts a guest account, stores its opaque bearer in session storage and opens two streams. The ASGI gate identifies the account, the chat planner calls FastMCP over HTTPX, and REST and MCP share transaction functions. SQLite uses WAL. An in-process simulator moves orders and an SSE reader polls for changes. The optional LLM proposes a search. There is no external payment or dispatch.

The original 14 tests pass. Ruff reports 21 style or dependency-default checks. Bandit flags one wildcard setting, which is on a mounted SDK rather than a separately listening socket. pip-audit reports five advisories for MCP 1.29.0. The original installation resolved 31 runtime packages. Directory inspection includes package modules, frontend sources and assets, raw data, scripts, tests, workflow, deployment files, documentation and the recorded evaluation.

## Priorities recorded before changes

- **P0 · order intent and restrictions.** Make cancellation exact. The planner currently defaults a partial reference to the latest order. Recheck temporary constraints on quantity edits, swaps and reorders. Keep ambiguous follow-ups from adding a random item. Remove the plaintext pending ID from persistent dialogue. Prevent another session from answering an unseen preview. Preserve the original two-step external MCP contract and document the boundary of human approval.
- **P0 · dependencies.** Test MCP 1.30.0, the first 1.x fix reported by the scanner. Freeze what passed, with integrity hashes. Do not infer that all advisory paths are reachable.
- **P1 · admission and resource limits.** Bound ordinary HTTP bodies, password work, chat and event streams. Validate origins, typed identifiers and JSON bodies. Apply headers to early failures. End streams on session revocation. Make chat turn admission atomic.
- **P1 · model and catalogue.** Restrict the optional model to a bounded HTTPS response carrying exactly one recognized search function. Keep opaque values out of tracebacks. Restrict seed fields and browser rendering. Exercise harmless text fixtures and mocked model replies.
- **P1 · storage and latency.** Move blocking persistence off async request paths. Add an active-order index and measure against identical synthetic state. Handle transient database contention and monitor simulator liveness.
- **P2 · UI, CI and deployment.** Check responsive UI and voice controls, session expiry and event reconnection. Limit image build inputs, pin CI actions and review volume ownership. Add regression and verification evidence.
- **Release gates.** Rerun original and new tests, sample cases, scans, real local transport and headless browser checks. Record negative results, retained product decisions and anything that requires external validation. Do not publish or deploy.
