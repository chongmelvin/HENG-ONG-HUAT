"""v2 commands: trips, investments, rewards, best card, subscriptions, loans, yearly plan, fees (PRD 6)."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from ..core import budgets, indicators as ind, savings
from ..core.ledger import LedgerError, NetIndex, active_expenses
from ..core.lookup import norm
from ..domain.enums import ACTIVE, AccountType, HoldingType
from ..domain.models import Card, Holding, Loan, RewardBalance, RewardProgram, Trip
from ..domain.money import D, ZERO, fmt, fmt_money
from ..parsing.currency import norm_currency
from ..parsing.dates import MONTHS
from ..parsing.expense import CURRENCIES
from ..parsing.fields import ParseError, fdate
from ..templates import T
from ..core.lookup import find_account
from ..domain.models import Account, Holding, InvestmentPlan, Trade
from ..v2 import annual, bestcard, investments, loans, rewards, subscriptions, trips
from .types import Button, Reply


class CommandsV2:
    # ------------------------------------------------------------------ /trip
    def cmd_trip(self, args: str) -> list[Reply]:
        toks = args.split()
        s = self.settings()
        sub = toks[0].lower() if toks else ""
        if sub == "start" and "," in args:
            f = T["trip"].parse(args.split(None, 1)[1], self.today())
            cur = (f["currency"] or "SGD").upper()
            if cur.lower() not in CURRENCIES:
                return [Reply(f'I don\'t know the currency "{cur}". Try JPY, USD, KRW, THB.\nExpected: ' + T["trip"].expected + "\nExample: " + T["trip"].example)]
            try:
                t = trips.start_trip(self.repo, s, self.now(), name=f["name"], start=f["start"], end=f["end"], currency=cur, budget=f["budget"])
            except trips.TripConflict as e:
                return [Reply(f"{e.active.name} is still on. End it or pause it first.", [[Button("End it", "x:tripend"), Button("Pause it", "x:trippause")]])]
            tail = f" Optional trip limit {fmt(t.budget, 0)} (inside the Yearly bucket)." if t.budget else ""
            return [Reply(f"✅ {self.msg.say('trip_on')} {t.name}, {cur}, from {fdate(t.start)}" + (f" to {fdate(t.end)}" if t.end else "") + f". Trip spend counts under your Yearly bucket.{tail}")]
        if sub == "start":
            m = re.match(r"start\s+(.+?)\s+(\d{1,2})\s+([a-z]{3,4})(?:\s+to\s+(\d{1,2})\s+([a-z]{3,4}))?(?:\s+([a-z]{3}))?(?:\s+budget\s+(\d+))?\s*$", args, re.I)
            if not m:
                return [Reply("Expected: " + T["trip"].expected + "\nExample: /trip start " + T["trip"].example)]
            name, d1, m1, d2, m2, cur, bud = m.groups()
            y = self.today().year
            start = date(y, MONTHS[m1.lower()[:3]], int(d1))
            end = date(y, MONTHS[m2.lower()[:3]], int(d2)) if d2 else None
            currency = (cur or "").upper() or "SGD"
            if cur and cur.lower() not in CURRENCIES:
                return [Reply(f'I don\'t know the currency "{cur}". Try jpy, usd, krw, thb...')]
            try:
                t = trips.start_trip(self.repo, s, self.now(), name=name.title(), start=start, end=end, currency=currency, budget=D(bud) if bud else None)
            except trips.TripConflict as e:
                p = self.pend("confirm", {"do": "noop", "args": {}})
                return [Reply(f"{e.active.name} is still on. End it or pause it first.", [[Button("End it", "x:tripend"), Button("Pause it", "x:trippause")]])]
            tail = f" Optional trip limit {fmt(t.budget, 0)} (inside the Yearly bucket)." if t.budget else ""
            return [Reply(f"✅ {self.msg.say('trip_on')} {t.name}, {currency}. Trip spend counts under your Yearly bucket.{tail}")]
        if sub in ("pause", "end", "resume", "summary"):
            if sub == "summary":
                t = self.repo.get(Trip, s.active_trip_id) or max(self.repo.all(Trip), key=lambda x: x.start, default=None)
                if not t:
                    return [Reply("No trips yet.")]
                sm = trips.summary(self.repo, t.id)
                top = ", ".join(f"{k} {fmt(v, 0)}" for k, v in sorted(sm.by_category.items(), key=lambda kv: -kv[1])[:4])
                lim = f", {self.badge().pre(ind.budget_light(sm.budget_used_pct))}{sm.budget_used_pct:.0f}% of the trip limit" if sm.budget_used_pct is not None else ""
                return [Reply(f"{t.name}: {fmt(sm.total)} in SGD, {fmt(sm.per_day)} a day{lim}.\nBy category: {top}.")]
            if sub == "resume":
                paused = [t for t in self.repo.all(Trip) if t.paused]
                if not paused:
                    return [Reply("No paused trip.")]
                trips.resume_trip(self.repo, s, paused[-1].id)
                return [Reply(f"✅ Back on the {paused[-1].name} trip.")]
            if not s.active_trip_id:
                return [Reply("No trip is on.")]
            t = trips.pause_trip(self.repo, s) if sub == "pause" else trips.end_trip(self.repo, s, self.now())
            return [Reply(f"✅ {t.name} {'paused' if sub == 'pause' else 'ended'}. Normal mode is back.")]
        return [Reply("Expected: start " + T["trip"].expected + "\nExample: /trip start " + T["trip"].example + "\nAlso: /trip pause | resume | end | summary")]

    # ------------------------------------------------------------------ /invest
    def cmd_invest(self, args: str) -> list[Reply]:
        toks = args.split()
        sub = toks[0].lower() if toks else ""
        tail = args.split(None, 1)[1] if len(toks) > 1 else ""
        if sub == "add":
            if not tail:
                return [Reply("Expected: " + T["holding"].expected + "\nExample: /invest add " + T["holding"].example)]
            if "," in tail:
                f = T["holding"].parse(tail, self.today())
                h = investments.add_holding(self.repo, self.now(), name=f["name"], symbol=f["symbol"], type=HoldingType(f["type"]), units=f["units"], cost_basis=f["cost"],
                                            platform=f["platform"] or "", currency=norm_currency(f["currency"]))
                return [Reply(f"✅ Added {h.name}: {f['units']} units, cost {fmt_money(h.cost_basis, h.currency)}, priced in {h.currency}. Prices are fetched automatically.")]
            if len(toks) < 6:
                return [Reply("Expected: " + T["holding"].expected + "\nExample: /invest add " + T["holding"].example)]
            try:
                typ = HoldingType(toks[2].lower())
            except ValueError:
                return [Reply("Type must be stock, etf or crypto.")]
            h = investments.add_holding(self.repo, self.now(), name=" ".join(toks[5:]), symbol=toks[1], type=typ, units=D(toks[3]), cost_basis=D(toks[4]))
            return [Reply(f"✅ Added {h.name}. Prices are fetched automatically.")]
        if sub == "platform":
            bits = [b.strip() for b in tail.split(",")]
            if len(bits) != 2 or not all(bits):
                return [Reply("Expected: Symbol, Platform\nExample: /invest platform BTC, Coinbase")]
            blank = [h for h in investments.holdings_matching(self.repo, bits[0]) if not h.platform]
            if len(blank) != 1:
                return [Reply(f"I need exactly one {bits[0]} holding without a platform to rename; I found {len(blank)}.")]
            if any(h.platform.lower() == bits[1].lower() for h in investments.holdings_matching(self.repo, bits[0])):
                return [Reply(f"{bits[0]} on {bits[1]} already exists.")]
            h = blank[0]
            h.platform = bits[1]
            self.repo.update(h)
            return [Reply(f"✅ {h.name} is now on {bits[1]}.")]
        if sub == "plan":
            if not tail:
                plans = self.repo.find(InvestmentPlan, status=ACTIVE)
                if not plans:
                    return [Reply("No monthly plans yet.\nExpected: " + T["plan"].expected + "\nExample: /invest plan " + T["plan"].example)]
                return [Reply("\n".join(f"{self.repo.get(Holding, p.holding_id).symbol}: {fmt(p.amount)} on day {p.day}" + (f" from {self.acct_name(p.paid_from)}" if p.paid_from else "") for p in plans)
                              + "\nI remind you daily from the plan day until you log the buy.")]
            f = T["plan"].parse(tail, self.today())
            cands = investments.holdings_matching(self.repo, f["symbol"])
            if not cands:
                return [Reply(f"I don't have {f['symbol']}. Add it first: /invest add {T['holding'].example}")]
            if len(cands) > 1:
                return [Reply(f"{f['symbol']} is held on " + " and ".join(h.platform or "no platform" for h in cands) + f". Name one, for example {cands[0].symbol}@{cands[0].platform or 'Platform'}.")]
            h = cands[0]
            acct = find_account(self.repo, f["paid_from"]) if f["paid_from"] else None
            if f["paid_from"] and not acct:
                return [Reply(f"I don't know the account {f['paid_from']}.")]
            investments.add_plan(self.repo, self.now(), h, f["amount"], f["day"], acct.id if acct else "")
            return [Reply(f"✅ {h.symbol}: {fmt(f['amount'])} on day {f['day']} each month. I'll remind you daily from the {f['day']}th until you log the buy (tap Skip this month to stop).")]
        out = []
        if (not toks or sub == "refresh") and self.prices:
            res = investments.refresh_prices(self.repo, self.prices, self.today(), self.fx)
            if res.stale:
                out.append(Reply("⚠️ I couldn't fetch " + ", ".join(h.name for h in res.stale) + ". Using the last known price, marked stale."))
        rows = investments.table(self.repo, self.today())
        if not rows:
            return out + [Reply("No holdings yet.\nExpected: " + T["holding"].expected + "\nExample: /invest add " + T["holding"].example)]
        tot = sum((r.value for r in rows), ZERO)
        lines = [f"Investments {fmt(tot, 0)}:"] + [f"{r.label}{' *' if r.stale else ''}: " + (f"{fmt_money(r.native_value, r.currency, 0)} = " if r.currency != "SGD" else "")
                                                    + f"{fmt(r.value, 0)} ({r.return_pct:+.1f}%, {r.share_pct:.0f}% of total)" for r in rows]
        by_sym: dict[str, list] = {}
        for r in rows:
            by_sym.setdefault(r.holding.symbol.lower(), []).append(r)
        for grp in by_sym.values():                             # a symbol held on several platforms also gets a combined line
            if len(grp) > 1:
                lines.append(f"{grp[0].holding.symbol} total: {fmt(sum((r.value for r in grp), ZERO), 0)} across " + ", ".join(r.holding.platform or "no platform" for r in grp))
        big = investments.concentration_flags(self.repo)
        if big:
            lines.append(f"⚠️ {big[0].holding.symbol} is {big[0].share_pct:.0f}% of your investments across all platforms (flag above 30%).")
        lines.append("Log a purchase with /buy. Brokerage cash is separate: /snapshot asks for the cash only.")
        return out + [Reply("\n".join(lines), sensitive=True)]

    def cmd_buy(self, args: str) -> list[Reply]:
        """/buy Symbol, Value, amount|units, Price, Paid from, Date. Fractional shares are fine (S$100 of QQQ)."""
        if not args.strip():
            return [Reply("Expected: " + T["buy"].expected + "\nExample: /buy " + T["buy"].examples[0] + "\nOr by units: /buy " + T["buy"].examples[1], html=False)]
        f = T["buy"].parse(args, self.today())
        acct = find_account(self.repo, f["paid_from"]) if f["paid_from"] else None
        if f["paid_from"] and not acct:
            return [Reply(f"I don't know the account {f['paid_from']}. Use one of your accounts, or leave it blank.")]
        h, cands = investments.pick_holding(self.repo, f["symbol"], acct)
        if not cands:
            return [Reply(f"I don't have {f['symbol']}. Add it first:\n/invest add {T['holding'].example}")]
        if h is None:                                          # the same symbol on several platforms and nothing says which
            p = self.pend("pick_holding", {"args": args})
            return [Reply(f"{cands[0].symbol} is held on more than one platform. Which one is this purchase?",
                          self.buttons(p, *[[(investments.holding_label(self.repo, c), "pick", c.id)] for c in cands], [("Cancel", "cancel", "")]))]
        return self._do_buy(f, h, acct)

    def pick_holding_callback(self, p, action: str, arg: str) -> list[Reply]:
        self.drop(p)
        if action == "cancel":
            return [Reply("Cancelled. Nothing recorded.")]
        f = T["buy"].parse(p.payload["args"], self.today())
        h = self.repo.get(Holding, arg)
        acct = find_account(self.repo, f["paid_from"]) if f["paid_from"] else None
        return self._do_buy(f, h, acct)

    def _do_buy(self, f: dict, h: Holding, acct) -> list[Reply]:
        if acct is None:                                       # default: the platform's cash in the holding's currency, else any cash there, else the last account used
            plat = (h.platform or "").lower()
            cash = [a for a in self.repo.all(Account) if a.type == AccountType.BROKERAGE and plat and a.name.lower().startswith(plat) and a.status == ACTIVE]
            acct = next((a for a in cash if a.currency == h.currency), None) or next((a for a in cash if a.currency == "SGD"), None)
            if acct is None:
                lb = investments.last_buy(self.repo, h.id)
                acct = self.repo.get(Account, lb.account_id) if lb and lb.account_id else None
        on = f["date"] or self.today()
        if on > self.today():
            return [Reply("That date is in the future.")]
        note = ""
        if f["price"] is None and on == self.today() and not investments.refresh_one(self.repo, self.prices, h, self.today(), self.fx):
            if self.prices is not None and h.price_date:
                note = f" (I couldn't fetch a fresh price, so I used the last one from {fdate(h.price_date)})"
        h = self.repo.get(Holding, h.id)
        t = investments.record_buy(self.repo, self.now(), h, value=f["value"], mode=f["mode"], price=f["price"], account_id=acct.id if acct else "", on=on, rates=self.rates(on))
        return [self._buy_reply(t, h, acct, note)]

    def _buy_reply(self, t: Trade, h: Holding, acct, note: str = "") -> Reply:
        h = self.repo.get(Holding, h.id)
        cross = bool(acct) and acct.currency != t.currency
        src = (f", paid {fmt_money(t.account_amount, acct.currency)} from {acct.name}" if cross else f", paid from {acct.name}") if acct else ", no account set so no balance changed"
        head = (f"✅ Bought {t.units.normalize():f} {h.symbol}" + (f" ({h.platform})" if len(investments.holdings_matching(self.repo, h.symbol)) > 1 and h.platform else "") + f" for {fmt_money(t.amount, t.currency)}{src}. "
                f"You now hold {h.units.normalize():f} units (cost {fmt_money(h.cost_basis, h.currency)}).")
        est = ""
        btns = []
        if t.estimated:
            how = f"converted at today's rate ({t.currency} 1 = {acct.currency} {t.account_amount / t.amount:.4f}); " if cross else ""
            est = f"\nUnits are estimated at {fmt_money(t.price, t.currency)} each{note}; {how}if your broker shows different units, tap Adjust units."
            btns = [[Button("Adjust units", f"x:tradeunits:{t.id}")]]
        return Reply(head + est + "\nA purchase is a transfer into investments, not spending.", btns)

    def trade_units_text(self, p, text: str) -> list[Reply]:
        self.drop(p)
        try:
            units = Decimal(text.strip().replace(",", ""))
        except Exception:
            self.pend("trade_units", p.payload, awaiting_text=True)
            return [Reply("I need a number of units, for example 0.198732.")]
        t = investments.set_trade_units(self.repo, self.now(), p.payload["trade_id"], units)
        h = self.repo.get(Holding, t.holding_id)
        return [Reply(f"✅ Corrected: {t.units.normalize():f} {h.symbol}, price {fmt(t.price)} each. You now hold {h.units.normalize():f} units.")]

    # ------------------------------------------------------------------ /rewards, /bestcard
    def cmd_rewards(self, args: str) -> list[Reply]:
        toks = args.split()
        if toks and toks[0] == "confirm":
            if len(toks) < 2:
                return [Reply("Expected: " + T["reward_confirm"].expected + "\nExample: /rewards confirm " + T["reward_confirm"].example)]
            f = T["reward_confirm"].parse(args.split(None, 1)[1], self.today())
            card = next((c for c in self.repo.all(Card) if norm(f["card"]) in norm(c.bank + " " + c.name)), None)
            if not card:
                return [Reply("I couldn't find that card.")]
            prog = rewards.ensure_program(self.repo, card)
            diff = rewards.confirm_balance(self.repo, self.now(), prog.id, f["balance"], f["expiry"])
            return [Reply(f"✅ Balance confirmed at {f['balance']:,.0f}." + (f" Adjusted by {diff:+,.0f} from my estimate." if diff else "") + (f" Expires {fdate(f['expiry'])}." if f["expiry"] else ""))]
        if toks and toks[0] == "rule":
            from ..domain.models import CardRule
            from ..core.ids import new_id
            if len(toks) < 2:
                return [Reply("Expected: " + T["reward_rule"].expected + "\nExample: /rewards rule " + T["reward_rule"].example)]
            tail = args.split(None, 1)[1]
            if "," in tail:
                f = T["reward_rule"].parse(tail, self.today())
                ctext, cat, rate, cap, mn, fb, ch = f["card"], f["category"].lower(), f["rate"], f["cap"], f["min_spend"], f["fallback"], f["channel"] or ""
            else:                                              # older space form: card category rate [cap N] [min N] [fallback X] [channel X]
                kv = {toks[i].lower(): toks[i + 1] for i in range(4, len(toks) - 1, 2)}
                ctext, cat, rate = toks[1], toks[2].lower(), Decimal(toks[3])
                cap, mn, fb, ch = (D(kv["cap"]) if "cap" in kv else None), (D(kv["min"]) if "min" in kv else None), (Decimal(kv["fallback"]) if "fallback" in kv else None), kv.get("channel", "")
            card = next((c for c in self.repo.all(Card) if norm(ctext) in norm(c.bank + " " + c.name)), None)
            if not card:
                return [Reply("I couldn't find that card.")]
            self.repo.add(CardRule(id=new_id("cr"), card_id=card.id, category=cat, rate=Decimal(rate), last_verified=self.today(), cap=cap, min_spend=mn,
                                   channel=ch, fallback_rate=Decimal(fb) if fb is not None else Decimal("0.4")))
            return [Reply(f"✅ Saved the {cat} rule for {card.bank} {card.name}, verified {fdate(self.today())}. Banks change these often, so re-check it in 6 months.")]
        bals = self.repo.all(RewardBalance)
        if not bals:
            return [Reply("No rewards tracked yet.\nExpected: " + T["reward_confirm"].expected + "\nExample: /rewards confirm " + T["reward_confirm"].example)]
        b, today = self.badge(), self.today()
        lines = []
        for rb in bals:
            p = self.repo.get(RewardProgram, rb.program_id)
            tail = ""
            if rb.expires:
                days = (rb.expires - today).days
                tail = f", expires {fdate(rb.expires)} ({b.pre(ind.expiry_light(days))}{days} days)"
            lines.append(f"{p.name}: {rb.balance:,.0f} {p.kind.value} (about {fmt(rewards.value_of(p, rb.balance), 0)}){tail}")
        return [Reply("\n".join(lines))]

    def cmd_bestcard(self, args: str) -> list[Reply]:
        toks = args.split()
        if toks and toks[0] == "map":
            bits = [b.strip() for b in args.split(None, 1)[1].split(",")] if len(toks) > 1 and "," in args else toks[1:]
            if len(bits) != 2 or not all(bits):
                return [Reply("Expected: Keyword, Card category\nExample: /bestcard map Grab, online")]
            from ..domain.models import MerchantMap
            from ..core.ids import new_id
            self.repo.add(MerchantMap(id=new_id("mm"), keyword=bits[0].lower(), card_category=bits[1].lower()))
            return [Reply(f"✅ {bits[0]} now counts as {bits[1].lower()} for card rules.")]
        if "," in args:
            f = T["bestcard"].parse(args, self.today())
            merchant, amount = f["merchant"], f["amount"]
        else:
            m = re.match(r"^(.*?)\s*\$?(\d+(?:\.\d+)?)\s*$", args.strip())
            if not m or not m.group(1):
                return [Reply("Expected: " + T["bestcard"].expected + "\nExample: /bestcard " + T["bestcard"].example)]
            merchant, amount = m.group(1), D(m.group(2))
        cat, opts = bestcard.recommend(self.repo, merchant, amount, self.today())
        if not opts:
            return [Reply(f"None of your cards has a rule for {cat}. Add earn rules in /setup earn.")]
        lines = []
        for i, o in enumerate(opts, 1):
            lines.append(f"{i}) {o.card.bank} {o.card.name}: {o.reason} (about {fmt(o.value)} on this).")
        if any(o.stale for o in opts):
            lines.append("⚠️ Some earn rules were last verified over 6 months ago. Banks change them often, so re-check.")
        return [Reply("\n".join(lines))]

    # ------------------------------------------------------------------ extras
    def cmd_subs(self, args: str) -> list[Reply]:
        toks = args.split()
        if toks and toks[0] == "add":
            if len(toks) < 2:
                return [Reply("Expected: " + T["subs_add"].expected + "\nExample: /subs add " + T["subs_add"].example)]
            if "," in args:
                f = T["subs_add"].parse(args.split(None, 1)[1], self.today())
                name, amt, ren = f["name"], f["amount"], f["renewal"] or self.today().replace(day=min(self.today().day, 28))
            else:
                try:
                    amt = D(toks[-1])
                except ValueError:
                    return [Reply("Expected: " + T["subs_add"].expected + "\nExample: /subs add " + T["subs_add"].example)]
                name, ren = " ".join(toks[1:-1]), self.today().replace(day=min(self.today().day, 28))
            sub = subscriptions.add(self.repo, self.now(), name.title() if name.islower() else name, amt, ren)
            return [Reply(f"✅ Tracking {sub.name} at {fmt(amt)} a month, renews {fdate(sub.next_renewal)}. I'll remind you 3 days before each renewal.")]
        subs = self.repo.find(subscriptions.Subscription, status=ACTIVE)
        sug = subscriptions.detect(self.repo, self.today())
        if not subs and not sug:
            return [Reply("No subscriptions tracked.")]
        m, y = subscriptions.totals(self.repo)
        lines = [f"{s.name}: {fmt(s.amount)} {s.cycle}, renews {fdate(s.next_renewal)}" if s.next_renewal else f"{s.name}: {fmt(s.amount)} {s.cycle}" for s in sorted(subs, key=lambda s: s.next_renewal or date.max)]
        lines.append(f"Total {fmt(m)} a month, {fmt(y)} a year.")
        for name, amt in sug[:3]:
            lines.append(f"Looks like a subscription: {name} {fmt(amt)} repeating monthly. Track it? /subs add {name} {amt}")
        return [Reply("\n".join(lines))]

    def cmd_loans(self, args: str) -> list[Reply]:
        toks = args.split()
        if toks and toks[0] == "add":
            if len(toks) < 2:
                return [Reply("Expected: " + T["loan_add"].expected + "\nExample: /loans add " + T["loan_add"].example)]
            if "," in args:
                f = T["loan_add"].parse(args.split(None, 1)[1], self.today())
                lender, bal, rate, inst = f["lender"], f["balance"], f["rate"] / 100, f["instalment"]
            elif len(toks) >= 5:
                lender, bal, rate, inst = " ".join(toks[1:-3]).title(), D(toks[-3]), D(toks[-2].rstrip("%")) / 100, D(toks[-1])
            else:
                return [Reply("Expected: " + T["loan_add"].expected + "\nExample: /loans add " + T["loan_add"].example)]
            l = loans.add(self.repo, self.now(), lender=lender, original=bal, balance=bal, rate=rate, instalment=inst)
            return [Reply(f"✅ Added the {l.lender} loan: {fmt(l.balance, 0)} at {l.rate * 100:.1f}%, instalment {fmt(l.instalment)}. Interest counts as spending; principal is a transfer.")]
        ls = loans.active(self.repo)
        if not ls:
            return [Reply("No loans tracked.")]
        out = []
        for l in ls:
            base_ = loans.payoff(l, self.today())
            fast = loans.payoff(l, self.today(), Decimal("200"))
            t = f"{l.lender}: balance {fmt(l.balance, 0)} at {l.rate * 100:.1f}%, instalment {fmt(l.instalment)}."
            if base_:
                t += f" Payoff {base_.payoff:%b %Y}, interest {fmt(base_.total_interest, 0)}."
            if fast and base_:
                t += f" Paying {fmt(Decimal('200'), 0)} more a month: payoff {fast.payoff:%b %Y}, saves {fmt(base_.total_interest - fast.total_interest, 0)} interest."
            out.append(t)
        return [Reply("\n".join(out))]

    def cmd_yearplan(self, args: str) -> list[Reply]:
        toks = args.split()
        if toks and toks[0] == "add":
            if len(toks) < 2:
                return [Reply("Expected: " + T["yearplan_add"].expected + "\nExample: /yearplan add " + T["yearplan_add"].example)]
            if "," in args:
                f = T["yearplan_add"].parse(args.split(None, 1)[1], self.today())
                name, amount, month = f["name"], f["amount"], f["month"]
            else:
                month = MONTHS.get(toks[-1].lower()[:3]) or (int(toks[-1]) if toks[-1].isdigit() else 0)
                if len(toks) < 4 or not 1 <= month <= 12:
                    return [Reply("Expected: " + T["yearplan_add"].expected + "\nExample: /yearplan add " + T["yearplan_add"].example)]
                name, amount = " ".join(toks[1:-2]).title(), D(toks[-2])
            it = annual.add(self.repo, name, amount, month)
            return [Reply(f"✅ {it.name} {fmt(it.amount, 0)} planned for {calendar_month(month)}. Set aside {fmt(annual.monthly_set_aside(it), 0)} a month (virtual; your Monthly budget is untouched).")]
        t = self.today()
        idx, exps = NetIndex(self.repo), active_expenses(self.repo)
        ys, ye = budgets.year_bounds(t.year)
        f = annual.forecast(self.repo, t.year, budgets.spent(idx, exps, ys, ye, bucket=budgets.Bucket.YEARLY))
        lines = [f"{calendar_month(it.month)}: {it.name} {fmt(it.amount, 0)} (set aside {fmt(annual.monthly_set_aside(it), 0)} a month)" for it in f["calendar"]]
        lines.append(f"Known yearly costs {fmt(f['known'], 0)}, spent so far {fmt(f['spent'], 0)}, left unplanned {fmt(f['unplanned'], 0)} of {fmt(f['limit'], 0)}.")
        return [Reply("\n".join(lines))]

    def cmd_fees(self, args: str) -> list[Reply]:
        t = self.today()
        fees = [e for e in active_expenses(self.repo) if "Fees" in e.tags and e.spend_date.year == t.year]
        total = sum((e.amount for e in fees), ZERO)
        annual_fees = sum((c.annual_fee for c in self.repo.all(Card) if c.status == ACTIVE), ZERO)
        return [Reply(f"Fees this year: {fmt(total)} tagged, plus annual card fees {fmt(annual_fees)}.\n" + "\n".join(f"{fdate(e.spend_date)} {e.description} {fmt(e.amount)}" for e in fees[-8:]))]


def calendar_month(m: int) -> str:
    import calendar
    return calendar.month_abbr[m]
