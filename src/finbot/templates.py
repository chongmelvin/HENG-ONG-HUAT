"""Copy-paste templates: the single source for setup prompts, /templates, the help guide and tests.

Every example must parse with its own spec (tests enforce it), so a template can never drift from
the parser it documents.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from .parsing.entry_line import EXPECTED as ENTRY_EXPECTED, parse_entry_line
from .parsing.fields import Field, ParseError, parse_fields

F = Field


def _choices(**groups: list[str]) -> dict[str, str]:
    out = {}
    for canon, words in groups.items():
        out[canon] = canon
        for w in words:
            out[w.replace(" ", "").replace("-", "").replace("_", "").lower()] = canon
    return out


ACCOUNT_TYPES = _choices(cash=[], bank=["savings", "current"], ewallet=["wallet", "e-wallet", "e wallet"])
RELATION = _choices(friend=["friends"], family=["fam"])
REWARD = _choices(miles=["mile"], cashback=["cash back", "cash"], points=["point"])
HOLDING = _choices(stock=["stocks", "share", "shares", "equity"], etf=["etfs", "fund"], crypto=["coin", "cryptocurrency"])
FIXED_VAR = _choices(fixed=[], variable=["var", "varies"])
FREQ = {"monthly": "monthly", "quarterly": "quarterly", "halfyearly": "half_yearly", "semiannual": "half_yearly", "semiannually": "half_yearly",
        "yearly": "yearly", "annual": "yearly", "annually": "yearly"}
MODE = _choices(amount=["sgd", "money", "value", "s$", "$"], units=["unit", "shares", "share", "sh"])


@dataclass
class Template:
    key: str
    title: str
    spec: list[Field]
    examples: list[str]
    note: str = ""
    parser: Any = None                 # custom parser for forms that are not a fixed list of fields (the entry line)
    expected_text: str = ""

    @property
    def fields(self) -> str:
        return self.expected_text or ", ".join(f.name + ("" if f.required else "*") for f in self.spec)

    @property
    def expected(self) -> str:
        return self.expected_text or ", ".join(f.name for f in self.spec)

    @property
    def example(self) -> str:
        return self.examples[0]

    def parse(self, line: str, today: Optional[date] = None) -> dict[str, Any]:
        if self.parser:
            return self.parser(line, today)
        return parse_fields(line, self.spec, expected=self.expected, example=self.example, today=today)


T: dict[str, Template] = {}


def _t(key, title, spec, examples, note="", parser=None, expected_text="") -> None:
    T[key] = Template(key, title, spec, examples if isinstance(examples, list) else [examples], note, parser, expected_text)


_t("account", "Account", [F("name", "Name"), F("type", "Type", "choice", choices=ACCOUNT_TYPES), F("balance", "Balance", "amount0"),
                          F("topup_from", "Top up from", required=False), F("topup_amount", "Top-up amount", "amount", False)],
   ["DBS Bank, bank, 18200.50", "Cash, cash, 240", "PayLah, ewallet, 85, DBS Bank, 50"],
   "Type: cash, bank or ewallet. Credit cards and brokerage have their own steps. Top up from: an account that automatically refills this one when spending would take it below zero (like PayLah's auto top-up); the amount is the top-up size, blank = the exact shortfall."),
_t("topup", "Linked top-up", [F("account", "Account"), F("source", "Top up from"), F("amount", "Top-up amount", "amount", False)], ["PayLah, DBS Bank, 50"],
   "/topup off PayLah removes the link.")
_t("card", "Credit card", [F("bank", "Bank"), F("name", "Card"), F("last4", "Last 4", "digits4"), F("statement_day", "Statement day", "day"), F("due_day", "Due day", "day"),
                           F("limit", "Limit", "amount0", False), F("annual_fee", "Annual fee", "amount0", False), F("fee_month", "Fee month", "month", False),
                           F("reward", "Rewards", "choice", False, REWARD), F("owed", "Owed", "amount0", False), F("pay_from", "Pay from", required=False)],
   ["DBS, Altitude, 4444, 15, 22, 5000, 192, Mar, miles, 907, DBS Bank"],
   "Owed = what you owe on the card today. Pay from = the account you pay the card bill from; the card's payment reminder is created for you and is recorded as a transfer, never spending. Never send the full card number.")
_t("income_setup", "Regular income", [F("name", "Name"), F("amount", "Amount", "amount"), F("day", "Pay day", "day"), F("account", "Account")],
   ["Salary, 3620, 25, DBS Bank"])
_t("bill", "Bill", [F("name", "Name"), F("day", "Due day", "day"), F("amount", "Amount", "amount"), F("kind", "Fixed or variable", "choice", True, FIXED_VAR),
                    F("account", "Account", required=False), F("lead", "Remind days", "int", False)],
   ["DBS Card bill, 22, 800, variable, DBS Bank, 3", "Phone, 23, 38, fixed, DBS Card"])
_t("person", "Person", [F("name", "Name"), F("relation", "Friend or family", "choice", False, RELATION)], ["Bob, Friend", "Mum, Family"])
_t("insurance", "Insurance policy", [F("insurer", "Insurer"), F("product", "Product"), F("type", "Type"), F("premium", "Premium", "amount"),
                                     F("frequency", "Frequency", "choice", True, FREQ), F("next_due", "Next due", "date"), F("paid_by", "Paid by", required=False),
                                     F("cpf_part", "CPF part", "amount0", False), F("notes", "Notes", required=False, rest=True)],
   ["Prudential, Life, Life, 900, half-yearly, 12 Nov 26, DBS Bank, , S$250k sum assured", "MediShield Life, Basic, Hospital, 540, yearly, 05 Jan 27, MediSave"],
   "Paid by: a tracked account, MediSave, CPF OA or CPF SA. CPF part = how much of each premium comes from CPF when you pay part by cash.")
_t("voucher", "Voucher", [F("name", "Name"), F("amount", "Current amount", "amount"), F("expiry", "Expiry", "date"), F("links", "Link(s)", "links", False, rest=True)],
   ["CDC Jan 26 batch 1, 92, 31 Dec 26, https://example.com/a https://example.com/b", "NTUC, 50, 31 Mar 27"],
   "Give each batch its own name. The scheme is read from the start of the name (CDC, NTUC...). Separate several links with spaces.")
_t("holding", "Investment holding", [F("name", "Name"), F("symbol", "Symbol"), F("type", "Type", "choice", True, HOLDING), F("units", "Units", "qty"),
                                     F("cost", "Total cost", "amount"), F("platform", "Platform", required=False), F("currency", "Currency", required=False)],
   ["Invesco QQQ, QQQ, etf, 3.5, 1800, Tiger, USD", "ES3 STI ETF, ES3.SI, etf, 100, 330, Tiger", "Bitcoin, bitcoin, crypto, 0.1, 5000, Coinbase"],
   "Currency is what the holding trades in (default SGD). Total cost = everything you paid for the units you hold, in that currency. Its price is fetched in that currency and converted to SGD for net worth."),
_t("broker_cash", "Brokerage cash", [F("platform", "Platform"), F("cash", "Cash", "amount0"), F("currency", "Currency", required=False)], ["Tiger, 350", "Tiger, 500, USD"],
   "Uninvested cash (buying power) only, never the portfolio total. One line per currency you hold: Tiger, 500, USD makes an account called Tiger USD.")
_t("buy", "Investment purchase", [F("symbol", "Symbol"), F("value", "Value", "qty"), F("mode", "Amount or units", "choice", True, MODE), F("price", "Price", "qty", False),
                                  F("paid_from", "Paid from", required=False), F("date", "Date", "date", False)],
   ["QQQ, 100, amount, , Tiger USD, 05 Oct 26", "QQQ, 135, amount, , DBS Bank", "QQQ, 0.25, units"],
   "Amount = money you spent, in the currency of the account you pay from (fractional shares are fine). Units = shares you bought. Price is per unit in the holding's currency if you know it. "
   "Paying a USD stock from an SGD account converts at today's rate (an estimate you can correct with Adjust units).")
_t("plan", "Monthly investment plan", [F("symbol", "Symbol"), F("amount", "Monthly amount", "amount"), F("day", "Day", "day"), F("paid_from", "Paid from", required=False)],
   ["QQQ, 500, 5, DBS Bank"])
_t("trip", "Trip", [F("name", "Name"), F("start", "Start", "date"), F("end", "End", "date", False), F("currency", "Currency", required=False), F("budget", "Budget", "amount", False)],
   ["Japan, 20 Nov 26, 27 Nov 26, JPY, 3000"])
_t("income_entry", "Income entry", [F("source", "Source"), F("amount", "Amount", "amount"), F("account", "Account", required=False), F("gross", "Gross", "amount", False),
                                    F("deductions", "Deductions", "amount0", False)], ["Salary, 3500, DBS Bank", "Salary, 4200, DBS Bank, 5200, 1000"])
_t("settle", "Repayment from a friend", [F("person", "Person"), F("amount", "Amount", "amount"), F("account", "Account", required=False)], ["Bob, 40, PayNow"])
_t("transfer", "Transfer", [F("amount", "Amount", "amount"), F("from_", "From"), F("to", "To"), F("received", "Received", "amount", False)], ["200, DBS Bank, Cash", "1000, DBS Bank, Tiger USD, 740"],
   "Between accounts that hold different currencies, say how much arrives: 1000 leaves DBS Bank (SGD) and 740 reaches Tiger USD.")
_t("refund", "Refund", [F("amount", "Amount", "amount"), F("category", "Category", required=False), F("account", "Account")], ["20, Shopping, DBS Card"])
_t("budget_set", "Budget limit", [F("name", "Category (or Total, Yearly)"), F("amount", "Amount", "amount")], ["Food, 650", "Total, 2000", "Yearly, 12000"])
_t("claim_paid", "Claim payout", [F("claimant", "Claimant"), F("amount", "Amount", "amount"), F("account", "Account", required=False)], ["Acme, 25, DBS Bank"])
_t("allocate", "Savings allocation", [F("amount", "Amount", "amount"), F("bucket", "Bucket")], ["2000, House"])
_t("bucket_new", "Savings bucket", [F("name", "Name"), F("target", "Target", "amount", False)], ["House, 50000"])
_t("reward_confirm", "Rewards balance", [F("card", "Card"), F("balance", "Balance", "qty"), F("expiry", "Expiry", "date", False)], ["DBS Altitude, 24000, 31 Dec 26"])
_t("reward_rule", "Card earn rule", [F("card", "Card"), F("category", "Category"), F("rate", "Rate", "qty"), F("cap", "Cap", "amount", False), F("min_spend", "Min spend", "amount", False),
                                     F("fallback", "Fallback rate", "qty", False), F("channel", "Channel", required=False)], ["DBS Altitude, online, 4, 1000, , 1.2"],
   "Rate: miles per S$1, or cashback as a fraction (0.03 = 3%). Cap and Min spend are S$ per month.")
_t("bestcard", "Best card", [F("merchant", "Merchant"), F("amount", "Amount", "amount")], ["Grab, 20"])
_t("subs_add", "Subscription", [F("name", "Name"), F("amount", "Amount", "amount"), F("renewal", "Next renewal", "date", False)], ["Netflix, 17.98, 14 Nov 26"])
_t("loan_add", "Loan", [F("lender", "Lender"), F("balance", "Balance", "amount"), F("rate", "Rate %", "qty"), F("instalment", "Instalment", "amount")], ["Bank, 12000, 3.6, 1000"])
_t("yearplan_add", "Yearly cost", [F("name", "Name"), F("amount", "Amount", "amount"), F("month", "Month", "month")], ["Prudential, 1800, Nov"])
_t("statement", "Card statement", [F("card", "Card"), F("total", "Statement total", "amount")], ["DBS Altitude, 1042.10"])
_t("expense", "Entry with payments", [], ["Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH", "Chicken rice, food, $6.80 PAYLAH", "Dinner, food, $120 DBS Card, with Bob Alice, split, at Orchard, 17 Oct 26"],
   "Each payment is an amount then an account or voucher name; the total is their sum, so $5 2026 CDC takes S$5 from your 2026 CDC voucher and the rest goes on PayLah. "
   "Extras after the payments, in any order: with Names, at Place, split or treat, #claim Name, a date (dd mmm yy, y, -2d). Write 1200, not 1,200. Quick text works too: chicken rice 5.50 paylah.",
   parser=parse_entry_line, expected_text=ENTRY_EXPECTED)

# the older comma form (Description, Amount, Account, Category, With, Place, Date): still accepted, no longer documented
LEGACY_EXPENSE = Template("expense_old", "Entry (older form)", [F("description", "Description"), F("amount", "Amount", "amount"), F("account", "Account", required=False),
                                                                F("category", "Category", required=False), F("with_", "With", required=False), F("place", "Place", required=False),
                                                                F("date", "Date", required=False)], ["Dinner, 120, DBS Card, Food, Bob Alice, Orchard, 17 Oct 26"])

GROUPS = [("Setup", ["account", "card", "topup", "income_setup", "bill", "person", "insurance", "voucher", "broker_cash", "holding", "plan"]),
          ("Daily", ["expense", "income_entry", "settle", "transfer", "refund", "buy"]),
          ("Other", ["budget_set", "claim_paid", "allocate", "bucket_new", "trip", "reward_confirm", "reward_rule", "bestcard", "subs_add", "loan_add", "yearplan_add", "statement"])]


def usage(key: str) -> str:
    t = T[key]
    return f"Expected: {t.expected}\nExample: {t.example}"
