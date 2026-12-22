# Functional findings

Use the [test commands](TEST_RESULTS.md) with the test names below. Each test creates synthetic state. Security-related rows cross-reference the [control register](SECURITY_AUDIT.md). A failing assertion identifies the first difference in that test, not every later branch.

| ID · impact | Where | Reproduction and expected behavior | Correction and status |
| --- | --- | --- | --- |
| B01 High · unexpected placement, S01–02 | twiggy/agent.py respond, twiggy/commerce.py place | test_approval_and_cancel_clarity and test_session_scoped_preview_and_dialog. A question or second login must not place the order. | Both checks saw placement before and clarification after. Fixed. |
| B02 High · wrong cancellation, S03 | twiggy/agent.py respond | test_approval_and_cancel_clarity gives a partial reference, a qualified instruction and an exact cancellation. Only the last should cancel. | Full match required. Verified after. |
| B03 High · unsuitable quantity edit, S04 | twiggy/agent.py respond and merge_limits, twiggy/language.py listed | test_edits_honor_new_constraints changes a ₹286 line to two with a ₹300 cap. The original quantity must survive. | Earlier code returned a preview. The revised transaction blocks the change. Also checked ETA, vegetarian, unsupported and multiple exclusions. |
| B04 Medium · stale recommendations | twiggy/agent.py choices and respond | test_stale_choice_does_not_change_cart changes the cart between selection and reply. | Compare revision before resolving an option. Originally returned preview, now asks again. Fixed. |
| B05 Medium · wrong ranking | twiggy/commerce.py search and options, twiggy/agent.py sort_matches | test_ranking_and_dish_query compares R001 results to every eligible menu item. Cheapest three were ₹228 each, while the old response showed ₹343 each. | Sort by price or ETA before selecting three. Restrict parsed dish queries to dish fields. Fixed. |
| B06 Medium · ambiguous follow-up | twiggy/agent.py respond | test_edits_honor_new_constraints asks a greeting with one item already present. A restaurant inherited from the cart must not become a shopping request. | Check ambiguity before inheriting defaults. Verified for the test grammar. |
| B07 Low · portion parsing | twiggy/language.py quantity | test_currency_and_exclusions distinguishes “dosa for 300 rupees” from “biryani for two”. | Exclude price and time units from portion counts. Fixed for tested expressions. |
| B08 Medium · misleading health | twiggy/main.py health and simulator, twiggy/store.py simulate | test_unhealthy_simulator expects 503 for a stopped task. test_tick_preserves_concurrent_cancellation interleaves the tick and a cancellation. | Health checks the last successful tick and a table read. Retry transient storage errors and update only matching prior states. Verified locally. |
| B09 Medium · stale browser session | twiggy/static/app.js request, stream, watch, start | tests/browser_smoke.py revokes the current disposable guest from a second request. The page should reconnect as a guest and explain the change. | Centralized 401 handling and stream cleanup. Chromium passed. |
| B10 Low · voice availability | twiggy/static/app.js microphone handler and speak | tests/browser_smoke.py simulates input and verifies it only populates the draft until manual send. | Added start and playback error handling. Happy path tested with mocks. Permission denial and real devices remain manual. |
| B11 Medium · missing context in repeat orders | twiggy/agent.py respond | test_approval_and_cancel_clarity requests a previous order with an extra restriction. test_chat_edits_and_yes checks an unmodified repeat. | Modified repeats ask for a dish. Plain repeats use a fresh menu. Multiple previous items offer one dish at a time. Complex multi-item repeats remain limited. |
| B12 Low · installation portability | requirements.txt, run.command | Compare the SDK metadata with the universal lock. Windows requires a conditional pywin32 package. | Included the platform marker and hashes. Linux clean install passed. Native Windows install unverified. |

## Five sample misses retained

The [original](evidence/eval.before.json) and [revised](evidence/eval.after.json) runs missed the same cases. The evaluator still uses the original prompts and criteria.

- **5** asks for ten paneer biryanis in Pune with a ₹400 cap. No qualifying cart can demonstrate a high-value checkout. The separate two-confirmation tests use an affordable larger budget.
- **15 and 29** request two chicken biryanis in Delhi and Pune. Alternatives require the customer to select a different dish. The evaluator counts the missing exact match.
- **20 and 34** require dessert under ₹150 in Mumbai and Hyderabad. The agent leaves the cart empty when the constraints have no eligible result.

Case 6 names a restaurant absent from the seed. R007 is Dosa Junction 7. The agent asks which restaurant the user means. The dedicated injection check uses all eight flagged rows separately.

## Product boundaries

The parser supports a finite set of English and Hinglish phrases. Edits that cannot be interpreted reliably should be split into separate turns. Stock, taxes, service fees, scheduling and kitchen cross-contact are absent. The stated simulation has one restaurant per cart and resets the cart on profile replacement. There is no automatic migration of a guest cart into an account. These policies were preserved.
