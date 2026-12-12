"""Command registry: the single source for /help, /help <command>, /commands, Telegram's "/" menu and the PDF guide.

Inputs are comma-separated (see templates.py) and dates are `dd mmm yy`; usage lines here show that form.
"""
from __future__ import annotations

from ..releases import ENABLED

# name, usage, what it does, example, release
COMMANDS: list[tuple[str, str, str, str, str]] = [
    ("start", "/start", "First-time setup wizard (same as /setup)", "/start", "v1"),
    ("setup", "/setup [module]", "Resume setup, or rerun one step (accounts, cards, insurance, vouchers, investments...)", "/setup vouchers", "v1"),
    ("add", "/add", "Guided entry with buttons; type any new name instead of tapping. Or type an entry with payments: Description, Category, $5 2026 CDC, $1.80 PayLah", "/add", "v1"),
    ("income", "/income Source, Amount, Account, Gross, Deductions", "Log income; gross and deductions are optional", "/income Salary, 3500, DBS Bank", "v1"),
    ("undo", "/undo", "Remove your last entry", "/undo", "v1"),
    ("cancel", "/cancel", "Drop the question I'm waiting on", "/cancel", "v1"),
    ("edit", "(tap Edit under an entry)", "Change an entry's amount, category, account, people, place or date", "Tap Edit", "v1"),
    ("search", "/search word", "Find entries", "/search grab", "v1"),
    ("today", "/today", "List today's entries", "/today", "v1"),
    ("budget", "/budget [set Category, Amount]", "Show every bucket, or change a limit (Total and Yearly work too)", "/budget set Food, 650", "v1"),
    ("owed", "/owed [person]", "See who owes you", "/owed Bob", "v1"),
    ("settle", "/settle Person, Amount, Account", "Record money a friend paid back", "/settle Bob, 40, PayNow", "v1"),
    ("with", "/with [person]", "Spend with one person, or the ranking of everyone", "/with Bob", "v1"),
    ("people", "/people add|rename|merge|set|archive", "Manage the people you spend with", "/people add Sam, Friend", "v1"),
    ("refund", "/refund Amount, Category, Account", "Record money back from a shop", "/refund 20, Shopping, DBS Card", "v1"),
    ("bills", "/bills", "See bills and their reminder dates", "/bills", "v1"),
    ("report", "/report [mmm yy | year [yyyy]]", "Monthly or yearly report (message, calendar image and PDF)", "/report Sep 26", "v1"),
    ("settings", "/settings [persona|indicators|reports|category|account|place]", "Change configuration", "/settings persona", "v1"),
    ("help", "/help [command]", "Short help, or a reminder for one command", "/help settle", "v1"),
    ("commands", "/commands", "Every command in one list, no PDF needed", "/commands", "v1"),
    ("templates", "/templates [name]", "Copy-paste forms for every comma-separated input", "/templates insurance", "v1"),
    ("accounts", "/accounts", "Accounts and balances (PIN)", "/accounts", "v1.5"),
    ("transfer", "/transfer Amount, From, To", "Move money between accounts", "/transfer 200, DBS Bank, Cash", "v1.5"),
    ("topup", "/topup Account, Top up from, Top-up amount", "Link an account (like PayLah) to one that refills it automatically; /topup off Account removes it", "/topup PayLah, DBS Bank, 50", "v1.5"),
    ("networth", "/networth", "Net worth, fixed and variable assets (PIN)", "/networth", "v1.5"),
    ("snapshot", "/snapshot", "Monthly balances and reconciliation (PIN). Brokerage: cash only", "/snapshot", "v1.5"),
    ("allocate", "/allocate Amount, Bucket", "Allocate money to a savings bucket", "/allocate 2000, House", "v1.5"),
    ("buckets", "/buckets [new Name, Target]", "Savings buckets and progress", "/buckets new House, 50000", "v1.5"),
    ("claims", "/claims", "Reimbursements: list and submit", "/claims", "v1.5"),
    ("claim", "/claim paid Claimant, Amount, Account", "Record a reimbursement payout", "/claim paid Acme, 25, DBS Bank", "v1.5"),
    ("vouchers", "/vouchers [add Name, Amount, Expiry, Link(s)]", "Voucher batches, expiry (with year) and links", "/vouchers add CDC Jan 26 batch 1, 92, 31 Dec 26", "v1.5"),
    ("item", "/item name  or  /item add", "Big-ticket items, warranties, receipts", "/item desk", "v1.5"),
    ("insurance", "/insurance [add Insurer, Product, Type, Premium, Frequency, Next due, Paid by, CPF part, Notes]", "Policies and premiums, incl. MediSave/CPF-paid (PIN)", "/insurance add MediShield Life, Basic, Hospital, 540, yearly, 05 Jan 27, MediSave", "v1.5"),
    ("coverage", "/coverage name", "What a policy covers, from your notes (PIN)", "/coverage prudential", "v1.5"),
    ("cards", "/cards [statement Card, Total | spend Card, Mmm yy | compare yyyy]", "Credit card cycle, audit of what each card charged, comparison", "/cards compare 2026", "v1.5"),
    ("calendar", "/calendar [mmm yy]", "Month calendar as a colour image", "/calendar Oct 26", "v1.5"),
    ("day", "/day number", "One day's entries", "/day 11", "v1.5"),
    ("review", "/review", "Monthly guided review", "/review", "v1.5"),
    ("export", "/export [year]", "CSV export (PIN)", "/export 2026", "v1.5"),
    ("trip", "/trip start Name, Start, End, Currency, Budget", "Travel mode with foreign currency (also pause, resume, end, summary)", "/trip start Japan, 20 Nov 26, 27 Nov 26, JPY, 3000", "v2"),
    ("invest", "/invest [add Name, Symbol, Type, Units, Total cost, Platform | plan Symbol, Amount, Day, Paid from]", "Holdings, values, monthly buying plans (PIN)", "/invest plan QQQ, 500, 5, DBS Bank", "v2"),
    ("buy", "/buy Symbol, Value, amount|units, Price, Paid from, Date", "Log an investment purchase; S$100 of a share is fine (fractional)", "/buy QQQ, 100, amount, , DBS Bank, 05 Oct 26", "v2"),
    ("rewards", "/rewards [confirm Card, Balance, Expiry | rule Card, Category, Rate, Cap, Min spend, Fallback, Channel]", "Miles, cashback and expiry", "/rewards confirm DBS Altitude, 24000, 31 Dec 26", "v2"),
    ("bestcard", "/bestcard Merchant, Amount  |  /bestcard map Keyword, Category", "Best card for a purchase", "/bestcard Grab, 20", "v2"),
    ("subs", "/subs [add Name, Amount, Next renewal]", "Subscriptions and renewals", "/subs add Netflix, 17.98, 14 Nov 26", "v2"),
    ("loans", "/loans [add Lender, Balance, Rate %, Instalment]", "Loans and payoff scenarios", "/loans add Bank, 12000, 3.6, 1000", "v2"),
    ("yearplan", "/yearplan [add Name, Amount, Month]", "Annual expenses calendar and sinking funds", "/yearplan add Prudential, 1800, Nov", "v2"),
    ("fees", "/fees", "Fees paid this year", "/fees", "v2"),
]

BY_NAME = {c[0]: c for c in COMMANDS}

# /commands groups (order is the display order)
AREAS: list[tuple[str, list[str]]] = [
    ("Log and fix", ["add", "income", "undo", "cancel", "edit", "refund", "search", "today", "day"]),
    ("Budgets and reports", ["budget", "report", "calendar", "review", "export"]),
    ("Friends and money owed", ["with", "people", "owed", "settle"]),
    ("Accounts and net worth", ["accounts", "transfer", "topup", "networth", "snapshot", "allocate", "buckets"]),
    ("Bills, cards and insurance", ["bills", "cards", "insurance", "coverage", "subs", "loans", "yearplan", "fees"]),
    ("Perks and claims", ["vouchers", "claims", "claim", "item", "rewards", "bestcard"]),
    ("Investing and travel", ["invest", "buy", "trip"]),
    ("Setup and help", ["start", "setup", "settings", "help", "commands", "templates"]),
]


def live_commands() -> list[tuple[str, str, str, str, str]]:
    return [c for c in COMMANDS if c[4] in ENABLED]


def usage_text(name: str) -> str | None:
    c = BY_NAME.get(name.lower().lstrip("/"))
    return f"{c[1]}\n{c[2]}. Example: {c[3]}" if c else None


def commands_text() -> str:
    live = {c[0]: c for c in live_commands()}
    parts = ["All commands (type /help <command> for an example, /templates for copy-paste forms):"]
    for area, names in AREAS:
        lines = [f"/{n}  {live[n][2]}" for n in names if n in live]
        if lines:
            parts.append(f"\n{area}\n" + "\n".join(lines))
    parts.append("\nInputs are comma-separated; dates are dd mmm yy (31 Dec 26). Or just type: chicken rice 5.50 paylah")
    return "\n".join(parts)


def menu() -> list[tuple[str, str]]:
    """(name, description) for Telegram's native "/" menu. Names are lowercase letters and digits; descriptions stay short."""
    return [(c[0], c[2][:100]) for c in live_commands() if c[0] != "edit"]
