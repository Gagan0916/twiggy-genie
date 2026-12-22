# Architecture and trust boundaries

[Inventory](evidence/inventory.json) records the 39 original paths and Git blob matches. The original source commit is 3a04db91beecabc88c0ace8793a308335a600d41. The baseline retained in the local branch is c8002519dbc5af49da4e81a196acf5dd56412fd2. The web-published history and local history have different commit IDs. The public revision was checked again on 22 December.

```mermaid
flowchart TD
    UI[Browser and optional speech] -->|Bearer REST and SSE| Gate[ASGI admission gate]
    Ext[External MCP client] -->|Bearer Streamable HTTP| Gate
    Gate --> HTTP[FastAPI controllers]
    Gate --> MCP[FastMCP tools]
    HTTP --> Agent[Chat turn policy]
    Agent -->|Official SDK via ASGI| Gate
    Agent -. Optional search proposal .-> Model[Configured HTTPS model]
    HTTP --> Service[Commerce functions]
    MCP --> Service
    Service --> Catalog[Validated local JSON catalogue]
    Service --> DB[(SQLite WAL)]
    Worker[Elapsed time simulator] --> DB
    HTTP -->|Identity and event snapshots| DB
```

## Repository map

| Area | Responsibility and observations |
| --- | --- |
| twiggy/main.py, boundary.py | ASGI startup and shutdown, HTTP admission, routes, chat task, worker health and authenticated SSE. Gate is extracted from main. The browser and external client share one Uvicorn process. |
| twiggy/store.py, commerce.py | Transactions, identities, order status, snapshot checks, restrictions, search and pricing. REST and MCP reuse the same mutations. The order history and partial active index serve different queries. |
| twiggy/catalog.py and data | The two seed JSON files supply 120 restaurants and 3,000 dishes, 25 per restaurant. IDs, types and counts are checked. No database seed import is required. Descriptions never enter projected records. data/intents.json is consumed only by evaluation. data/README.md describes the upstream dataset. |
| twiggy/protocol.py | Stateless HTTP with JSON responses, official SDK client, typed inputs and outputs, closed raw argument schemas, thread offload and short trace summaries. No dynamic tool registration from model responses. |
| twiggy/agent.py, language.py | Finite conversational state, English and Hinglish parsing, time-of-day ranking, one-step selection, repeat orders and optional OpenAI-compatible search extraction. No model keys are required. |
| twiggy/static | index.html, app.js and ui.css implement chat, cart, preferences, account, mobile drawer and order history. Two SVGs, three food JPEGs, local font and font license are static assets. Both SVG files parsed and the browser loaded images. Voice is provided by browser APIs. |
| scripts and tests | evaluate.py runs the original sample set. inspector.sh is an optional Node CLI integration. verify_local.py and benchmark.py are isolated Python checks. The tests use unittest, TestClient, mocked providers, real SQLite and optional Playwright. Empty package initializers are intentional. |
| Deployment | Dockerfile, compose.yaml, render.yaml, .dockerignore, .gitignore, requirements files, run.command and .github/workflows/test.yml. Render remains a paid single-instance blueprint. GitHub Actions runs on push or pull request, with read-only repository permission. No deployment workflow was executed. |
| Documentation | README.md covers setup, the contract and historical evaluation. ARCHITECTURE.md describes the state machine. WALKTHROUGH.md provides demo notes. eval-results.json remains the historical output. This directory holds the audit comparison. |

## HTTP interface and ownership

| Route | Behavior | Verification |
| --- | --- | --- |
| GET /, /static/*, /health | UI, fixed assets and health. Framework docs at /docs, /redoc and /openapi.json remain enabled. | REST cycle, Chromium, worker fault and loopback startup. Documentation views were not browser-tested. |
| POST /api/signup and /api/login | Validate credentials, derive salted scrypt hash or compare, issue 24-hour opaque token | login_profile_and_logout and browser signup |
| POST /api/eval/token | Always creates a new isolated test account. The guest UI uses it. | fresh helper, loopback and 40 cases |
| POST /api/logout | Revoke the presented session and associated preview | session scope test, browser reconnect, live SSE |
| GET and PUT /api/profile | Read or replace city, coordinates, address, diet, allergens and budget. Replacement clears cart and preview. | login_profile_and_logout, bad_arguments_do_not_edit and desktop profile |
| GET /api/restaurants and /api/restaurants/{restaurant_id}/menu | Eligible open local search, full compatible menu and delivery flag. ETA uses prep plus Haversine travel rounded up at 25 km/h. Missing coordinates use city centre. The open flag is authoritative. | filter_eta_and_menu, ranking_and_dish_query and REST cycle |
| GET, POST and DELETE /api/cart | Read, add, set, remove, replace and clear. One restaurant and up to 50 portions per line. Prices are integer INR. | REST cycle, edit, rollback and browser checks |
| POST /api/orders/preview and POST /api/orders | Bind digest and snapshot, verify current live session and consume once under a write transaction. | expiry, concurrent replay, high-value and REST cycle |
| GET /api/orders, GET /api/orders/{oid}, POST /api/orders/{oid}/cancel | Latest 20 orders, individual tracking, owner-only cancellation before preparation | REST cycle, isolation and lifecycle |
| POST /api/chat, GET /api/events | Per-turn trace, word and result stream. Separate stream sends revision and status updates with heartbeat. | Chat tests, SDK loopback and browser |
| /mcp | Authenticated Streamable HTTP. Stateless POST transport was exercised, including initialization and discovery. | scripts/verify_local.py and discovery_and_auth |

## Transaction and model boundaries

1. The gate derives uid from the bearer. A profile is authoritative across channels. Search arguments narrow results. Temporary limits become durable for the cart when submitted with an edit. A search alone does not change the cart.
2. All eight tools call shared commerce functions. search_restaurants and get_menu are reads. add_to_cart validates the resulting whole cart. view_cart recalculates it. preview_order saves one live preview per user. place_order rechecks owner, session, deadline, revision, contents and eligibility. track_order and cancel_order scope the order ID to the owner.
3. Edits use BEGIN IMMEDIATE. Failures roll back the entire edit, including any replacement. The confirmation stage above ₹2,000 returns a second ID with the same deadline. A successful transaction inserts one order, clears cart and limits and invalidates the preview. There is no payment gateway.
4. Orders advance through PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. The clock is based on creation time. Cancellation is terminal and also checks elapsed time. The worker catches up at startup.
5. Genie resolves references against the last revision. An unclear edit triggers a question. The optional model receives unrecognized text and a single search schema. It cannot originate mutating calls. Generic failures clear pending authorization. A process restart loses conversation choices. The durable cart survives.

## Maintainability

A large turn dispatcher and a single browser script remain. Reduce coupling by extracting typed intent, edit and rendering functions as the grammar grows. Cross-check the duplicated city and diet labels in the browser against the backend. Keep the legacy users.dialog column until an approved migration and backup plan. No seed or licensed asset was removed. Replacing the repeated profile and eligibility rules with one shared commerce layer was already a strength of the original project.
