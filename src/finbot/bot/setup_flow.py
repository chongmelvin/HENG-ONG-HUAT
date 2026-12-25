"""First-time setup wizard (PRD 4.1, 5.6, 6.8).

Every step that takes records uses the same comma-separated template (see templates.py). You can paste several
lines at once; each line is checked on its own, and a bad line never blocks the good ones. Progress, Skip, Back and
Resume are handled once, here, not per module.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Optional

from ..core import bills as bills_core, budgets, insurance as ins_core, people as people_core, pin as pin_core, vouchers
from ..core.ids import new_id
from ..core.ledger import LedgerError
from ..core.lookup import find_account, find_category, norm
from ..domain.enums import ACTIVE, AccountType, AssetGroup, Bucket, HoldingType, Relationship, RewardType
from ..domain.models import Account, Card, Category, Holding, Pending, SetupState
from ..domain.money import D, fmt, fmt_money
from ..parsing.currency import norm_currency
from ..parsing.fields import ParseError, fdate
from ..releases import ENABLED
from ..seed import DEFAULT_CATEGORIES, DEFAULT_TAGS, apply_default_categories
from ..templates import T
from ..v2 import investments
from .htmlfmt import to_html
from .types import Button, Reply

MODULES = [
    # key, title, release
    ("basics", "Basics", "v1"), ("security", "Security", "v1"), ("access", "Access check", "v1"), ("categories", "Categories and tags", "v1"),
    ("budgets", "Budgets", "v1"), ("accounts", "Accounts", "v1"), ("cards", "Credit cards", "v1.5"), ("income", "Income", "v1"), ("bills", "Bills and timings", "v1"),
    ("people", "People", "v1"), ("places", "Places", "v1"), ("insurance", "Insurance", "v1.5"),
    ("vouchers", "Vouchers", "v1.5"), ("investments", "Investments", "v2"), ("finish", "Finish", "v1"),
]


class SetupError(ValueError):
    pass


def _amount(text: str) -> Decimal:
    try:
        v = D(text)
    except ValueError:
        raise SetupError("The amount must be a positive number, for example 3620.")
    if v <= 0:
        raise SetupError("The amount must be a positive number, for example 3620.")
    return v


def template_text(key: str) -> str:
    t = T[key]
    return f"`{t.expected}`\nExample: `{t.example}`" + (f"\n{t.note}" if t.note else "")


class SetupFlow:
    def active_modules(self) -> list[tuple[str, str]]:
        return [(k, t) for k, t, rel in MODULES if rel in ENABLED]

    def _state(self) -> SetupState:
        st = self.repo.get(SetupState, "main")
        return st or self.repo.add(SetupState(started=self.now()))

    # ------------------------------------------------------------------ entry points
    def cmd_setup(self, args: str) -> list[Reply]:
        st = self._state()
        keys = [k for k, _ in self.active_modules()]
        want = args.strip().lower()
        if want and want in keys:
            st.module, st.step, st.answers = want, 0, {}
            self.repo.update(st)
            return self._ask(st)
        if want == "pause":
            st.module = ""
            self.repo.update(st)
            for old in self.repo.all(Pending):          # a leftover question would swallow your next message
                if old.kind == "setup":
                    self.drop(old)
            return [Reply("Setup paused. Send /setup to continue.")]
        todo = [k for k in keys if k not in st.done and k not in st.skipped]
        if not todo and not want:
            return [Reply("Setup is complete. Rerun any part with /setup <module>: " + ", ".join(keys))]
        st.module = todo[0]
        st.step, st.answers = 0, {}
        self.repo.update(st)
        intro = [Reply("Welcome! Let's set things up. About 3 minutes on the minimal path. You can Skip or Back at any step, and paste several lines at once.")] if not st.done else []
        return intro + self._ask(st)

    def setup_nudge_prefix(self) -> list[Reply]:
        return []

    # ------------------------------------------------------------------ progress and prompting
    def _progress(self, st: SetupState) -> str:
        keys = [k for k, _ in self.active_modules()]
        return f"Step {keys.index(st.module) + 1}/{len(keys)}"

    def _ask(self, st: SetupState, lead: str = "") -> list[Reply]:
        fn = getattr(self, f"_setup_{st.module}")
        text, extra_buttons, awaiting = fn(st, None)
        p = self.pend("setup", {"module": st.module}, awaiting_text=awaiting)
        btns = []
        if extra_buttons:
            btns.append([Button(l, self.cb(p, "go", v)) for l, v in extra_buttons])
        btns.append([Button("Skip", self.cb(p, "skip")), Button("Back", self.cb(p, "back"))])
        body = f"{self._progress(st)} {dict(self.active_modules())[st.module]}: {text}"
        return [Reply(to_html(body), btns, html=True)]

    def setup_text(self, p: Pending, text: str) -> list[Reply]:
        st = self._state()
        self.drop(p)
        fn = getattr(self, f"_setup_{st.module}")
        try:
            out = fn(st, text)
        except (SetupError, LedgerError, pin_core.PinError, ParseError) as e:
            return [Reply(str(e))] + self._ask(st)
        self.repo.update(st)
        return out if isinstance(out, list) else self._ask(st)

    def setup_callback(self, p: Pending, action: str, arg: str) -> list[Reply]:
        st = self._state()
        self.drop(p)
        keys = [k for k, _ in self.active_modules()]
        if action == "skip":
            st.skipped.append(st.module)
            return self._next_module(st, keys)
        if action == "back":
            i = max(keys.index(st.module) - 1, 0)
            st.module, st.step, st.answers = keys[i], 0, {}
            self.repo.update(st)
            return self._ask(st)
        if action == "go":
            fn = getattr(self, f"_setup_{st.module}")
            try:
                out = fn(st, f"@{arg}")
            except (SetupError, LedgerError, ParseError) as e:
                return [Reply(str(e))] + self._ask(st)
            self.repo.update(st)
            return out if isinstance(out, list) else self._ask(st)
        return [Reply("Okay.")]

    def _finish_module(self, st: SetupState, recap: str) -> list[Reply]:
        keys = [k for k, _ in self.active_modules()]
        if st.module not in st.done:
            st.done.append(st.module)
        return [Reply(f"✅ {recap}")] + self._next_module(st, keys)

    def _next_module(self, st: SetupState, keys: list[str]) -> list[Reply]:
        remaining = [k for k in keys if k not in st.done and k not in st.skipped]
        if not remaining:
            st.module = ""
            s = self.settings()
            s.setup_complete = True
            self.save_settings(s)
            self.repo.update(st)
            skipped = ", ".join(dict(self.active_modules())[k] for k in st.skipped) or "nothing"
            return [Reply(f"✅ You're set. Skipped: {skipped}. Log your first entry any time, for example: chicken rice 5.50 paylah")]
        st.module, st.step, st.answers = remaining[0], 0, {}
        self.repo.update(st)
        return self._ask(st)

    # ------------------------------------------------------------------ line handling (paste one or many)
    def _lines(self, st: SetupState, text: str, key: str, apply, more: str = "Add more lines, or tap Done.") -> list[Reply]:
        """Run `apply(parsed_fields) -> confirmation` on each non-empty line. Good lines are saved even if others fail."""
        ok, bad = [], []
        for n, line in enumerate([l for l in text.splitlines() if l.strip()], start=1):
            try:
                ok.append("✅ " + apply(T[key].parse(line, self.today())))
            except (ParseError, LedgerError, SetupError) as e:
                bad.append(f"❌ Line {n}: {e}")
        msg = "\n".join(ok + bad) or "I didn't see any lines."
        out = [Reply(msg + ("\n" + more if ok else ""))]
        return out + self._ask(st) if (ok or bad) else self._ask(st)

    # ------------------------------------------------------------------ modules: each returns (prompt, buttons, awaiting) when text is None
    def _setup_basics(self, st, text):
        s = self.settings()
        if text is None:
            return (f"timezone {s.timezone}, currency {s.currency}, reports at {s.report_hour}:00 on the 1st, personality {s.persona.value}, indicators {'on' if s.indicators else 'off'}.", [("Confirm", "ok")], False)
        return self._finish_module(st, "Basics saved.")

    def _setup_security(self, st, text):
        if text is None:
            return ("choose a PIN of 6 or more digits. I'll delete your message.", None, True)
        if st.step == 0:
            pin_core.validate_new_pin(text.strip())
            st.answers["pin"] = text.strip()
            st.step = 1
            self.pend("setup", {"module": "security"}, awaiting_text=True)
            return [Reply("Send it once more to confirm.", sensitive=True, delete_user_message=True)]
        if st.answers.get("pin") != text.strip():
            st.step, st.answers = 0, {}
            raise SetupError("Those didn't match. Start again with a new PIN.")
        s = self.settings()
        pin_core.set_pin(s, text.strip())
        self.save_settings(s)
        st.answers = {}
        out = self._finish_module(st, "PIN set.")
        out[0].delete_user_message = True
        return out

    def _setup_access(self, st, text):
        if text is None:
            return ("I'll check the group I'm in: that I can reach it, that I'm an admin who can delete messages (needed for PIN messages), "
                    "that privacy mode is off (so I can read normal messages), and that it is a supergroup (a private group is fine; this only "
                    "lets me make receipt links). Tap Check.", [("Check", "check")], False)
        if text == "@continue":
            return self._finish_module(st, "Access check skipped for now. Run /setup access any time.")
        if self.access_probe is None:
            return self._finish_module(st, "The live check isn't available here; it runs when the bot starts (see the README).")
        try:
            items = self.access_probe()
        except Exception as e:
            raise SetupError(f"I couldn't run the check ({type(e).__name__}). Is GROUP_CHAT_ID right and am I in the group?")
        lines = [("✅ " if ok else "⚠️ ") + t for ok, t in items]
        if all(ok for ok, _ in items):
            return [Reply("\n".join(lines))] + self._finish_module(st, "Access check passed.")
        p = self.pend("setup", {"module": "access"})
        return [Reply("\n".join(lines) + "\nFix the ⚠️ items in Telegram, then check again.", [[Button("Check again", self.cb(p, "go", "check")), Button("Continue anyway", self.cb(p, "go", "continue"))]])]

    def _setup_categories(self, st, text):
        if text is None:
            cats = [c for c in self.repo.all(Category) if c.status == ACTIVE]
            if not cats:
                names = ", ".join(c[0] for c in DEFAULT_CATEGORIES)
                return (f"I suggest: {names}. Keep these, or type your own names separated by commas.", [("Keep these", "keep")], True)
            return ("your categories: " + ", ".join(c.name for c in cats) + ". Type a new name to add, or tap Done.", [("Done", "done")], True)
        if text in ("@keep", "@done"):
            if not [c for c in self.repo.all(Category) if c.status == ACTIVE]:
                apply_default_categories(self.repo, self.now(), with_limits=False)
            s = self.settings()
            s.tags = s.tags or list(DEFAULT_TAGS)
            self.save_settings(s)
            return self._finish_module(st, "Categories and tags saved.")
        added = []
        for name in [t.strip() for t in re.split(r"[,\n]", text) if t.strip()]:
            if find_category(self.repo, name):
                raise SetupError(f"{name.title()} already exists. Pick another name.")
            self.repo.add(Category(id=new_id("ca"), name=name.title()))
            added.append(name.title())
        return [Reply(f"Added {', '.join(added)}.")] + self._ask(st)

    def _setup_budgets(self, st, text):
        if text is None:
            if st.step == 0:
                return ("what is your total Monthly limit? Example: `2000`", None, True)
            if st.step == 1:
                return ("a limit for each category, one per line: `Category, Limit`. Example: `Food, 600`. Or tap Skip for none.", None, True)
            return ("what is your Yearly budget? Example: `12000`", None, True)
        eff = date(self.today().year, 1, 1)
        if st.step == 0:
            budgets.set_limit(self.repo, self.now(), budgets.TOTAL_M, _amount(text), eff)
            st.step = 1
            return None
        if st.step == 1:
            done = []
            for line in [l for l in text.splitlines() if l.strip()]:
                parts = [p.strip() for p in line.split(",")]
                pairs = [(parts[0], parts[1])] if len(parts) == 2 and not re.search(r"\d", parts[0]) and re.match(r"^[\d.]+$", parts[1]) else \
                    [(" ".join(q.split()[:-1]), q.split()[-1]) for q in parts if len(q.split()) >= 2]
                for name, amt in pairs:
                    c = find_category(self.repo, name)
                    if not c:
                        raise SetupError(f"I don't have a category called {name}. Expected: Category, Limit. Example: Food, 600")
                    budgets.set_limit(self.repo, self.now(), f"category:{c.id}", _amount(amt), eff)
                    done.append(c.name)
            st.step = 2
            tot = budgets.limit_in_force(self.repo, budgets.TOTAL_M, self.today())
            ssum = budgets.category_limit_sum(self.repo, self.today())
            warn = [Reply(f"⚠️ Category limits add up to {fmt(ssum, 0)}, above your total Monthly limit of {fmt(tot, 0)}. Kept as is.")] if tot and ssum > tot else []
            return warn + self._ask(st)
        budgets.set_limit(self.repo, self.now(), budgets.TOTAL_Y, _amount(text), eff)
        return self._finish_module(st, "Budgets saved.")

    def _setup_accounts(self, st, text):
        if text is None:
            return ("one account per line:\n" + template_text("account") + "\nPaste several lines at once. Tap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            if not [a for a in self.repo.all(Account) if a.status == ACTIVE]:
                raise SetupError("Add at least one account first, for example: Cash, cash, 240")
            self._resolve_links(st)
            left = st.answers.get("links", [])
            if left and not st.answers.get("links_warned"):
                st.answers["links_warned"] = True
                self.repo.update(st)
                names = ", ".join(f"{self.acct_name(a)} (from {src})" for a, src, _ in left)
                raise SetupError(f"I can't link {names}: I don't have that funding account. Add it as a line, or tap Done again to skip those links.")
            return self._finish_module(st, "Accounts saved. These balances become your first snapshot when you finish setup.")

        def apply(f):
            if find_account(self.repo, f["name"]):
                raise SetupError(f"{f['name']} already exists.")
            a = self.repo.add(Account(id=new_id("ac"), name=f["name"], type=AccountType(f["type"]), opening_balance=f["balance"],
                                      asset_group=AssetGroup.FIXED, aliases=[f["name"].lower().replace(" ", "")]))
            tail = ""
            if f["topup_from"]:
                st.answers.setdefault("links", []).append([a.id, f["topup_from"], str(f["topup_amount"] or "0")])
            done = self._resolve_links(st)                      # every new account may be the funding account an earlier line was waiting for
            if f["topup_from"]:
                tail = f", tops up from {done[a.id]}" if a.id in done else f", top-up link waits until {f['topup_from']} is added"
            return f"{f['name']} ({f['type']}) with {fmt(f['balance'])}{tail}"
        return self._lines(st, text, "account", apply)

    def _resolve_links(self, st) -> dict:
        """Link each account to its funding account once both exist (the funding account may be listed later in the paste)."""
        left, done = [], {}
        for aid, src_name, amt in st.answers.get("links", []):
            src, a = find_account(self.repo, src_name), self.repo.get(Account, aid)
            if src and a and src.id != a.id and not a.is_liability:
                a.topup_from, a.topup_amount = src.id, Decimal(amt)
                self.repo.update(a)
                done[aid] = src.name
            else:
                left.append([aid, src_name, amt])
        st.answers["links"] = left
        return done

    def _setup_income(self, st, text):
        from ..domain.models import Bill
        if text is None:
            return ("regular income, one per line:\n" + template_text("income_setup") + "\nTap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "Income saved.")

        def apply(f):
            acct = find_account(self.repo, f["account"])
            if not acct:
                raise SetupError(f"I don't know the account {f['account']}. Add it in the Accounts step first.")
            self.repo.add(Bill(id=new_id("bi"), name=f"{f['name']} (income)", due_day=f["day"], amount=f["amount"], account_id=acct.id, kind="income", created=self.today(), lead_days=0))
            return f"{f['name']} {fmt(f['amount'])} on day {f['day']} into {acct.name}"
        return self._lines(st, text, "income_setup", apply)

    def _setup_bills(self, st, text):
        if text is None:
            return ("bills, one per line:\n" + template_text("bill") + "\nTap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "Bills saved.")

        def apply(f):
            acct = find_account(self.repo, f["account"]) if f["account"] else None
            if f["account"] and not acct:
                raise SetupError(f"I don't know the account {f['account']}. Add it in the Accounts or Credit cards step first.")
            card = self._card_for_bill_name(f["name"])
            if card is not None:                                  # paying a card's statement is a transfer, never spending
                if self.repo.find(bills_core.Bill, ref_id=card.account_id, is_transfer=True):
                    raise SetupError(f"{card.bank} {card.name} already has a payment reminder (created in the Credit cards step). Change it later with /bills.")
                lead = f["lead"] if f["lead"] is not None else self.settings().default_lead_days
                bills_core.create_bill(self.repo, self.now(), name=f["name"], due_day=f["day"], amount=f["amount"], variable=True, account_id=acct.id if acct else "",
                                       lead_days=lead, is_transfer=True, ref_id=card.account_id)
                return f"{f['name']}: a payment to {card.bank} {card.name} on day {f['day']}, recorded as a transfer (never spending)"
            cat = find_category(self.repo, "Bills")
            bills_core.create_bill(self.repo, self.now(), name=f["name"], due_day=f["day"], amount=f["amount"], variable=f["kind"] == "variable",
                                   account_id=acct.id if acct else "", category_id=cat.id if cat else "", lead_days=f["lead"] if f["lead"] is not None else self.settings().default_lead_days)
            return f"{f['name']} due on day {f['day']}, {f['kind']} amount, reminder {f['lead'] if f['lead'] is not None else self.settings().default_lead_days} days before"
        return self._lines(st, text, "bill", apply)

    def _card_for_bill_name(self, name: str):
        """The card a bill line is about ("DBS Altitude bill"), or None. A name that merely sounds like a card payment is refused with a hint."""
        n = norm(name)
        cards = self.repo.all(Card)
        hit = [c for c in cards if norm(c.name) in n or norm(f"{c.bank} {c.name}") in n]
        if hit:
            return hit[0]
        if re.search(r"\b(card|credit|visa|mastercard|amex)\b", n):
            by_bank = [c for c in cards if norm(c.bank) in n]
            if len(by_bank) == 1:
                return by_bank[0]
            if by_bank:
                raise SetupError(f"Which card? Name it like \"{by_bank[0].bank} {by_bank[0].name} bill\".")
            raise SetupError("That looks like a credit card payment. Set the card up in the Credit cards step: its payment reminder is created there and recorded as a transfer, never spending. "
                             "(If it is a different bill, leave the word card out of its name.)")
        return None

    def _setup_people(self, st, text):
        if text is None:
            return ("friends and family you spend with, one per line:\n" + template_text("person") + "\nTap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "People saved.")

        def apply(f):
            p = people_core.add_person(self.repo, self.now(), f["name"], Relationship(f["relation"] or "friend"))
            return f"{p.name} ({p.relationship.value})"
        return self._lines(st, text, "person", apply)

    def _setup_places(self, st, text):
        if text is None:
            return ("favourite places, separated by commas or one per line. Example: `Orchard, Tampines`. Tap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "Places saved.")
        s = self.settings()
        new = [p.strip().title() for p in re.split(r"[,\n]", text) if p.strip()]
        s.places += [p for p in new if p not in s.places]
        self.save_settings(s)
        return [Reply(f"✅ Saved {', '.join(new)}.")] + self._ask(st)

    def _setup_cards(self, st, text):
        if text is None:
            return ("credit cards, one per line:\n" + template_text("card") + "\nTap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "Cards saved. Earn rules can wait until you want /bestcard.")

        def apply(f):
            name = f"{f['bank']} {f['name']}"
            if find_account(self.repo, name):
                raise SetupError(f"{name} already exists.")
            pay = find_account(self.repo, f["pay_from"]) if f["pay_from"] else None
            if f["pay_from"] and (pay is None or pay.type == AccountType.CREDIT_CARD):
                raise SetupError(f"I don't know the account {f['pay_from']} to pay the bill from. Add it in the Accounts step first.")
            first = not [a for a in self.repo.all(Account) if a.type == AccountType.CREDIT_CARD]
            acct = self.repo.add(Account(id=new_id("ac"), name=name, type=AccountType.CREDIT_CARD, opening_balance=-(f["owed"] or Decimal("0.00")),
                                         aliases=(["cc", "card"] if first else []) + [name.lower().replace(" ", "")]))
            self.repo.add(Card(id=new_id("cd"), account_id=acct.id, bank=f["bank"], name=f["name"], last4=f["last4"], statement_day=f["statement_day"], due_day=f["due_day"],
                               limit=f["limit"] or Decimal("0"), annual_fee=f["annual_fee"] or Decimal("0"), fee_month=f["fee_month"] or 0,
                               reward_type=RewardType(f["reward"] or "miles")))
            bills_core.create_bill(self.repo, self.now(), name=f"{name} bill", due_day=f["due_day"], amount=f["owed"] or Decimal("0"), variable=True,
                                   account_id=pay.id if pay else "", lead_days=self.settings().default_lead_days, is_transfer=True, ref_id=acct.id)
            return (f"{name} ending {f['last4']}, owed {fmt(f['owed'] or Decimal('0'))}. Payment reminder on day {f['due_day']}"
                    + (f" from {pay.name}" if pay else "") + ", recorded as a transfer (never spending)")
        return self._lines(st, text, "card", apply)

    def _setup_insurance(self, st, text):
        if text is None:
            return ("policies, one per line:\n" + template_text("insurance") + "\nTap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "Insurance saved.")

        def apply(f):
            ins, _ = ins_core.add_policy(self.repo, self.now(), insurer=f["insurer"], product=f["product"], type=f["type"], premium=f["premium"], frequency=f["frequency"],
                                         next_due=f["next_due"], paid_by=f["paid_by"], cpf_part=f["cpf_part"], coverage_notes=f["notes"] or "")
            src = f", {ins_core.CPF_LABEL[ins.cpf_source]} {fmt(ins.cpf_part)}" if ins.cpf_source else ""
            return f"{ins.insurer} {ins.product}: {fmt(ins.premium)} {ins.frequency.replace('_', '-')}, next due {fdate(ins.next_due)}{src}"
        return self._lines(st, text, "insurance", apply)

    def _setup_vouchers(self, st, text):
        if text is None:
            return ("vouchers, one per line:\n" + template_text("voucher") + "\nTap Done when finished.", [("Done", "done")], True)
        if text == "@done":
            return self._finish_module(st, "Vouchers saved.")

        def apply(f):
            v = vouchers.add_voucher(self.repo, self.now(), f["name"], f["amount"], f["expiry"], links=f["links"] or [])
            return f"{vouchers.display_name(v)}: {fmt(v.remaining)}, expires {fdate(v.expires)}" + (f", {len(v.links)} link(s)" if v.links else "")
        return self._lines(st, text, "voucher", apply)

    def _setup_investments(self, st, text):
        menu = [("Brokerage cash", "cash"), ("Holdings", "holdings"), ("Monthly plans", "plans"), ("Done", "done")]
        modes = {1: ("broker_cash", "Brokerage cash, one platform per line"), 2: ("holding", "Holdings you own now, one per line"), 3: ("plan", "Monthly buying plans, one per line")}
        if text is None:
            if st.step == 0:
                return ("add your investing set-up. Brokerage cash is uninvested cash only (never the portfolio total); holdings are valued automatically from units and price. Pick what to add.", menu, False)
            key, label = modes[st.step]
            return (f"{label}:\n" + template_text(key) + "\nPaste several lines. Tap Back to menu when finished.", [("Back to menu", "menu")], True)
        if text in ("@cash", "@holdings", "@plans"):
            st.step = {"@cash": 1, "@holdings": 2, "@plans": 3}[text]
            return None
        if text == "@menu":
            st.step = 0
            return None
        if text == "@done":
            return self._finish_module(st, "Investments saved. Prices are fetched automatically.")
        if st.step == 0:
            raise SetupError("Tap one of the buttons: Brokerage cash, Holdings, Monthly plans or Done.")
        if st.step == 1:
            def apply(f):
                cur = norm_currency(f["currency"])
                name = f["platform"] if cur == "SGD" else f"{f['platform']} {cur}"
                if find_account(self.repo, name):
                    raise SetupError(f"{name} already exists.")
                aliases = [name.lower().replace(" ", "")] + ([f["platform"].lower()] if cur == "SGD" else [])
                self.repo.add(Account(id=new_id("ac"), name=name, type=AccountType.BROKERAGE, currency=cur, opening_balance=f["cash"], asset_group=AssetGroup.FIXED, aliases=aliases))
                return f"{name} cash {fmt_money(f['cash'], cur)}"
            return self._lines(st, text, "broker_cash", apply, "Add more lines, or tap Back to menu.")
        if st.step == 2:
            def apply(f):
                h = investments.add_holding(self.repo, self.now(), name=f["name"], symbol=f["symbol"], type=HoldingType(f["type"]), units=f["units"], cost_basis=f["cost"],
                                            platform=f["platform"] or "", currency=norm_currency(f["currency"]))
                return f"{h.name} ({h.symbol}): {f['units']} units, cost {fmt_money(h.cost_basis, h.currency)}"
            return self._lines(st, text, "holding", apply, "Add more lines, or tap Back to menu.")

        def apply(f):
            cands = investments.holdings_matching(self.repo, f["symbol"])
            if not cands:
                raise SetupError(f"I don't have {f['symbol']}. Add it under Holdings first.")
            if len(cands) > 1:
                raise SetupError(f"{f['symbol']} is held on " + " and ".join(c.platform or "no platform" for c in cands) + f". Name one, for example {cands[0].symbol}@{cands[0].platform or 'Platform'}.")
            h = cands[0]
            acct = find_account(self.repo, f["paid_from"]) if f["paid_from"] else None
            if f["paid_from"] and not acct:
                raise SetupError(f"I don't know the account {f['paid_from']}.")
            investments.add_plan(self.repo, self.now(), h, f["amount"], f["day"], acct.id if acct else "")
            return f"{h.symbol}: {fmt(f['amount'])} on day {f['day']} each month. I'll remind you daily until you log it."
        return self._lines(st, text, "plan", apply, "Add more lines, or tap Back to menu.")

    def _setup_finish(self, st, text):
        from ..core import networth
        s = self.settings()
        if text is None:
            return (f"you have {len(self.repo.all(Category))} categories, {len([a for a in self.repo.all(Account) if a.type != AccountType.VOUCHER])} accounts and "
                    f"{len(self.repo.all(__import__('finbot.domain.models', fromlist=['Person']).Person))} people. Tap Done to save your starting balances as your first snapshot.", [("Done", "done")], False)
        note = ""
        if s.first_snapshot_date is None and networth.fixed_accounts(self.repo):
            if self.prices and self.repo.find(Holding, status=ACTIVE):
                investments.refresh_prices(self.repo, self.prices, self.today(), self.fx)
            entered = {a.id: a.opening_balance for a in networth.fixed_accounts(self.repo)}
            try:
                snap, _ = networth.take_snapshot(self.repo, s, self.now(), entered, rates=self.rates())
                note = f" Your starting balances are saved as your first snapshot: net worth {fmt(snap.net_worth, 0)}."
            except LedgerError as e:
                note = f" I couldn't save your starting snapshot yet ({e}) Run /snapshot when it is ready."
        return self._finish_module(st, "All set." + note)
