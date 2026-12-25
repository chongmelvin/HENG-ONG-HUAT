# finbot: a personal finance Telegram bot (v1, v1.5, v2)

A single-user bot that lives in your private Telegram group. Type `chicken rice 5.50 paylah`; get budgets, net worth,
money owed by friends, reminders, vouchers, claims, travel mode, investments, rewards and monthly and yearly PDF
reports. Data lives in **your own Google Sheet**. Built from the PRD (v4) and tested against its sample flows.

```
chicken rice 5.50 paylah
✅ Saved lah. S$5.50, Food, PayLah, Alone, today.
🟢 Monthly budget left: S$1,240 of S$2,000. 🟢 Food left: S$310 of S$600.
```

## What is in the box

| Release | What | Where |
| --- | --- | --- |
| **v1** | Setup wizard (15 steps); free-text, comma-form and guided entry that accepts typed new names; backdating; named people and `/with`; splits and `/settle`; budgets (Monthly vs Yearly), traffic lights, personality and scolding; refunds; bills; `/help` PDF guide; safeguards (duplicates, large amounts, PIN) | `bot/`, `core/`, `parsing/`, `messaging/` |
| **v1.5** | Accounts, transfers, snapshots and zero-tolerance reconciliation (fixed vs variable assets); savings buckets; cards; insurance incl. MediSave/CPF-paid premiums; claims; named voucher batches with links; big-ticket items and receipts; monthly message + PDF + calendar image; guided review | `core/networth.py`, `core/claims.py`, `reports/` |
| **v2** | Trips and FX; holdings with automatic prices, `/buy` (fractional, by S$ or units) and monthly plans with daily reminders; rewards and expiry; card audit and comparison; best card; subscriptions, loans, annual plan; yearly report; read-only LLM questions | `v2/` |

## Quick start

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q                      # no network needed
python scripts/seed_demo.py              # sample monthly and yearly PDFs
```
Deploying: see [docs/DEPLOY.md](docs/DEPLOY.md). Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
The sample chats and test cases from the PRD: [docs/sample-flows-and-test-cases.md](docs/sample-flows-and-test-cases.md).

## Commands, templates and formats

`/commands` in the chat lists every command in one message (no PDF needed), `/help <command>` gives a one-line reminder with an example, and `/templates` gives a copy-paste form for every input. Telegram's native "/" menu is filled from the same list, and so is the PDF guide, so none of them can drift.

- **Inputs are comma-separated**: `DBS Bank, bank, 18200.50`. Spaces and capitals don't matter; trailing optional fields can be dropped; leave an empty slot to skip one in the middle (`…, DBS Bank, , notes`). In setup you can paste several lines at once; good lines are saved even if another fails.
- **Dates are `dd mmm yy`**: `31 Dec 26` (`2026-12-31` is refused with the example). Months are `Oct 26`. Entries also accept `y`, `-2d` and `12 oct`.
- **Entries**: quick text works (`chicken rice 5.50 paylah`, `grab 12 cc with bob at harbourfront`). The comma form lists the payments, so you name the voucher yourself: `Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH` pays S$5 from the 2026 CDC voucher and S$1.80 from PayLah. Extras after the payments: `with Bob Alice`, `at Orchard`, `split`, `#claim Acme`, a date.
- **Linked top-up**: `/topup PayLah, DBS Bank, 50` (or `PayLah, ewallet, 85, DBS Bank, 50` in setup). If spending would take PayLah below zero, the bot first records a transfer from DBS Bank, in steps of S$50 (blank = the exact shortfall). A top-up is a transfer, never spending, and is removed with its entry.
- **Typing a new name creates it**: while a question is open (category, account, people, place) a typed reply is the answer, and a new name is simply created. A name one typo away from an existing one is asked about first. `/cancel` drops a question; questions expire after 15 minutes.

Setup is 15 steps: Basics, Security, Access check, Categories, Budgets, Accounts (with balances), Credit cards (with the balance owed and the account you pay the bill from), Income, Bills, People, Places, Insurance, Vouchers, Investments, Finish. Finish saves your starting balances as your first snapshot, so `/snapshot` is only needed from month-end.

- **Paying a credit card bill is a transfer, never spending**: the card step creates the payment reminder; tapping Paid moves money from your bank to the card, so purchases are counted once (when you logged them).
- **Currencies**: brokerage cash can be held per currency (`Tiger, 500, USD` makes `Tiger USD`); a holding trades in its own currency (`…, 1800, Tiger, USD`); buying a USD stock uses USD buying power, or converts from an SGD account at the day's rate. Balances are entered and reconciled in each account's own currency, so exchange-rate moves never create a gap; net worth converts at rates stored with each snapshot. Spending, income and repayments stay in SGD. Not tracked: foreign-currency bank accounts for spending, FX gain split out of share returns (gains are in the holding's currency), foreign-currency fees.

- **Same coin or stock on several platforms**: a holding is a symbol on a platform, so `BTC` on Coinbase and `BTC` on Binance are separate holdings (same symbol on the same platform is refused). `/buy` picks by the paying account's platform, by `BTC@Binance`, or asks; prices are fetched once per symbol; the concentration warning and report chart add platforms together.

## How the tricky rules are implemented

- **Net spend** counts the full amount until a friend repays or a claim is paid; a repayment lowers the month of the *original* expense (`core/ledger.NetIndex`).
- **$80 dinner with Alice and Bob** (`dinner 80 cc split alice bob`): your share S$26.68, they owe S$26.66 each (leftover cents are yours), the budget drops S$80 until they repay, money owed counts as a fixed asset so it never shows as a reconciliation gap.
- **Spent with** = your share of each entry, counted in full per person present; repayments never change the ranking.
- **Card audit and comparison run on what the card CHARGED** (`v2/cardanalysis.py`, `/cards spend`, `/cards compare`). A S$80 dinner split three ways on one card is S$80 charged before and after friends repay; only your net spend shrinks. Miles are estimated month by month with caps and minimum spend applied to the whole month (`bestcard.month_earn`). The question tools expose `paid_on_account` for the same reason.
- **Reports are configuration-driven**: rename a category, close a card or add a policy and the next report adapts; history keeps its stable IDs.

## Staying inside the Google Sheets quota

Measured with a request-counting fake of the Sheets API (`tests/test_sheets_repo.py`); a batch request counts as one request:

| | before | now |
| --- | --- | --- |
| first ever start | 76 writes + 77 reads | 2 writes + 2 reads |
| every restart | 77 reads | 2 reads |
| setup wizard (minimal path) | ~130 writes | ~23 requests |
| plain expense | 5 writes | 1 request (2 rows) |
| split dinner | 7 writes | 1 request |
| `/invest` refresh, 10 holdings | 20 writes | 1 request |
| `/people merge`, 40 entries | 42 writes | 1 request |

How: all tabs are created in one batch; one read loads and header-checks the whole Sheet; reads are then served from memory; writes are queued and sent in one `values:batchUpdate` (spaced at least 1.5 s apart, retried with backoff, never dropped); deletes blank a row instead of shifting rows; pending questions and message ids are memory-only. After a restart, send `/setup` to resume the wizard; half-answered questions and old buttons are gone by design.

## Testing

`tests/` has ~110 tests: domain rules, parser, every engine flow (including the unhappy ones from the test-case file), setup wizard, jobs, reports and PDFs, Telegram adapter, webhook server, Sheets repo against a fake spreadsheet, and the LLM tool loop with a scripted client.

## Known gaps (read before relying on it)

These are honest limits of this first build, not hidden behaviour:

1. **Never run against live services.** Telegram, Google Sheets, price feeds, FX and the LLM were exercised only through fakes and stubs. Run `scripts/check_setup.py` and do a dry run in a throwaway group and Sheet first.
2. **Price sources are placeholders.** `YahooProvider` uses an unofficial endpoint and `CoinGeckoProvider` a public one. Pick a source you trust (PRD open question) and implement `PriceProvider`.
3. **`/calendar` in chat is a text grid**; the colour calendar is in the PDF.
4. **PDF retry** after a failed render is a manual button, not a timed retry.
5. **Earn rules, subscriptions, loans and the yearly plan** are added with commands (`/rewards rule`, `/subs add`, `/loans add`, `/yearplan add`), not wizard steps. Everything else has a setup step.
6. **Google Sheets has a quota** (about 60 read and 60 write requests per minute per user). The storage layer is built around it (see below), but it still has no transactions. Fine for one user; migrate to SQLite/Postgres past about 50,000 rows (the `Repo` interface makes that a one-file change).
7. **Concurrency:** one process, one user. Run a single replica.
8. **Security:** the PIN is hashed, but it travels through Telegram before the bot deletes it. Group chats are not end-to-end encrypted. See PRD 9.4.
9. **Card and voucher rules are yours to enter and re-verify.** The bot never states them from memory.
10. **Typed new names have no per-item Undo.** `/undo` removes the entry; a wrongly created friend, account or category can be fixed with `/people set|rename`, or `/settings`.
11. **Open questions live in memory**, so after a restart they (and old buttons) are gone; send `/setup` to resume the wizard.
12. **CPF is not tracked.** MediSave/CPF-paid premiums are recorded as a source and a reminder only.
13. **No sell flow yet** for investments; `/buy` records purchases and the holding can be corrected in the Sheet.
