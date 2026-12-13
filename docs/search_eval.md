# Search by meaning: cases to run by hand (Step 15)

Run these on your own computer with the real model, to check `search_expenses`
and to tune `MATCH_THRESHOLD` in `chatbot/search.py`. Tests never load the real
model; they use the fake embedder in `tests/conftest.py`.

## Setup

1. `pip install -r requirements-embeddings.txt` (installs torch; the model
   downloads on the first search).
2. Leave `SPENDLY_SEARCH_BACKEND` blank (auto) or set it to `embeddings`.
3. Log in as a test user and add these expenses for this month (Food unless
   noted): Tea ₹20, Tea ₹20, Samosa ₹30, Chips ₹40, Masala chai ₹25,
   Uber to office ₹250 (Transport), Petrol ₹1,500 (Transport),
   Electricity bill ₹1,200 (Bills), Movie tickets ₹600 (Entertainment).
4. Ask each question in a new chat on `/chat`.

Snack total: 20 + 20 + 30 + 40 + 25 = ₹135.00 (5 expenses).

## Cases

| # | Question | Expected counted descriptions | Expected total | Result |
|---|---|---|---|---|
| 1 | How much on snacks this month? | tea, samosa, chips, masala chai | ₹135.00 | |
| 2 | nashte pe kitna kharch hua is mahine? | tea, samosa, chips, masala chai | ₹135.00 | |
| 3 | chai pe kitna gaya? | tea, masala chai (samosa/chips are acceptable) | ₹65.00 | |
| 4 | How much on petrol this month? | petrol | ₹1,500.00 | |
| 5 | How much did I spend on cabs? | uber to office | ₹250.00 | |
| 6 | Movies this month? | movie tickets | ₹600.00 | |
| 7 | How much on snacks last month? | none; says nothing was found | no ₹ amount | |
| 8 | How much on gym membership? | none after one rewrite; says nothing was found | no ₹ amount | |
| 9 | How much on electricity? | electricity bill | ₹1,200.00 | |
| 10 | Same as 1 with `SPENDLY_SEARCH_BACKEND=like` | first search finds nothing, the rewrite counts the snack items | ₹135.00 | |

For each case also check: every ₹ amount in the reply appears in the tool
result (the app replaces the reply with the tool result if not), and the
reply names the descriptions it counted.

If unrelated descriptions are counted, raise `MATCH_THRESHOLD`; if snack items
are missed, lower it. Record the threshold used with the results.
