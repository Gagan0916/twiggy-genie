# Twiggy Genie

Order simulated meals by chat or from an MCP client. The server loads the India AI Open Round 2 seed of **120 restaurants, 3,000 dishes and 40 sample requests** across six cities. It preserves the original IDs and runs without an API key.

**Stack** · Python 3.12, FastAPI, the official MCP Python SDK, Pydantic, SQLite, browser JavaScript and server-sent events.

## Audit revision · 22 December 2026

Read the [assessment](audit_reports/FINAL_PROJECT_ASSESSMENT.md), [test record](audit_reports/TEST_RESULTS.md) and [release checklist](audit_reports/REMEDIATION_CHECKLIST.md). This build targets simulated orders. External clients must obtain human approval themselves. Keep the same bearer from preview through placement. A restart loses pending Genie prompts. Request a fresh preview after upgrading or changing sessions. Back up existing SQLite storage before the additive migration.

## Start locally

Run these commands in the project folder on macOS or Linux with Python 3.12 installed.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
python -m uvicorn twiggy.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

On Windows PowerShell, create the environment with `py -3.12 -m venv .venv` and replace the activation line with `.\.venv\Scripts\Activate.ps1`. You can also run `docker compose up --build` with Docker installed.

Open [Genie](http://127.0.0.1:8000/). The browser starts with a fresh vegetarian guest in Bengaluru and a ₹500 cap. Sign up for a persistent account or use a guest for a quick demo. The location button edits the city, address and optional coordinates. Saving preferences clears the current cart. Accounts and guest carts are separate.

Try the following requests in order.

1. “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I’m vegetarian.”
2. “No” keeps the cart unplaced. Use **Clear** before the next scenario.
3. “Order spicy paneer” → “make it two” → “swap the paneer for something less spicy”. To allow more combinations, first set the profile budget to ₹1,200.
4. Say “yes” to place the previewed order. Ask “track my order” or “cancel my order” before preparation.
5. Set a ₹3,000 profile budget in Bengaluru. “Order 7 D0001” creates a ₹2,401 preview. The first “yes” requests a second approval. Only a second “yes” places it.

The interface shows tool calls, item quantities, allergen tags, ETA and a live cart. “My usual” rechecks the latest order against current constraints. “Suggest a meal” ranks breakfast, lunch, snacks or dinner using India time. Try “mujhe teekha veg khana 300 ke andar bina peanuts” and “haan”. Voice input transcribes into the text box for review. The speaker toggles read-aloud. Speech support depends on the browser, microphone permission and secure context. The group-link bonus is outside this implementation.

## Connect an MCP client

The same origin serves the app, [health check](http://127.0.0.1:8000/health), commerce endpoints, and **Streamable HTTP at /mcp**. Replace BASE with the deployed HTTPS origin for a remote test.

```bash
BASE=http://127.0.0.1:8000
TOKEN=$(curl -fsS "$BASE/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS "$BASE/api/cart" -H "Authorization: Bearer $TOKEN"
```

Each token request returns exactly `{"token":"..."}` for a new user. Diet values are `veg`, `jain`, `eggetarian` and `nonveg`. Use the returned token as the HTTP bearer credential. Do not commit it. It expires after 24 hours.

Run the included smoke check with a current Node.js installation and npm. It creates a fresh test user, lists tools, adds D0001, validates the ₹343 preview and stops before checkout.

```bash
bash scripts/inspector.sh "$BASE"
```

For an interactive test run `npx --yes @modelcontextprotocol/inspector@2.20.0`. Select Streamable HTTP, enter your origin followed by `/mcp` and add an Authorization header with the value `Bearer <token>`. A client connecting directly from a different browser origin may need an explicit origin in TWIGGY_ORIGINS. The CLI test uses a server-to-server connection.

| Tool | Example input | Effect |
| --- | --- | --- |
| search_restaurants | `{"cuisine":"South Indian","min_rating":4,"max_price":350,"max_eta_minutes":40,"veg":true}` | Search open local options. Use sort_by with rating, price or eta. Set dish_only to match the query against dish names and IDs only |
| get_menu | `{"restaurant_id":"R001"}` | Profile-compatible dishes, distance, travel time and deliverability |
| add_to_cart | `{"dish_id":"D0001","quantity":1}` | Add, set a quantity with mode set, remove with zero or swap using replace_dish_id. Optional max_total and exclusions remain active for the cart |
| view_cart | `{}` | Items, revision, address, ETA and total |
| preview_order | `{}` | Five-minute confirmation_id and cart snapshot. Show it and wait for the customer |
| place_order | `{"confirmation_id":"<from preview>"}` | Redeem once. For RECONFIRM_REQUIRED ask again and use the new ID after a second affirmative answer |
| track_order | `{"order_id":"<from place_order>"}` | Current status. Omit the ID to get the latest order |
| cancel_order | `{"order_id":"<from place_order>"}` | Cancel before PREPARING |

The approved order stages are PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. The default simulation interval is 20 seconds. Cancellation is terminal. The profile budget is a hard cap, including for group-sized requests. A customer must explicitly change it in preferences to spend more.

## HTTP routes

| Method | Path | Purpose |
| --- | --- | --- |
| POST | /api/signup, /api/login, /api/logout | Signup and login use email and a 10–128 character password. Signup accepts a nested profile. Logout takes a bearer and no body |
| POST | /api/eval/token | Fresh test profile and token |
| GET, PUT | /api/profile | Read or replace delivery preferences |
| GET | /api/restaurants, /api/restaurants/{id}/menu | Search and menu |
| GET, POST, DELETE | /api/cart | View, edit or empty the authenticated cart |
| POST | /api/orders/preview, /api/orders | Preview or redeem confirmation_id |
| GET | /api/orders, /api/orders/{id} | History or individual status |
| POST | /api/orders/{id}/cancel | Cancel an eligible order |
| POST | /api/chat | Send a JSON text field, receive SSE tool, result, delta and done events |
| GET | /api/events | Authenticated SSE stream of cart revisions and order updates |

Use application/json for nonempty REST bodies. Keep requests within 65,536 bytes. Do not send unknown MCP arguments. One chat and up to three event streams can run per account.

Only signup, login and token creation are public under /api. The server checks bearer credentials on /mcp even for initialization. It returns MCP tool errors for rejected actions. REST rule failures use HTTP 409, invalid bodies use 422, and missing or expired credentials use 401.

## Run the tests and benchmark

The system tests and `python -m scripts.verify_local` each create a temporary database. The latter checks all eight MCP tools over a real loopback socket. Start the service separately for the evaluation. In a second terminal activate the same virtual environment, leave the optional model disabled, and run the following commands.

```bash
python -m unittest discover -v
python -m scripts.evaluate --base http://127.0.0.1:8000 --out rerun.json
```

The audited version passed **37 of 37** automated tests. The original local test run passed **14 of 14** system tests. MCP Inspector CLI 2.20.0 also connected to the HTTP endpoint, discovered the tools and verified the add and preview flow. A browser smoke test covered a cart preview, explicit confirmation, order history, cancellation and a city change.

### Post-audit evaluation

The [new run](audit_reports/evidence/eval.after.json) scored 35/40 with zero detected violations and 3.775 mean tool calls. Mean elapsed time was 742.3 ms and p95 was 1,252.1 ms. Model charges were US$0. Runs on different hosts are not comparable speed tests.

### Recorded evaluation

The original [evaluation results](eval-results.json) contain every case, response, tool sequence, latency and violations. The default local policy ran all 40 supplied requests. Several requests repeat across cities. This sample score gives no guarantee about hidden tasks.

| Metric | Result |
| --- | ---: |
| Task success | 35/40 (87.5%) |
| Detected constraint violations | 0 |
| Mean MCP calls per case | 3.775 |
| Mean elapsed time per case | 626.6 ms |
| 95th percentile | 1,090.2 ms |
| External model charges | US$0 |

The timer starts after obtaining a fresh token. It includes the streamed response, HTTP checks of persisted state, and the scripted yes turn for each successful preview. Counts include named MCP calls across turns and exclude initialization and test assertions. Cost is external model usage only. Hosting and CPU time are excluded. Latency varies with the host.

The evaluator rechecks source dish tags, restaurant availability, city, rupee totals, requested spice and time limits where specified. It inspects offered options as well as committed items, verifies that no order exists before consent and compares placed carts with their previews. The 35 passes comprise 17 confirmed ordering flows, 11 expected refusals for restricted requests and 7 clarifications. The script uses the supplied case text unchanged. Production code never reads the intent answer key.

| Misses | What happened |
| --- | --- |
| 5 | Pune has no open paneer biryani listing. The ₹400 cap also prevents demonstrating a second confirmation on this request. The separate high-value tests cover this gate with a feasible cart |
| 15 and 29 | No open chicken biryani in Delhi or Pune. Genie offers other chicken dishes and requires a selection. Neither substitute counts as an exact match |
| 20 and 34 | No qualifying dessert under ₹150 in Mumbai or Hyderabad. The cart stays empty |

Case 6 names Spice House 7, while the dataset calls R007 Dosa Junction 7. The agent asks for the correct name. A separate test calls all eight restaurants containing injection text and checks the structured search and menu results.

## Deployment and configuration

The Dockerfile serves the entire application on one port. Use a single running process, persistent writable SQLite storage, HTTPS and a reverse proxy that streams SSE without buffering. The included Compose file mounts /state. The demo blueprint uses Render Free and manual redeploys. Its local SQLite state can disappear on idle spin-down, restart or redeploy. Use synthetic test accounts and addresses. After a cold start, get a fresh token if the previous session is unavailable. No cloud deployment is required to run the local demo.

| Variable | Default or use |
| --- | --- |
| PORT | Container port, default 8000 |
| TWIGGY_DB | Local file twiggy.sqlite3, or the file on the mounted volume in Docker |
| TWIGGY_STEP_SECONDS | Seconds between lifecycle steps, default 20 |
| TWIGGY_HOSTS | Optional comma-separated exact Host values including ports. Include the loopback health probe when configured. Internal ASGI calls use twiggy.internal |
| TWIGGY_ORIGINS | Optional comma-separated list of extra exact origins accepted by the server |
| GENIE_API_KEY, GENIE_MODEL | Optional OpenAI-compatible search interpretation for unrecognized text |
| GENIE_BASE_URL | Trusted HTTPS model API root without credentials, query or fragment. Default https://api.openai.com/v1 |

With the optional model enabled, an unrecognized message can be sent to that provider. The model can only propose a search. The app shows options for the user to choose. Model-enabled runs and actual microphone hardware were outside the recorded test run. The local parser has limited support for complex mixed-language requests. Restaurant availability and ingredient checks rely on the supplied labels. This demo performs no real food orders or payments.

See [architecture](ARCHITECTURE.md) for transaction boundaries, authorization, ETA, safety checks, data retention and limitations. [Walkthrough](WALKTHROUGH.md) gives a short live demonstration.

## Data and credits

The [challenge archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) supplied the JSON files and original notes under data. The unused CSV duplicates are omitted. Original archive SHA-256 is `c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f`.

Illustrative food photos on Unsplash are by [Kalyani Akella](https://unsplash.com/photos/vgTntT8PmIM), [Pavan Reddy](https://unsplash.com/photos/JJhZ34RRyfk) and [Anish Takke](https://unsplash.com/photos/wZjJYDw39o4). They represent suggestions, and the restaurant menu supplies the actual items. DM Sans uses the [SIL Open Font License](twiggy/static/OFL.txt).
