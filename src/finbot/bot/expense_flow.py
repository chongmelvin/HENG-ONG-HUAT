"""Logging an expense from free text, with the clarifying questions from the test cases (PRD 4.2)."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from ..core import bills as bills_core, budgets, items as items_core, vouchers
from ..core.indicators import GREEN, RED, YELLOW
from ..core.ledger import ExpenseInput, LedgerError, active_expenses, create_expense, create_refund, delete_expense, last_expense, links_of, recompute_split
from ..core.lookup import find_account, find_category, find_person, near_name, norm
from ..core import people as people_core
from ..domain.enums import ACTIVE, AccountType, Bucket, Relationship
from ..domain.models import Account, Category, Expense, Payment, Person, Voucher
from ..domain.money import ZERO, fmt
from ..parsing.dates import relative
from ..parsing.entry_line import EXAMPLE as ENTRY_EXAMPLE, EXPECTED as ENTRY_EXPECTED, is_entry_line, parse_entry_line
from ..parsing.expense import Parsed, parse_expense
from ..parsing.fields import ParseError, fdate, fdate_dow, parse_date
from ..templates import LEGACY_EXPENSE, T
from ..v2 import fx as fx_core, trips
from ..core.ids import new_id
from .types import Button, Reply


class ExpenseFlow:
    # ------------------------------------------------------------------ entry point
    def log_text(self, text: str) -> list[Reply]:
        s = self.settings()
        trip = trips.active_trip(self.repo, s)
        vouchers.ensure_accounts(self.repo)
        if "," in text and is_entry_line(text):
            return self._entry_line(text, trip)
        if "," in text:
            csv = self._csv_expense(text, trip)
            if csv is not None:
                return csv
        p = parse_expense(self.repo, s, text, self.today(), trip_currency=trip.currency if trip else "")
        if p.amount is None and "," in text:                      # a comma entry with no payment: show the form instead of "cannot catch the amount"
            return [Reply("I couldn't find a payment in that.\nExpected: " + ENTRY_EXPECTED + "\nExample: " + ENTRY_EXAMPLE)]
        if trip:
            state = trips.check_state(self.repo, trip, self.today())
            if state == "ended":
                d = self.pend("trip_ended", {"text": text})
                return [Reply(f"Your {trip.name} trip ended {fdate(trip.end)}. Is this a trip expense or back home?",
                              self.buttons(d, [(trip.name, "trip", "yes"), ("Back home, end trip", "trip", "no")]))]
        draft = self.draft_from_parsed(p, trip)
        return self.advance(draft)

    # ------------------------------------------------------------------ drafts
    def draft_from_parsed(self, p: Parsed, trip) -> dict:
        return {
            "raw": p.raw, "amount": str(p.amount) if p.amount is not None else None,
            "ambiguous": [str(a) for a in p.ambiguous_amounts], "description": p.description,
            "category_id": p.category.id if p.category else "", "unknown_words": p.unknown_words,
            "account_id": p.account.id if p.account else "", "unknown_account": p.unknown_account or "",
            "payments": [[a.id, str(v)] for a, v in p.payments], "people": [x.id for x in p.people],
            "unknown_people": p.unknown_people, "person_suggestion": p.person_suggestion.id if p.person_suggestion else "",
            "unnamed": [r.value for r in p.unnamed], "location": p.location, "tags": p.tags,
            "date": p.spend_date.isoformat(), "date_error": p.date_error,
            "date_suggestion": p.date_suggestion.isoformat() if p.date_suggestion else "",
            "split_mode": p.split_mode, "split_values": {k: str(v) for k, v in p.split_values.items()},
            "claimable": p.claimable, "claimant": p.claimant, "big": p.big,
            "currency": p.currency, "foreign": str(p.foreign_amount) if p.foreign_amount is not None else "",
            "home": str(p.home_amount) if p.home_amount is not None else "",
            "trip_id": trip.id if trip else "", "bucket": "", "confirmed_large": False, "confirmed_dup": False, "asked_bucket": False,
        }

    def advance(self, d: dict) -> list[Reply]:
        """Work out the next question, or save when everything is known.

        Every question that wants a NAME (account, category, people, place) also takes typed text: anything typed instead of
        tapping a button is the answer, and a name we don't know yet is simply created. Typing never falls through to the
        expense parser while a question is open (that was the "cannot catch the amount" bug).
        """
        repo = self.repo
        d.setdefault("notices", [])
        d.setdefault("guard", None)

        def ask(text, rows_=None, field_=None) -> list[Reply]:
            payload = {**d, "waiting": field_} if field_ else d
            pend = self.pend("draft", payload, awaiting_text=bool(field_))
            return [Reply(text, self.buttons(pend, *(list(rows_ or []) + [[("Cancel", "cancel", "")]])))]

        def chunks(items, n=3):
            return [items[i:i + n] for i in range(0, len(items), n)]

        accounts = [a for a in repo.all(Account) if a.status == ACTIVE and a.type != AccountType.VOUCHER]
        if d["date_error"]:
            sug = d["date_suggestion"]
            if sug:
                sd = date.fromisoformat(sug)
                return ask(f"{d['date_error']} Did you mean {fdate(sd)}? Tap it, or type another date (dd mmm yy).", [[(fdate(sd), "date", sug)]], "date")
            return ask(d["date_error"] + " Type another date (dd mmm yy).", None, "date")
        if d["ambiguous"]:
            return ask("I see two amounts (" + " and ".join(d["ambiguous"]) + "). Which one is the total?", [[(f"S${a}", "amount", a) for a in d["ambiguous"]]], "amount")
        if d["amount"] is None and not d["home"]:
            return ask("How much?" if d.get("guided") else self.msg.say("missing_amount"), None, "amount")
        if d.get("pre_category"):                                # a category named in the comma form
            name, d["pre_category"] = d["pre_category"], ""
            return self._take_category(d, name)
        if d["guard"]:
            g = d["guard"]
            what = {"person": "person", "account": "account", "category": "category"}[g["field"]]
            return ask(f"I don't know a {what} called {g['text'].title()}. Did you mean {g['match_name']}? Tap it, or type a different name to add a new one.",
                       [[(g["match_name"], "guard_use", ""), (f"New: {g['text'].title()}", "guard_new", "")]], "guard")
        while d["unknown_people"]:                               # `with sam`: add Sam as a friend and carry on
            name = d["unknown_people"][0]
            near = near_name([p for p in repo.all(Person) if p.status == ACTIVE], name)
            if near:
                d["guard"] = {"field": "person", "text": name, "match": near.id, "match_name": near.name}
                return self.advance(d)
            d["unknown_people"].pop(0)
            person = people_core.add_person(repo, self.now(), name, Relationship.FRIEND)
            d["people"].append(person.id)
            d["notices"].append(f"Added {person.name} as a friend (change with /people set {person.name}, Family)")
        if d["unknown_account"]:
            rowsx = chunks([(a.name, "account", a.id) for a in accounts])
            return ask(f'"{d["unknown_account"]}" isn\'t one of your accounts. Tap one, or type a name to add a new account.', rowsx, "account")
        unres = next((i for i, x in enumerate(d["payments"]) if x and not x[0]), None)
        if unres is not None:
            nm, amt = d["payments"][unres][3], Decimal(d["payments"][unres][1])
            return ask(f'"{nm}" ({fmt(amt)}) isn\'t one of your accounts or vouchers. Tap an account, or type a name to add a new account.',
                       chunks([(a.name, "payacct", f"{unres}|{a.id}") for a in accounts]), "payacct")
        if not d["category_id"]:
            cats = [c for c in repo.all(Category) if c.status == ACTIVE]
            word = d["description"] or "this"
            return ask(f'Which category is "{word}"? Tap one, or type a name to add a new category.', chunks([(c.name, "cat", c.id) for c in cats]), "category")
        if not d["account_id"] and not d["payments"]:
            return ask("Which account? Tap one, or type a name to add a new account.", chunks([(a.name, "account", a.id) for a in accounts]), "account")
        if d.get("guided") and not d.get("people_done"):
            ppl = [p for p in repo.all(Person) if p.status == ACTIVE and p.id not in d["people"]]
            chosen = ", ".join(self.person_name(x) for x in d["people"])
            rowsx = [[("Alone" if not d["people"] else "Done", "peopledone", "")]] + chunks([(p.name, "addperson", p.id) for p in ppl])
            return ask("With whom?" + (f" So far: {chosen}." if chosen else "") + " Tap names, or type names (comma-separated) to add new people.", rowsx, "people")
        if d.get("guided") and not d.get("place_done"):
            places = self.settings().places
            return ask("Location? Tap one, or type a new place.", chunks([(pl, "place", pl) for pl in places]) + [[("Skip", "place", "")]], "place")
        cat = repo.get(Category, d["category_id"])
        if not d["bucket"]:
            if d["trip_id"]:
                d["bucket"] = Bucket.YEARLY.value
            elif cat.ask_me and not d["asked_bucket"]:
                amt = d["home"] or d["amount"]
                return ask(f"{cat.name} S${amt}. Count this toward Monthly or Yearly?", [[("Monthly", "bucket", "monthly"), ("Yearly", "bucket", "yearly")]])
            else:
                d["bucket"] = cat.default_bucket.value
        total = Decimal(d["home"] or d["amount"])
        if total > self.settings().large_amount and not d["confirmed_large"]:
            return ask(f"⚠️ That is above {fmt(self.settings().large_amount, 0)}. Please confirm: {fmt(total)}.", [[("Confirm", "large", ""), ("Fix amount", "fix", "")]])
        if not d["confirmed_dup"] and self._looks_duplicate(d, total):
            return ask("⚠️ This looks the same as an entry from a moment ago. Save anyway?", [[("Save", "dup", ""), ("Skip", "cancel", "")]])
        return self.save_draft(d)

    def _looks_duplicate(self, d: dict, total: Decimal) -> bool:
        window = timedelta(seconds=self.settings().dup_window_s)
        for e in active_expenses(self.repo):
            if e.created_at and self.now() - e.created_at <= window and e.amount == total \
                    and e.description.lower() == d["description"].lower() and e.spend_date.isoformat() == d["date"]:
                return True
        return False

    # ------------------------------------------------------------------ saving
    def save_draft(self, d: dict) -> list[Reply]:
        repo, s = self.repo, self.settings()
        total = Decimal(d["amount"]) if d["amount"] else Decimal(d["home"])
        currency, foreign, rate = "SGD", None, None
        if d["currency"]:
            trip = repo.get(trips.Trip, d["trip_id"]) if d["trip_id"] else None
            try:
                sgd, rate, src = fx_core.to_home(Decimal(d["foreign"]), currency=d["currency"], home_amount=Decimal(d["home"]) if d["home"] else None,
                                                 on=date.fromisoformat(d["date"]), manual_rate=trip.manual_rate if trip else None, provider=self.fx)
            except fx_core.FxError:
                pend = self.pend("draft", {**d, "waiting": "home"}, awaiting_text=True)
                return [Reply(f"I couldn't get a {d['currency']} rate right now. How much was that in SGD?")]
            currency, foreign, total = d["currency"], Decimal(d["foreign"]), sgd
        payments = [Payment(x[0], Decimal(x[1]), x[2] if len(x) > 2 else "") for x in d["payments"]] or [Payment(d["account_id"], total)]
        people_ids = list(d["people"])
        for rel in d["unnamed"]:
            people_ids.append(people_core.ensure_group_person(repo, self.now(), Relationship(rel)).id)
        inp = ExpenseInput(
            amount=total, category_id=d["category_id"], bucket=Bucket(d["bucket"]), payments=payments, spend_date=date.fromisoformat(d["date"]),
            description=d["description"], people=people_ids, location=d["location"], tags=d["tags"], split_mode=d["split_mode"],
            split_values={k: Decimal(v) for k, v in d["split_values"].items()}, claimable=d["claimable"], claimant=d["claimant"],
            trip_id=d["trip_id"], currency=currency, foreign_amount=foreign, fx_rate=rate)
        try:
            res = create_expense(repo, s, inp, self.now())
        except vouchers.InsufficientVoucher as e:
            pend = self.pend("draft", d)
            accts = [a for a in repo.all(Account) if a.status == ACTIVE and a.type != AccountType.VOUCHER]
            ask_ = (f"⚠️ {e.scheme} has only {fmt(e.left)} left. Use it and pay the rest with another account?" if e.left > 0
                    else f"⚠️ {e.scheme} has nothing left. Pay with another account?")
            return [Reply(ask_, self.buttons(pend, *[[(a.name, "voucherrest", f"{a.id}|{e.left}|{e.scheme}") for a in accts[i:i + 3]] for i in range(0, len(accts), 3)], [("Cancel", "cancel", "")]))]
        except LedgerError as e:
            return [Reply(str(e))]
        loc = (d.get("location") or "").strip()
        if loc and loc.lower() not in [p.lower() for p in s.places]:
            s.places.append(loc)
            self.save_settings(s)
            d["notices"].append(f"Saved place {loc}")
        return [self.saved_reply(res, d)] + self._followups(res, d)

    def saved_reply(self, res, d: dict) -> Reply:
        e, s, b = res.expense, self.settings(), self.badge()
        cat = self.cat_name(e.category_id)
        accts = " + ".join(f"{self.acct_name(p.account_id)} {fmt(p.amount)}" if len(e.payments) > 1 else self.acct_name(p.account_id) for p in e.payments)
        who = ", ".join(self.person_name(p) for p in e.people) or "Alone"
        when = "today" if e.spend_date == e.entry_date else f"spent {fdate_dow(e.spend_date)} (entered today)"
        if e.currency != "SGD":
            amt = f"{e.foreign_amount:,.0f} {e.currency} = {fmt(e.amount)}"
        else:
            amt = fmt(e.amount)
        trip_tag = f"[{self.repo.get(trips.Trip, e.trip_id).name}] " if e.trip_id else ""
        lead = self.msg.say("saved")
        head = f"✅ {trip_tag}{lead} {amt}, {cat}, {accts}, {who}, {when}." if lead.endswith(".") else f"✅ {trip_tag}{lead} {amt}, {cat}, {accts}, {who}, {when}."
        lines = [head]
        for p in e.payments:                                    # how much is left on each voucher scheme spent from
            pa = self.repo.get(Account, p.account_id)
            if pa and pa.type == AccountType.VOUCHER:
                left = sum((v.remaining for v in vouchers.active(self.repo, pa.name)), Decimal("0"))
                lines.append(f"🎟 {pa.name} left: {fmt(left)}")
        for tu in res.topups:
            lines.append(f"🔄 Topped up {tu.account.name} {fmt(tu.transfer.amount)} from {tu.source.name} (it had {fmt(tu.had)}).")
            if tu.source_after < 0:
                lines.append(f"⚠️ {tu.source.name} would now be {fmt(tu.source_after)}. Check it with /snapshot.")
        if res.receivables:
            owed = " ".join(f"{b.pre(self._owed_light(0))}{self.person_name(r.person_id)} owes {fmt(r.amount)}." for r in res.receivables)
            lines.append(f"Split {'equally' if e.split_mode == 'equal' else e.split_mode} ({len(e.people) + 1}): your share {fmt(e.my_share)}. {owed}")
        elif e.split_mode == "treat":
            lines.append("Tagged Treating. No one owes you.")
        lines += self._budget_lines(e)
        if d.get("notices"):
            lines.append("➕ " + "; ".join(d["notices"]) + ".")
        buttons = [[Button("Edit", f"e:{e.id}:menu"), Button("Delete", f"e:{e.id}:del")]]
        if e.bucket == Bucket.MONTHLY:
            buttons[0].append(Button("Move to Yearly", f"e:{e.id}:yearly"))
        elif not e.trip_id:
            buttons[0].append(Button("Move to Monthly", f"e:{e.id}:monthly"))
        if res.receivables or e.claimable:
            pass
        return Reply("\n".join(lines), buttons)

    def _owed_light(self, days: int) -> str:
        from ..core.indicators import owed_light
        return owed_light(days)

    def _budget_lines(self, e: Expense) -> list[str]:
        s, b = self.settings(), self.badge()
        out = []
        ls = budgets.lines_for(self.repo, e)
        for l in ls:
            if l.label == "Yearly bucket":
                pace = budgets.yearly_pace(self.repo, e.spend_date)
                tail = f" (pace: {'on track' if pace and pace[2] == GREEN else 'a bit ahead' if pace and pace[2] == YELLOW else 'ahead of pace'})" if pace else ""
                out.append(f"{b.pre(l.light)}Yearly bucket left: {fmt(l.left, 0)} of {fmt(l.limit, 0)}{tail}.")
            else:
                word = "Monthly budget" if l.label == "Monthly budget" else l.label
                note = f" ({l.used_pct:.0f}% used)" if l.light == YELLOW else ""
                out.append(f"{b.pre(l.light)}{word} left: {fmt(l.left, 0)} of {fmt(l.limit, 0)}{note}." if l.left >= 0 else f"{b.pre(l.light)}{word}: {fmt(l.spent, 0)} of {fmt(l.limit, 0)}.")
        breach = budgets.check_breach(self.repo, s, e)
        if breach:
            if breach.kind == "still":
                out.append(self.msg.say("breach_still", label=breach.label, over=fmt(breach.over_by, 0)))
            else:
                ls_ = next((l for l in ls if l.label == breach.label), None)
                out.append(f"{b.pre(RED)}" + self.msg.say("breach_first" if breach.kind == "first" else "breach_firm", scold=True, label=breach.label,
                                                           over=fmt(breach.over_by, 0), spent=fmt(ls_.spent, 0) if ls_ else "", limit=fmt(ls_.limit, 0) if ls_ else "", n=breach.months_in_row))
        else:
            for l in ls:
                if l.light == YELLOW and 80 <= l.used_pct < 100:
                    out.append(self.msg.say("warn80", label=l.label, pct=f"{l.used_pct:.0f}"))
                    break
        return out

    def _followups(self, res, d: dict) -> list[Reply]:
        e, s = res.expense, self.settings()
        out = []
        if items_core.should_prompt(s, e, d["big"]):
            p = self.pend("bigticket", {"expense_id": e.id})
            out.append(Reply("Track this as a big-ticket item?", self.buttons(p, [("Yes", "bt", "yes"), ("Skip", "bt", "no")])))
        if res.claim:
            out.append(Reply(f"Claim: {res.claim.claimant}, status Unclaimed. Use /claims to submit."))
        return out

    # ------------------------------------------------------------------ callbacks for drafts
    def draft_callback(self, p, action: str, arg: str) -> list[Reply]:
        d = p.payload
        d.pop("waiting", None)
        self.drop(p)
        d.setdefault("notices", [])
        if action == "cancel":
            return [Reply("Cancelled. Nothing saved.")]
        if action == "amount":
            d["amount"], d["ambiguous"] = arg, []
            if d["currency"]:
                d["foreign"] = arg
        elif action == "date":
            d["date"], d["date_error"], d["date_suggestion"] = arg, "", ""
        elif action == "account":
            d["account_id"], d["unknown_account"] = arg, ""
        elif action == "cat":
            d["category_id"] = arg
            word = " ".join(d.get("unknown_words") or [])
            if word:
                c = self.repo.get(Category, arg)
                if word not in [norm(x) for x in c.aliases] and len(word.split()) <= 3:
                    c.aliases.append(word)
                    self.repo.update(c)
        elif action == "bucket":
            d["bucket"], d["asked_bucket"] = arg, True
        elif action == "useperson":
            d["people"].append(arg)
            d["unknown_people"] = d["unknown_people"][1:]
        elif action == "addperson":
            d["people"].append(arg)
        elif action == "peopledone":
            d["people_done"] = True
        elif action == "place":
            d["location"], d["place_done"] = arg, True
        elif action == "guard_use":
            self._guard_use(d)
        elif action == "guard_new":
            g = d["guard"]
            d["guard"] = None
            return self._take(d, g["field"], g["text"], force_new=True)
        elif action == "large":
            d["confirmed_large"] = True
        elif action == "dup":
            d["confirmed_dup"] = True
        elif action == "fix":
            d["amount"], d["home"] = None, ""
        elif action == "trip":
            if arg == "no":
                trips.end_trip(self.repo, self.settings(), self.now())
            return self.log_text(d["text"]) if "text" in d else []
        elif action == "voucherrest":
            aid, left, scheme = (arg.split("|") + ["", ""])[:3]
            pays = d["payments"] or [[d["account_id"], str(Decimal(d["amount"] or d["home"]))]]
            for i, x in enumerate(pays):
                pa = self.repo.get(Account, x[0])
                b = self.repo.get(Voucher, x[2]) if len(x) > 2 and x[2] else None
                if pa and pa.type == AccountType.VOUCHER and (not scheme or pa.name.lower() == scheme.lower() or (b and vouchers.display_name(b).lower() == scheme.lower())):
                    short = Decimal(x[1]) - Decimal(left)
                    if Decimal(left) > 0:
                        x[1] = left
                    else:
                        pays.pop(i)
                    pays.append([aid, str(short), ""])
                    break
            d["payments"] = pays
        elif action == "payacct":
            idx, aid = arg.split("|")
            d["payments"][int(idx)] = [aid, d["payments"][int(idx)][1], ""]
        return self.advance(d)

    def draft_text(self, p, text: str) -> list[Reply]:
        """Typed text answering whatever question is open. A typed name that is new is created."""
        d = p.payload
        w = d.pop("waiting", None)
        self.drop(p)
        d.setdefault("notices", [])
        t = text.strip()
        if w in ("amount", "home"):
            try:
                val = Decimal(t.replace("S$", "").replace("$", "").replace(",", ""))
            except Exception:
                return [Reply("I need a number, for example 5.50.")] + self._reawait(d, w)
            if val <= 0:
                return [Reply("The amount must be more than 0. Try again.")] + self._reawait(d, w)
            d["amount" if w == "amount" else "home"] = str(val)
            if w == "amount":
                d["ambiguous"] = []
                if d["currency"]:
                    d["foreign"] = str(val)
            return self.advance(d)
        if w == "date":
            try:
                nd = relative(t, self.today()) or parse_date(t, today=self.today())
            except ParseError as e:
                return [Reply(str(e))] + self._reawait(d, w)
            if nd > self.today():
                return [Reply("That date is in the future. Try another.")] + self._reawait(d, w)
            d["date"], d["date_error"], d["date_suggestion"] = nd.isoformat(), "", ""
            return self.advance(d)
        if w == "guard":                                          # typed instead of tapping: use the typed text as a new name
            g = d["guard"]
            d["guard"] = None
            return self._take(d, g["field"], t, force_new=True)
        if w == "payacct":
            return self._take_payacct(d, t)
        if w in ("account", "category", "people", "place"):
            return self._take(d, w, t)
        return self.advance(d)

    def _reawait(self, d: dict, field_: str) -> list[Reply]:
        self.pend("draft", {**d, "waiting": field_}, awaiting_text=True)
        return []

    # ---- pick-or-create ---------------------------------------------------------------
    def _take(self, d: dict, field_: str, text: str, force_new: bool = False) -> list[Reply]:
        if field_ == "account":
            return self._take_account(d, text, force_new)
        if field_ == "category":
            return self._take_category(d, text, force_new)
        if field_ == "person":
            return self._take_people(d, text, force_new, from_guard=True)
        if field_ == "people":
            return self._take_people(d, text, force_new)
        return self._take_place(d, text)

    def _guard(self, d, field_: str, text: str, near):
        d["guard"] = {"field": field_, "text": text, "match": near.id, "match_name": near.name}
        return self.advance(d)

    def _guard_use(self, d: dict) -> None:
        g = d["guard"]
        d["guard"] = None
        if g["field"] == "person":
            d["people"].append(g["match"])
            d["unknown_people"] = [n for n in d["unknown_people"] if n.lower() != g["text"].lower()]
        elif g["field"] == "account":
            d["account_id"], d["unknown_account"] = g["match"], ""
        else:
            d["category_id"] = g["match"]

    def _make_account(self, text: str) -> Account:
        a = self.repo.add(Account(id=new_id("ac"), name=text.strip().title(), type=AccountType.EWALLET, aliases=[norm(text)]))
        self.audit("create", "accounts", a.id, a.name)
        return a

    def _take_payacct(self, d, text):
        idx = next((i for i, x in enumerate(d["payments"]) if x and not x[0]), None)
        if idx is not None:
            a = find_account(self.repo, text) or self._make_account(text)
            d["payments"][idx] = [a.id, d["payments"][idx][1], ""]
        return self.advance(d)

    def _take_account(self, d, text, force_new=False):
        a = find_account(self.repo, text)
        if a:
            d["account_id"], d["unknown_account"] = a.id, ""
            return self.advance(d)
        near = near_name([x for x in self.repo.all(Account) if x.status == ACTIVE and x.type != AccountType.VOUCHER], text)
        if near and not force_new:
            return self._guard(d, "account", text, near)
        a = self._make_account(text)
        d["account_id"], d["unknown_account"] = a.id, ""
        d["notices"].append(f"Added account {a.name} (e-wallet; balance not tracked until your next snapshot)")
        return self.advance(d)

    def _take_category(self, d, text, force_new=False):
        c = find_category(self.repo, text)
        if c:
            d["category_id"] = c.id
        else:
            near = near_name([x for x in self.repo.all(Category) if x.status == ACTIVE], text)
            if near and not force_new:
                return self._guard(d, "category", text, near)
            c = self.repo.add(Category(id=new_id("ca"), name=text.strip().title()))
            self.audit("create", "categories", c.id, c.name)
            d["category_id"] = c.id
            d["notices"].append(f"Added category {c.name} (Monthly, no limit; set one with /budget set {c.name}, 100)")
        word = " ".join(d.get("unknown_words") or [])
        if word and word not in [norm(x) for x in c.aliases] and norm(c.name) != word and len(word.split()) <= 3:
            c.aliases.append(word)
            self.repo.update(c)
        return self.advance(d)

    def _take_people(self, d, text, force_new=False, from_guard=False):
        if not from_guard and norm(text) in ("alone", "none", "no", "nobody", "no one", "skip"):
            d["people_done"] = True
            return self.advance(d)
        names = [x.strip() for x in (text.split(",") if "," in text else [text]) if x.strip()]
        for name in names:
            person = find_person(self.repo, name)
            if person is None:
                near = near_name([x for x in self.repo.all(Person) if x.status == ACTIVE], name)
                if near and not force_new and len(names) == 1:
                    return self._guard(d, "person", name, near)
                person = people_core.add_person(self.repo, self.now(), name, Relationship.FRIEND)
                d["notices"].append(f"Added {person.name} as a friend (change with /people set {person.name}, Family)")
            if person.id not in d["people"]:
                d["people"].append(person.id)
            d["unknown_people"] = [n for n in d["unknown_people"] if norm(n) != norm(name)]
        d["people_done"] = True
        return self.advance(d)

    def _take_place(self, d, text):
        if norm(text) in ("skip", "none", "no", "nowhere"):
            d["place_done"] = True
            return self.advance(d)
        known = {p.lower(): p for p in self.settings().places}
        d["location"] = known.get(text.strip().lower(), text.strip().title())
        d["place_done"] = True
        return self.advance(d)

    # ---- the entry line: Description, Category, Payment, Payment, ..., extras ----------------------
    def _entry_line(self, text: str, trip) -> list[Reply]:
        try:
            f = parse_entry_line(text, self.today())
        except ParseError as e:
            return [Reply(str(e))]
        repo = self.repo
        dt = f["date"] or self.today()
        p = Parsed(raw=text, amount=f["total"], description=f["description"], spend_date=dt, location=f["place"].title(), tags=list(f["tags"]),
                   claimable="Claim" in f["tags"], claimant=f["claimant"])
        if dt > self.today():
            p.date_error = f"{dt:%d %b %y} is in the future."
        p.category = find_category(repo, f["category"])
        for name in f["with_"].replace(",", " ").split():
            person = find_person(repo, name)
            if person:
                p.people.append(person)
            else:
                p.unknown_people.append(name)
        if f["mode"] and (p.people or p.unknown_people):
            p.split_mode = "equal" if f["mode"] == "split" else "treat"
        d = self.draft_from_parsed(p, trip)
        if p.category is None:
            d["pre_category"] = f["category"]
        pays = []
        for amt, name in f["payments"]:
            nn = norm(name)
            batch = next((v for v in repo.all(Voucher) if v.status == "active" and v.label and norm(v.label) == nn), None)
            if batch:
                pays.append([vouchers.ensure_voucher_account(repo, batch.scheme).id, str(amt), batch.id])
                continue
            acct = find_account(repo, name)
            pays.append([acct.id, str(amt), ""] if acct else ["", str(amt), "", name])
        d["payments"] = pays
        d["account_id"] = next((x[0] for x in pays if x[0]), "")
        return self.advance(d)

    # ---- the older comma form: Description, Amount, Account, Category, With, Place, Date -----
    def _csv_expense(self, text: str, trip) -> Optional[list[Reply]]:
        parts = [x.strip() for x in text.split(",")]
        if len(parts) < 2 or not re.match(r"^(?:s?\$)?\d[\d,]*(?:\.\d+)?$", parts[1], re.I):
            return None                                           # not the comma form: let the quick-text parser have it
        try:
            f = LEGACY_EXPENSE.parse(text, self.today())
            dt = self.today()
            if f["date"]:
                dt = relative(f["date"], self.today()) or parse_date(f["date"], today=self.today(), label="date")
        except ParseError as e:
            return [Reply(str(e))]
        repo = self.repo
        p = Parsed(raw=text, amount=f["amount"], description=f["description"], spend_date=dt, location=(f["place"] or "").title())
        if dt > self.today():
            p.date_error, p.date_suggestion = "That date is in the future.", None
        if f["account"]:
            a = find_account(repo, f["account"])
            p.account, p.unknown_account = (a, None) if a else (None, f["account"])
        if f["category"]:
            p.category = find_category(repo, f["category"])
        else:
            for w in f["description"].split():
                p.category = find_category(repo, w)
                if p.category:
                    break
            p.category = p.category or find_category(repo, f["description"])
        if p.category is None and not f["category"]:
            p.unknown_words = [norm(f["description"])]
        for name in (f["with_"] or "").replace(",", " ").split():
            person = find_person(repo, name)
            if person:
                p.people.append(person)
            else:
                p.unknown_people.append(name)
        d = self.draft_from_parsed(p, trip)
        if f["category"] and p.category is None:
            d["pre_category"] = f["category"]
        d["guided_csv"] = True
        return self.advance(d)
