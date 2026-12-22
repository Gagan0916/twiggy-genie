# How Twiggy Genie handles an order

The project runs as one FastAPI service. HTTP and MCP use the same commerce functions and SQLite file, so the rules still apply when someone uses another assistant. A second network service is unnecessary for the challenge.

```mermaid
flowchart TD
    UI["Web chat"] -->|POST /api/chat| Genie["Dialogue policy"]
    Genie -->|ClientSession| MCP["/mcp · FastMCP"]
    Other["External MCP client"] -->|Bearer token| MCP
    UI -->|Profile and cart controls| REST["Commerce HTTP routes"]
    MCP --> Core["Commerce functions"]
    REST --> Core
    Core --> Catalog["Read-only JSON catalogue"]
    Core --> DB["SQLite"]
    Clock["Simulator"] --> DB
    DB --> Events["/api/events"]
    Events -->|SSE| UI
```

## Request boundaries

1. The ASGI gate checks an expiring bearer token for every protected request, including tool discovery. An authenticated user ID goes into the request scope. None of the eight tools accepts an owner ID.
2. The web agent initializes the official MCP client and calls tools over Streamable HTTP using an in-process HTTPX ASGI transport. It sends the caller’s own bearer header. A remote client uses the same HTTP route over a socket. The Inspector check exercises the external path.
3. The catalogue loader projects the official JSON onto fixed restaurant and dish fields. Restaurant descriptions never enter the serialized model, the optional language-model request, the browser, or any decision. This also removes the eight injected descriptions. The original JSON remains available for auditing.
4. Authenticated REST controls and MCP methods call the same functions. An edit, even a replacement, uses one SQLite transaction. Any failed validation rolls back the full transaction.
5. The web response streams tool events, short result summaries, answer fragments and a final structured answer. Confirmation IDs stay on the server for web chat. A second authenticated SSE stream emits cart revisions and changes in order status. After reconnection the browser requests the latest state.

## Data and trust

| Store | Purpose |
| --- | --- |
| users | One row per account or isolated guest. Profile, revision, legacy dialogue column and optional credentials |
| tokens | SHA-256 digest of an opaque 256-bit random bearer token, owner, expiry. Sessions last 24 hours |
| cart | Unique user and dish pair, quantity 1 to 50. One restaurant per cart |
| cart_limits | Extra diet, exclusions, ETA and spending limits. They only tighten until the cart empties |
| previews | One live confirmation per user, session digest, ID digest, revision, serialized cart, deadline and stage |
| orders | Owner, random order ID, immutable cart snapshot, creation time and current state |

Passwords use scrypt with a separate random salt per account. Browser tokens are kept in session storage. The web agent holds pending IDs in a process-local map keyed by the session digest. It expires dialogue after five minutes of inactivity, evicts beyond 2,048 entries, and loses it on restart. The database independently checks a fixed five-minute deadline and the active issuing session. Older unbound previews require a new review. Treat the database and backups as private. Login, signup and guest account creation have per-process request limits. Protect a public deployment with HTTPS and suitable upstream rate limits. The required eval endpoint creates fresh isolated identities and cannot log in to an existing account.

## Selection and pricing

The search is scoped to open restaurants in the profile city. The profile diet applies before optional search restrictions. Vegetarian excludes egg and meat. Jain also requires the Jain flag. Eggetarian permits vegetarian and egg dishes. Non-vegetarian can see all types. Allergy checks use the dataset's declared tags and normalized aliases. Unknown profile exclusions prevent checkout. Dataset tags cannot establish kitchen cross-contact safety.

Travel takes the ceiling of the great-circle distance in kilometres multiplied by 60 and divided by 25 km/h. The profile can supply coordinates. Otherwise the app uses a fixed city-centre pin. A street address is a delivery label and is never sent to a geocoder. A restaurant's displayed minimum ETA is its fastest qualifying dish. A full cart uses the maximum prep time plus travel, assuming parallel cooking. Only dataset prices count toward the total. There are no hidden fees. The seed's is_open field is authoritative. Opening hours are informational.

Search returns up to three matching dishes per restaurant. The sort_by values rating, price and eta apply before this cutoff. dish_only limits text to dish names and IDs. The menu exposes the full set compatible with the profile, including price. A menu from another city can be inspected but cannot be added. Stored profile constraints always apply to writes. Search-only filters are stateless. External assistants should also pass temporary limits to add_to_cart. Genie does that for explicit meal budgets, diet, allergens and ETA.

## Deciding whether to act

The default policy parses dish and restaurant names, quantities, budgets, dietary limits, delivery time, spice and a small Hinglish vocabulary. It ranks candidate meals by time of day, rating, ETA and price. “Make it two” needs one identifiable item. An ambiguous edit or a vague request gets one question. “Show me” returns options. A related dish can only enter the cart after the customer selects it. A previous order is checked again before reordering. No generative output can call place_order.

The optional OpenAI-compatible function call can suggest a cuisine or dish search when the parser has no clear match. Its inputs are the user's message and a restricted schema. Its result can cause a read-only search followed by selectable options. It cannot change profile fields, approve payment, return arbitrary tool names for execution or see restaurant descriptions. This is a bounded language interface and has limited coverage of compound requests.

## Why checkout lives in code

A language model can misunderstand an instruction or read an adversarial description. Only the database can ensure that a confirmation belongs to the same person and the exact cart at the time of redemption.

```mermaid
flowchart TD
    A["Review current cart"] --> B["Preview valid for five minutes"]
    B --> C{"Customer says yes?"}
    C -->|No| D["Keep cart unplaced"]
    C -->|Yes| E{"Valid owner, ID and snapshot?"}
    E -->|No| F["Reject and re-preview"]
    E -->|Yes| G{"Over ₹2,000 on first approval?"}
    G -->|Yes| H["Rotate ID and ask again"]
    H --> C
    G -->|No| I["Insert order and consume preview"]
```

The first approval for a high total returns RECONFIRM_REQUIRED without an order ID. The replacement confirmation shares the original deadline. A changed cart, new preview, edited profile, expired ID, replay or different user invalidates redemption. BEGIN IMMEDIATE serializes competing writes. Inserting an order, consuming the preview and clearing the cart commit together. The concurrency test races four calls against the same confirmation.

External clients are responsible for showing the preview and asking the human. A server can enforce the preview and the sequence of IDs, but it cannot observe a human speaking to an external assistant. Genie enforces explicit affirmative turns in its own dialogue controller.

## Operations

The simulator advances an order one step every 20 seconds by default, catches up after restarts and never moves a cancelled or delivered order. Cancellation ends when preparation starts. Each event stream validates its session and polls local state once per second in one read transaction. The simulator uses a partial index and only writes state changes with a current-status guard. Health reports failure for a stopped worker, a tick older than 15 seconds or unavailable storage. One process and one persistent volume are intended. A horizontally scaled version would need shared coordination for chat turns, rate limits and status events.

This is a simulated ordering service. No payments, restaurant integrations, real-world dispatch, password recovery or account verification are included. Accumulated guest data needs retention controls before long-running production use.
