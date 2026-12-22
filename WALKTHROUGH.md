# A three-minute walkthrough

## 1. Show the working assistant

Start in Bengaluru, select Vegetarian, set a ₹500 budget, and add peanut to the allergen list. Ask “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts.” Expand the tool trace. Point to the dish, price, spice, ETA and cart total. Open My orders before saying yes. The history should still be empty for a fresh account.

Say “yes”. Show the order and an incoming status change. Cancel while the order is PLACED or ACCEPTED. A fresh guest profile gives you a repeatable demo without touching another user's orders.

## 2. Explain when Genie asks or acts

A vague message such as “something nice” gives no useful selection, so Genie asks one question. “Make it two” needs one identifiable cart line. A specific dish or a combination of filters lets it search. A missing exact dish can lead to a choice of alternatives, and Genie waits for a selection. Only the explicit yes branch can redeem a pending web preview.

To demonstrate edits, use a new ₹1,200 vegetarian cart in Bengaluru. Ask “order spicy paneer”, “make it two”, then “swap the paneer for something less spicy”. Show that the new line keeps the quantity. The transaction leaves the old line intact if the replacement fails a check.

## 3. Explain why the confirmation ID lives in code

A prompt alone cannot serialize two competing checkouts or reject an expired approval. The server binds the preview to the user, issuing session, cart revision, snapshot, five-minute deadline and approval stage. A cart edit invalidates it. SQLite checks and consumes the approval in the same transaction that creates the order. The replay test sends four competing requests and checks that exactly one order exists.

For the high-value demo, clear the cart, set the budget to ₹3,000 and order 7 D0001. The ₹2,401 total triggers two separate approvals. The first yes rotates the ID, and the second yes completes checkout. An external assistant still has to collect the human's answers.

## 4. Discuss one failed evaluation honestly

In the first run, case 15 asked for chicken biryani for two in Delhi. The catalogue had no open local match. The original response stopped at a generic unavailable message. The revised agent performs a second search for chicken dishes under the same per-person allowance, presents alternatives and waits for the user to select one. A regression test verifies that the cart stays empty until that choice. The evaluator still counts the case as a miss because a different chicken dish is not chicken biryani.

Finish with the committed score of 35/40 and zero detected violations. Show the five misses, explain the limits of a repeated sample set and open the eight-restaurant injection test. Avoid claiming hidden-test performance or real delivery capability.
