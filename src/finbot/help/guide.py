from reportlab.platypus import SimpleDocTemplate, Spacer, PageBreak, KeepTogether, Paragraph, Table, TableStyle
import io
from datetime import date

from ..reports.pdf_common import *  # noqa: F401,F403
from ..reports.pdf_common import (CW, MARGIN, A4, F_BOLD, F_REG, GREEN, AMBER, RED, TEAL, base, cell, cellb, colors, h1, h2, make_footer, mm, note, small, table, title_block, ParagraphStyle)
from .registry import COMMANDS, live_commands
from ..releases import COMING_LATER
from ..templates import GROUPS, T

VERSION = "Guide for build v2"

G = '<font color="#2E7D32">&#9679;</font>'
Y = '<font color="#F2A900">&#9679;</font>'
R = '<font color="#C62828">&#9679;</font>'


def fmt(t):
    t = t.replace(":g:", G).replace(":y:", Y).replace(":r:", R)
    t = t.replace(":ok:", '<font color="#2E7D32">&#10004;</font>').replace(":w:", '<font color="#F2A900">&#9888;</font>')
    t = t.replace(":new:", '<font color="#0F4C5C">+</font>').replace(":x:", '<font color="#C62828">&#10008;</font>')
    t = t.replace("&", "&amp;").replace("&amp;#", "&#").replace("&amp;amp;", "&amp;")
    t = t.replace("<", "&lt;").replace(">", "&gt;")
    # restore markup we inserted
    for a, b in [("&lt;font color=", "<font color="), ("&lt;/font&gt;", "</font>")]:
        t = t.replace(a, b)
    t = t.replace('"&gt;&#9679;', '">&#9679;').replace('"&gt;&#10004;', '">&#10004;').replace('"&gt;&#9888;', '">&#9888;').replace('"&gt;&#10008;', '">&#10008;').replace('"&gt;+', '">+')
    import re
    t = re.sub(r"\[([^\]\n]{1,28})\]", r'<font color="#0F4C5C"><b>[\1]</b></font>', t)
    return t.replace("\n", "<br/>")


chat_you = ParagraphStyle("cy", parent=base, fontSize=8, leading=10.6)
chat_bot = ParagraphStyle("cb", parent=base, fontSize=8, leading=10.6)
tag_style = ParagraphStyle("tg", parent=base, fontSize=7.5, leading=9, textColor=colors.white, fontName=F_BOLD)
BADGE = {"Happy": GREEN, "Unhappy": RED, "Edge": AMBER, "Tip": TEAL}


def flow(fid, title, kind, lines, note_text=None):
    rows = []
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    head = Table([[Paragraph(f'<b>{fid}</b>  {title}', ParagraphStyle("fh", parent=base, fontName=F_BOLD, fontSize=8.6, textColor=TEAL)),
                   Paragraph(kind.upper(), tag_style)]], colWidths=[CW - 24 * mm, 20 * mm])
    head.setStyle(TableStyle([("BACKGROUND", (1, 0), (1, 0), BADGE[kind]), ("ALIGN", (1, 0), (1, 0), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (0, 0), 0)]))
    for i, (who, text) in enumerate(lines):
        if who == "You":
            rows.append([Paragraph("<b>You</b>", chat_you), Paragraph(fmt(text), chat_you)])
            st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#E8F1FA")))
        elif who == "Bot":
            rows.append([Paragraph("<b>Bot</b>", chat_bot), Paragraph(fmt(text), chat_bot)])
            st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F3F4F5")))
        else:
            rows.append([Paragraph("<i>note</i>", small), Paragraph(fmt(text), small)])
    t = Table(rows, colWidths=[11 * mm, CW - 11 * mm])
    t.setStyle(TableStyle(st + [("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.white)]))
    parts = [head, t]
    if note_text:
        parts.append(Paragraph(note_text, small))
    parts.append(Spacer(1, 8))
    return KeepTogether(parts)




def build_guide(today: date | None = None) -> bytes:
    """Build the help PDF. Holds no personal data: every example is sample data."""
    TODAY = (today or date.today()).strftime("%a %-d %b %Y")
    story = []
    # ---------------- cover
    story.append(title_block("Finance Bot Help Guide", f"{VERSION}  |  Generated {TODAY}  |  All amounts and names are sample data"))
    story.append(Spacer(1, 10))
    story.append(Paragraph("What this guide is", h2))
    story.append(Paragraph("Everything the bot can do, with a short chat for each flow, showing the happy path and what happens when something goes wrong. "
                           "It holds no personal data: every figure and name below is sample data. Send <b>/help</b> in your group to get the link again, "
                           "or <b>/help add</b> (any command name) for a quick reminder inside the chat.", base))
    story.append(Paragraph("How to read the examples", h2))
    rows = [["You", "A message you send in the private group."], ["Bot", "The bot's reply."], ["[Button]", "A button you tap."],
            ["Happy / Unhappy / Edge", "The normal path, what happens when input is wrong or something fails, and unusual-but-valid situations."],
            [G + " " + Y + " " + R, "Traffic lights. In Telegram they appear as green, yellow and red circles. The number or percentage is always written too."]]
    t = table([[Paragraph(fmt(a) if a in ("You", "Bot", "[Button]") else a, cellb), Paragraph(b, cell)] for a, b in rows], [42 * mm, CW - 42 * mm], header=False, zebra=True)
    story.append(t)
    story.append(Paragraph("Traffic light rules", h2))
    rows = [["Item", "Green", "Yellow", "Red"],
            ["Budget used (category, Monthly total)", "under 80%", "80% to 99%", "100% or more"],
            ["Yearly pace", "under pace", "within 10% of pace", "more than 10% ahead"],
            ["Savings rate (monthly report)", "30% or more", "15% to 29%", "under 15%"],
            ["Bill reminder", "paid", "due in 1 to 3 days", "due today or overdue"],
            ["Money owed to you (days outstanding)", "under 7", "7 to 14", "over 14"],
            ["Voucher, rewards or warranty expiry", "over 60 days", "31 to 60 days", "30 days or less"],
            ["Reconciliation", "balanced", "none", "gap"]]
    story.append(table([[Paragraph(c, cell) for c in r] for r in rows], [62 * mm, 36 * mm, 40 * mm, CW - 138 * mm], font=7.8))
    story.append(Paragraph("Thresholds can be changed in /settings indicators, which can also switch them off. Indicators never appear on security or error messages.", note))

    story.append(Paragraph("Quick start", h2))
    for i, t_ in enumerate([
        "Create a private group with only you and the bot. Make the bot an admin with permission to delete messages, and turn privacy mode off in BotFather.",
        "Send /start. The setup wizard (15 short steps) asks for the basics, a PIN of 6 or more digits, the access check, categories and budgets, accounts with their balances, credit cards (with the account you pay the bill from), income, bills, people, places, insurance, vouchers and investments. Each step shows a copy-paste form; you can paste several lines at once, and Skip anything.",
        "Log your first entry by typing it, for example: chicken rice 5.50 paylah.",
        "Check /budget to see what is left in each category, and /owed to see what friends owe you.",
        "On the 1st of the month at 9:00 am you get your report. Tap Start monthly review to tidy up and confirm your balances.",
    ], start=1):
        story.append(Paragraph(f"<b>{i}.</b>&nbsp; {t_}", base))
        story.append(Spacer(1, 2))
    story.append(PageBreak())

    # ---------------- command reference
    story.append(Paragraph("1. Commands", h1))
    story.append(Paragraph("Live now", h2))
    live = [[u, w, e, r] for _, u, w, e, r in live_commands()]
    story.append(table([["Command", "What it does", "Example", "From"]] + [[Paragraph(c, cellb), Paragraph(w, cell), Paragraph(e, cell), r] for c, w, e, r in live],
                       [46 * mm, 64 * mm, 54 * mm, 14 * mm], font=7.4))
    story.append(Paragraph("Inputs are comma-separated and dates are dd mmm yy (31 Dec 26). Quick text still works for entries: chicken rice 5.50 paylah. Section 3 has a copy-paste form for every input; /templates in the chat shows the same list.", note))
    story.append(PageBreak())

    # ---------------- flows
    story.append(Paragraph("2. Example flows", h1))
    story.append(Paragraph("2.1 Logging an expense", h2))
    story.append(flow("L1", "Type it in plain words", "Happy", [
        ("You", "chicken rice 5.50 paylah"),
        ("Bot", ":ok: Saved: S$5.50, Food, PayLah, Alone, today.\n:g: Monthly budget left: S$1,240 of S$2,000. :g: Food left: S$310 of S$600.\n[Edit] [Delete] [Move to Yearly]")]))
    story.append(flow("L2", "With people and a place", "Happy", [
        ("You", "grab 12 cc with bob orchard"),
        ("Bot", ":ok: Saved: S$12.00, Transport, DBS Card, with Bob, Orchard, today.\n:g: Monthly budget left: S$1,228 of S$2,000. :y: Transport left: S$188 of S$200 (94% used).")]))
    story.append(flow("L3", "Guided entry", "Happy", [
        ("You", "/add"), ("Bot", "How much?"), ("You", "24.80"),
        ("Bot", "Category? [Food] [Groceries] [Transport] [Shopping] [More]"), ("You", "(taps Groceries)"),
        ("Bot", "Which account? [Cash] [PayLah] [PayNow] [DBS Card]"), ("You", "(taps PayNow)"),
        ("Bot", "With whom? [Alone] [Bob] [Alice] [Mum]. Tap names, or type names to add new people."), ("You", "(taps Alone)"),
        ("Bot", "Location? [Orchard] [Tampines] [Skip]. Tap one, or type a new place."), ("You", "Harbourfront"),
        ("Bot", ":ok: Saved: S$24.80, Groceries, PayNow, Alone, today.\n:new: Saved place Harbourfront.")],
        "Typing a new place, friend, account or category instead of tapping a button simply creates it. /cancel drops a question; open questions expire after 15 minutes."))
    story.append(flow("L5", "New names while logging (no Add buttons)", "Happy", [
        ("You", "bubble tea 6.20 paylah"), ("Bot", 'Which category is "bubble tea"? Tap one, or type a name to add a new category. [Food] [Groceries] ...'),
        ("You", "Drinks"), ("Bot", ":ok: Saved: S$6.20, Drinks, PayLah, Alone, today.\n:new: Added category Drinks (Monthly, no limit; set one with /budget set Drinks, 100). Next time bubble tea goes straight to Drinks."),
        ("You", "dinner 45 cash with sam at harbourfront"), ("Bot", ":ok: Saved ... :new: Added Sam as a friend (change with /people set Sam, Family); Saved place Harbourfront."),
        ("You", "lunch 8 grabpay"), ("Bot", '"grabpay" isn\'t one of your accounts. Tap one, or type a name to add a new account.'), ("You", "GrabPay"),
        ("Bot", ":ok: Saved: S$8.00 ... :new: Added account Grabpay (e-wallet)."),
        ("You", "dinner 12 cash with bbo"), ("Bot", "I don't know a person called Bbo. Did you mean Bob? [Bob] [New: Bbo]. Tap it, or type a different name to add a new one.")],
        "Also accepted: Description, Amount, Account, Category, With, Place, Date  e.g. Dinner, 120, DBS Card, Food, Bob Alice, Orchard, 17 Oct 26."))
    story.append(flow("L4", "Count it as Yearly instead of Monthly", "Happy", [
        ("You", "laptop bag 89 cc"),
        ("Bot", "Shopping S$89.00 on DBS Card. Count this toward Monthly or Yearly? [Monthly] [Yearly]"), ("You", "(taps Yearly)"),
        ("Bot", ":ok: Saved. :g: Yearly bucket left: S$11,911 of S$12,000 (pace: on track).")]))
    story.append(flow("L5", "Edit and undo", "Happy", [
        ("You", "(taps Edit under an entry)"), ("Bot", "What do you want to change? [Amount] [Category] [Account] [With] [Location] [Date]"),
        ("You", "(taps Account, then PayLah)"), ("Bot", ":ok: Updated: S$12.00, Transport, PayLah."),
        ("You", "/undo"), ("Bot", ":ok: Removed your last entry: S$24.80, Groceries. [Restore]")]))
    story.append(flow("L6", "You forgot the amount", "Unhappy", [
        ("You", "chicken rice paylah"), ("Bot", "Sorry, cannot catch the amount. How much was it?"), ("You", "5.5"), ("Bot", ":ok: Saved: S$5.50, Food, PayLah.")]))
    story.append(flow("L7", "An account the bot does not know", "Unhappy", [
        ("You", "lunch 8 grabpay"),
        ("Bot", "I don't know an account called \"grabpay\". [Cash] [PayLah] [PayNow] [DBS Card] [Add GrabPay]")]))
    story.append(flow("L8", "A new word, then remembered", "Unhappy", [
        ("You", "bubble tea 6.20 paylah"), ("Bot", "Which category is \"bubble tea\"? [Food] [Groceries] [Transport] [Shopping] [More]"),
        ("You", "(taps Food)"), ("Bot", ":ok: Saved. I'll file \"bubble tea\" under Food from now on.")]))
    story.append(flow("L9", "Two amounts, a bad amount, a possible duplicate", "Unhappy", [
        ("You", "dinner 45 55 cc"), ("Bot", "I see two amounts (45 and 55). Which one is the total? [S$45] [S$55] [Cancel]"),
        ("You", "lunch -5 cash"), ("Bot", "The amount must be more than 0. Try again, for example: lunch 5 cash"),
        ("You", "chicken rice 5.50 paylah  (90 seconds after the same entry)"),
        ("Bot", ":w: This looks the same as an entry from 90 seconds ago. Save anyway? [Save] [Skip]")]))
    story.append(flow("L10", "A large amount and a failed save", "Edge", [
        ("You", "laptop 25000 cc"), ("Bot", ":w: That is above S$5,000. Please confirm: S$25,000.00 on DBS Card. [Confirm] [Fix amount]"),
        ("You", "lunch 8 cash  (the Sheet is briefly unavailable)"),
        ("Bot", "Got it. I couldn't save just now, so I've queued it and will retry.\n(minutes later) :ok: Saved: S$8.00, Food, Cash. It was queued.")]))

    story.append(Paragraph("2.2 Backdating", h2))
    story.append(flow("B1", "Yesterday, two days ago, a date", "Happy", [
        ("You", "y chicken rice 5.50 paylah"), ("Bot", ":ok: Saved, spent Sat 17 Oct 26 (entered today)."),
        ("You", "-2d grab 12 cc"), ("Bot", ":ok: Saved, spent Fri 16 Oct 26."),
        ("You", "12 oct dinner 45 cc"), ("Bot", ":ok: Saved, spent Mon 12 Oct 26.")]))
    story.append(flow("B2", "Into a month that was already reported", "Edge", [
        ("You", "28 sep dinner 40 cc"),
        ("Bot", ":ok: Saved, spent Mon 28 Sep 26.\nThe September report was sent on 1 Oct. [Regenerate report] [Leave as is]")]))
    story.append(flow("B3", "A future or impossible date", "Unhappy", [
        ("You", "25 dec lunch 6 cash"), ("Bot", "25 Dec 26 is in the future. Did you mean 25 Dec 25? Tap it, or type another date (dd mmm yy). [25 Dec 25] [Cancel]"),
        ("You", "31 feb lunch 6 cash"), ("Bot", "I couldn't read \"31 feb\" as a date. Try y, -2d, or 12 oct.")]))

    story.append(Paragraph("2.3 Income", h2))
    story.append(flow("I1", "Log income and confirm salary day", "Happy", [
        ("You", "/income Salary, 3500, DBS Bank"), ("Bot", ":ok: Saved income: S$3,500.00, Salary, into DBS Bank."),
        ("Bot", "(25 Oct, 9:00) Salary S$3,500 is expected today into DBS Bank. [Confirm] [Different amount] [Skip]")]))
    story.append(flow("I2", "Payslip numbers do not add up", "Unhappy", [
        ("You", "/income Salary, 4500, DBS Bank, 5200, 1000"),
        ("Bot", ":w: Gross minus deductions is S$4,200, but you entered S$4,500 received. Which is right? [Received S$4,500] [Received S$4,200] [Edit]")]))

    story.append(Paragraph("2.4 Budgets and traffic lights", h2))
    story.append(flow("U1", "Warning at 80%, then over the limit", "Happy", [
        ("You", "dinner 70 cc"),
        ("Bot", ":ok: Saved: S$70.00, Food, DBS Card.\n:g: Monthly budget left: S$1,170 of S$2,000. :y: Food left: S$120 of S$600 (80% used). Eh, slow down a bit."),
        ("You", "dinner 130 cc"),
        ("Bot", ":ok: Saved: S$130.00, Food, DBS Card.\n:r: Food: S$610 of S$600. Aiyo, over by S$10 leh. Stop whack so much food lah."),
        ("You", "coffee 5 cash"), ("Bot", ":ok: Saved. :r: Food: still over by S$15.")],
        "Exempt categories (default: Bills, Fixed, Insurance), claimable items and trip spend within its limit are never scolded."))
    story.append(flow("U2", "Change a limit", "Happy", [
        ("You", "/budget set Food, 650"), ("Bot", ":ok: Food monthly limit is now S$650. Total Monthly limit unchanged at S$2,000."),
        ("You", "/budget set Shopping, 1500"), ("Bot", ":w: Category limits now add up to S$2,950, above your total Monthly limit of S$2,000. Keep it? [Keep] [Cancel]"),
        ("You", "/budget set Food, abc"), ("Bot", "Amount must be a number, for example 18200.50.\nExpected: Category (or Total, Yearly), Amount\nExample: Food, 650")]))

    story.append(Paragraph("2.5 People, splits and money owed", h2))
    story.append(flow("S1", "Split a dinner equally", "Happy", [
        ("You", "dinner 120 cc split bob alice"),
        ("Bot", ":ok: Saved: Dinner S$120.00 on DBS Card, Food, today. Split equally (3): your share S$40.00.\n:g: Bob owes S$40.00. :g: Alice owes S$40.00.\n:g: Monthly budget left: S$1,120 of S$2,000 (full amount counts until repaid).")]))
    story.append(flow("S2", "Custom amounts and treats", "Happy", [
        ("You", "dinner 120 cc bob 30 alice 40"), ("Bot", ":ok: Saved: S$120.00. Bob owes S$30, Alice owes S$40, your share S$50."),
        ("You", "dinner 120 cc treat bob alice"), ("Bot", ":ok: Saved, tagged Treating. No one owes you.")]))
    story.append(flow("S3", "See what is owed and record a repayment", "Happy", [
        ("You", "/owed"), ("Bot", ":y: Bob S$70.00 (oldest 12 days)  :y: Alice S$40.00 (oldest 12 days)\nTotal owed to you: S$110.00"),
        ("You", "/settle Bob, 40, PayNow"), ("Bot", ":ok: Recorded S$40.00 from Bob into PayNow (applied to the oldest debt). Bob still owes S$30.00.")]))
    story.append(flow("S4", "A name the bot does not know", "Unhappy", [
        ("You", "dinner 90 cc with sam"),
        ("Bot", ":ok: Saved: S$90.00, Food, DBS Card, Sam, today.\n:new: Added Sam as a friend (change with /people set Sam, Family).")]))
    story.append(flow("S5", "Shares that do not add up, overpayment, rounding", "Unhappy", [
        ("You", "dinner 120 cc bob 80 alice 60"), ("Bot", "Bob S$80 + Alice S$60 is S$140, more than the S$120 total. Fix the amounts? [Edit] [Cancel]"),
        ("You", "/settle Bob, 100, PayNow  (Bob owes S$40)"), ("Bot", ":w: Bob only owes S$40.00. Record S$40 as repayment and S$60 as a credit you owe him? [Yes] [Change amount]"),
        ("You", "taxi 100 cc split bob alice"), ("Bot", ":ok: Saved. Bob owes S$33.33, Alice owes S$33.33, your share S$33.34.")]))
    story.append(flow("S6", "Write off a debt, or a late repayment", "Edge", [
        ("You", "(taps Write off on Bob's S$30)"), ("Bot", "Write off S$30.00 as personal spending in October? [Confirm] [Cancel]"),
        ("You", "/settle Bob, 40, PayNow  (in November, for an October dinner)"),
        ("Bot", ":ok: Recorded S$40.00 from Bob. Applied to October, the month of the dinner. November's budget is unchanged.")]))
    story.append(flow("P1", "Who you spend time with", "Happy", [
        ("You", "/with bob"),
        ("Bot", "Bob (friend)\nThis month: S$140.00, 3 outings, S$46.67 each.\nThis year: S$3,420.00, 38 outings, S$90.00 each.\nTop places: Orchard, Tampines. :y: Owes you S$30.00 (14 days)."),
        ("You", "/with"), ("Bot", "This year: 1 Bob S$3,420 | 2 Alice S$2,860 | 3 Mum S$2,310 | 4 Dad S$1,740 | 5 Chloe S$1,380")],
        "Spent with counts your own share of every entry the person is on (not what you paid for them), so person totals overlap and can add up to more than the group total."))
    story.append(flow("P2", "Rename, merge and unnamed groups", "Edge", [
        ("You", "/people merge Bobby, Bob"), ("Bot", "Merge Bobby into Bob? Balances combine (Bob S$30 + Bobby S$20 = S$50). [Merge] [Cancel]"),
        ("You", "lunch 12 cash with friends"), ("Bot", ":ok: Saved under Other friends. Want to name them? [Name them] [Not now]")]))

    story.append(Paragraph("2.6 Bills and reminders", h2))
    story.append(flow("R1", "Reminder, then Paid", "Happy", [
        ("Bot", ":y: Reminder: DBS Card bill is due Thu 22 Oct 26 (in 3 days). Last amount: S$842.10. [Paid] [Snooze] [Skip]"),
        ("You", "(taps Paid)"), ("Bot", "How much did you pay? [S$842.10] [Type amount]"), ("You", "912.40"),
        ("Bot", ":ok: Logged: DBS Card payment S$912.40 from DBS Bank (a transfer, not an expense).")]))
    story.append(flow("R2", "Bad amount or double tap", "Unhappy", [
        ("Bot", "How much did you pay?"), ("You", "around 40"), ("Bot", "I need a number, for example 40.00."),
        ("You", "(taps Paid twice)"), ("Bot", "Already logged. [Undo]")]))

    story.append(Paragraph("2.7 Reports, calendar and the monthly review", h2))
    story.append(flow("M1", "Monthly report message", "Happy", [
        ("Bot", ":ok: October report is here. Net worth S$85,853 :g: up S$1,643.\nIncome S$3,620 | Net spend S$3,052 | Saved S$568 (:y: savings rate 16%)\n:y: Monthly budget: S$1,812 of S$2,000 (91%). :y: Food S$590 of S$600.\n:g: Yearly bucket: S$6,970 of S$12,000 (under pace).\nMost time with: Bob (S$140, 3 outings).\nWaiting on you: :r: Alice S$40 (20 days), :y: Bob S$30 (14 days) | claim S$25\n[Open PDF] [Start monthly review]")]))
    story.append(flow("M2", "Calendar and one day", "Happy", [
        ("You", "/calendar Oct 26"), ("Bot", "(a colour image: each day shaded by net spend, B = bill due, L = expense of S$100 or more) October 2026: heaviest days 5 (S$661), 11 (S$125). The monthly report attaches the same image."),
        ("You", "/day 11"), ("Bot", "Sat 11 Oct: Dinner with Bob and Alice S$120 (net S$80), ...")]))
    story.append(flow("M3", "Report problems", "Unhappy", [
        ("Bot", "October report (summary). The PDF didn't generate. I'll retry in 5 minutes. [Retry now]"),
        ("Bot", "(5 minutes later) Here is the October PDF. (file)"),
        ("You", "/report soon"), ("Bot", "I couldn't read \"soon\" as a month.\nExpected: mmm yy\nExample: Oct 26")]))
    story.append(flow("M4", "Monthly review", "Happy", [
        ("Bot", "Monthly review. About 5 minutes. [Start] [Later]"), ("You", "(taps Start)"),
        ("Bot", "1/11 Missing entries: no entries on 3, 4 and 20 Oct. [Add expense] [Nothing those days] [Skip]"),
        ("You", "(taps Nothing those days)"), ("Bot", "2/11 Report highlights ...  (steps with nothing to do are skipped)"),
        ("Bot", "11/11 Done. 2 entries added, Bob's S$30 written off, 1 gap of S$3.20 written off. Next review: 1 Dec.")]))

    story.append(Paragraph("2.8 Net worth and balances", h2))
    story.append(flow("N1", "Monthly snapshot reconciles", "Happy", [
        ("You", "/networth"), ("Bot", ":w: This needs your PIN. Send it now. I will delete your message right away."),
        ("You", "482913  (the bot deletes this message)"),
        ("Bot", ":ok: Unlocked for 15 minutes. Net worth S$85,853 :g: up S$1,643. Fixed S$31,813 | Variable S$54,040")]))
    story.append(flow("N2", "A gap, then fixed", "Unhappy", [
        ("Bot", ":r: Fixed assets: expected S$31,450, you entered S$31,412.60. Gap: -S$37.40.\nBiggest movers: Cash -S$30.00, PayLah -S$7.40.\n[Add an expense] [Add income] [Add a forgotten transfer] [Leave it]"),
        ("You", "(adds: coffee beans 30 cash, then: top up 7.40 paylah)"), ("Bot", ":ok: Gap is S$0.00. Reconciled."),
        ("Bot", "(if S$3.20 remained) Write it off as an unexplained adjustment? [Write off] [Keep looking]")]))
    story.append(flow("N3", "Moving money is not spending", "Edge", [
        ("You", "/transfer 200, DBS Bank, Cash"), ("Bot", ":ok: Transferred S$200 from DBS Bank to Cash. Fixed assets unchanged. Cash balance S$440.")]))

    story.append(Paragraph("2.9 Cards, insurance, claims and refunds", h2))
    story.append(flow("C1", "Card summary and a statement mismatch", "Happy", [
        ("You", "/cards"), ("Bot", "DBS Card (cycle 15 Oct to 14 Nov): spent S$612.30. Statement 15 Nov, due 22 Nov. Utilisation 18% of S$5,000."),
        ("You", "/cards statement DBS Altitude, 1042.10"), ("Bot", ":w: You logged S$842.10 for this cycle. Statement says S$1,042.10. Missing S$200.00. [Add an expense] [Add as unexplained] [Ignore]")]))
    story.append(flow("C2", "Insurance summary and coverage", "Happy", [
        ("You", "/insurance"), ("Bot", ":w: This needs your PIN."), ("You", "482913  (deleted)"),
        ("Bot", ":ok: Annual premiums S$4,020 (S$335 a month). Of that, S$540 a year comes from CPF.\nNext due: :y: Prudential Life S$900 on 12 Nov 26 (in 3 days)."),
        ("You", "/coverage prudential"), ("Bot", "Prudential Life: sum assured S$250,000, critical illness rider S$100,000 (from your notes).")]))
    story.append(flow("X1", "A claim from start to finish", "Happy", [
        ("You", "taxi 25 cc #claim acme"), ("Bot", ":ok: Saved. Claim: Acme, Unclaimed."),
        ("You", "/claim paid Acme, 25, DBS Bank"), ("Bot", ":ok: Reimbursement S$25.00 recorded into DBS Bank, linked to the taxi. October net spend down S$25.")]))
    story.append(flow("X2", "Claim problems", "Unhappy", [
        ("You", "/claim paid Acme, 40, DBS Bank  (claim was S$25)"), ("Bot", ":w: The open claim is only S$25.00. Record S$25 and treat S$15 as other money? [Yes] [Change amount]"),
        ("You", "(taps Rejected on a claim)"), ("Bot", "Treat the S$25.00 as your own spending in October? [Confirm] [Cancel]")]))
    story.append(flow("X3", "Refund and delete", "Edge", [
        ("You", "(taps Refund on Shirt S$60, then Full)"), ("Bot", ":ok: Refunded S$60.00 to DBS Card, applied to October."),
        ("You", "(deletes a dinner Bob already part-repaid)"),
        ("Bot", ":w: This dinner has a receivable from Bob and a S$40.00 repayment. Deleting it removes the receivable and keeps S$40.00 as a credit you owe Bob. [Delete] [Cancel]")]))

    story.append(flow("C4", "Paying a credit card bill: a transfer, never spending", "Happy", [
        ("You", "Phone, bills, $38 DBS Altitude"), ("Bot", ":ok: Saved lah. S$38.00, Bills, DBS Altitude, Alone, today."),
        ("Bot", "(19 Oct) Reminder ah: DBS Altitude bill is due Thu 22 Oct 26 (in 3 days). Paying a card is recorded as a transfer, never spending. [Paid] [Snooze] [Skip]"),
        ("You", "(taps Paid)"), ("Bot", "How much did you pay to the card? Reply with the amount. This is a transfer, not spending. [Pay what you owe (S$907.00)]"),
        ("You", "(taps Pay what you owe)"), ("Bot", ":ok: Logged: DBS Altitude bill payment S$907.00 (a transfer, not an expense).")],
        "The purchases on the card were already counted as spending when you logged them, so paying the statement only moves money from your bank to the card: your owed balance goes down, your spending does not change. The Credit cards step creates this reminder for you (pay-from account optional; I ask which account when you tap Paid). In the Bills step, a bill named after a card is treated the same way, and a phone bill paid BY the card is an ordinary bill. You can also record it yourself: /transfer 907, DBS Bank, DBS Altitude."))
    story.append(flow("C3", "Premiums paid from CPF (MediSave, CPF OA/SA)", "Happy", [
        ("You", "/insurance add MediShield Life, Basic, Hospital, 540, yearly, 05 Jan 27, MediSave"),
        ("Bot", ":ok: MediShield Life Basic saved: S$540.00 yearly, next due 05 Jan 27, from MediSave S$540.00."),
        ("You", "/insurance add Shield, Plan A, Hospital, 1200, yearly, 05 Jan 27, DBS Bank, 300"),
        ("Bot", ":ok: Shield Plan A saved: S$1,200.00 yearly, next due 05 Jan 27, from MediSave S$300.00. (S$900 is paid from DBS Bank)"),
        ("Bot", "(2 Jan 27) Reminder ah: MediShield Life Basic (S$540.00) comes out of MediSave on Tue 05 Jan 27 (in 3 days). Nothing to pay; it isn't counted as spending. [Noted] [Snooze]"),
        ("Bot", "(2 Jan 27) :y: Reminder ah: Shield Plan A is due Tue 05 Jan 27 (in 3 days). Another S$300.00 comes out of CPF. [Paid] [Snooze] [Skip]"),
        ("You", "(taps Noted)"), ("Bot", ":ok: Noted. S$540.00 for MediShield Life Basic comes out of MediSave, so it is not counted in your spending.")],
        "CPF balances are not tracked. A CPF-paid premium is a reminder and part of your premium totals, never spending, so it can't cause a reconciliation gap. A part-CPF premium records only the cash part as an expense."))

    story.append(Paragraph("2.9b One entry paid from several places", h2))
    story.append(flow("P1", "A voucher plus an e-wallet in one entry", "Happy", [
        ("You", "Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH"),
        ("Bot", ":ok: Saved lah. S$6.80, Food, 2026 CDC S$5.00 + PayLah S$1.80, Alone, today.\n2026 CDC left: S$87.00\n:g: Monthly budget left: ..."),
        ("You", "Dinner, food, $60 DBS Card, with Bob Alice, split, at Orchard, 17 Oct 26"),
        ("Bot", ":ok: Saved ... spent Sat 17 Oct 26. Split equally (3): your share S$20.00. Bob owes S$20.00. Alice owes S$20.00.")],
        "Form: Description, Category, Payment, Payment... then, in any order, with Names, at Place, split or treat, #claim Name, a date. Each payment is an amount then an account or voucher name. Write 1200, not 1,200."))
    story.append(flow("P2", "Entry problems", "Unhappy", [
        ("You", "Laptop, shopping, $1,200 DBS Card"), ("Bot", "\"$1,200\" looks like an amount with a thousands comma. Write 1200, not 1,200.\nExpected: Description, Category, Payment, Payment..., with Names, at Place, split, date\nExample: Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH"),
        ("You", "Kopi, food, $2 GrabPay"), ("Bot", "\"GrabPay\" (S$2.00) isn't one of your accounts or vouchers. Tap an account, or type a name to add a new account. [Cash] [PayLah] ..."), ("You", "GrabPay"),
        ("Bot", ":ok: Saved ... (GrabPay is created as an e-wallet)"),
        ("You", "Kopi, food, $5 Old CDC  (expired 10 Oct 26)"), ("Bot", "Old CDC expired on 10 Oct 26, so it can't be used for 5.00. Pay with another account."),
        ("You", "(a question is open) then you type a whole new entry"), ("Bot", "Dropped the open question and logged this as a new entry.")]))
    story.append(Paragraph("2.9c Linked top-up (PayLah from DBS Bank)", h2))
    story.append(flow("U1", "Spending from an empty PayLah", "Happy", [
        ("You", "/topup PayLah, DBS Bank, 50"), ("Bot", ":ok: PayLah now tops up from DBS Bank in steps of S$50.00 whenever spending would take it below zero. A top-up is a transfer, not spending."),
        ("You", "Kopi, food, $1.80 PAYLAH"), ("Bot", ":ok: Saved lah. S$1.80, Food, PayLah, Alone, today.\nTopped up PayLah S$50.00 from DBS Bank (it had S$0.00)."),
        ("You", "Teh, food, $3 PAYLAH"), ("Bot", ":ok: Saved ... (PayLah had enough, so no top-up)"),
        ("You", "/undo  (the first entry)"), ("Bot", ":ok: Removed your last entry. Its top-up goes with it.")],
        "The top-up is the shortfall rounded up to the step (S$120 needed with a S$50 step tops up S$150); leave the amount blank for the exact shortfall. In setup: PayLah, ewallet, 85, DBS Bank, 50. /topup off PayLah removes it. It trusts the balance I track, so keep /snapshot up to date."))

    story.append(Paragraph("2.10 Vouchers, big purchases and receipts", h2))
    story.append(flow("V1", "Add a voucher and spend part of it", "Happy", [
        ("You", "/vouchers add CDC Jan 26 batch 1, 100, 31 Dec 26, https://example.com/cdc"), ("Bot", ":ok: Added CDC Jan 26 batch 1: S$100.00, expires 31 Dec 26."),
        ("You", "Chicken rice, food, $5 CDC Jan 26 batch 1, $1.80 PayNow"), ("Bot", ":ok: Saved lah. S$6.80, Food, CDC S$5.00 + PayNow S$1.80, Alone, today.\nCDC left: S$95.00"),
        ("Bot", ":y: CDC Jan 26 batch 1 voucher S$92.00 expiring in 45 days. Use it or lose it ah. (expires 31 Dec 26)\nlink: https://example.com/cdc  [Used] [Snooze] [Extended]"),
        ("You", "/vouchers"), ("Bot", ":y: CDC Jan 26 batch 1: S$92.00 left, expires 31 Dec 26 (45 days)\n   link: https://example.com/cdc\n:g: CDC Jan 26 batch 2: S$50.00 left, expires 31 Mar 27 (136 days)\nVouchers are not included in net worth.")],
        "You choose the voucher by naming it as a payment: $5 then the voucher's name from /vouchers. A scheme name (CDC) takes the earliest-expiring batch; a full batch name takes exactly that batch. The total is the sum of the payments."))
    story.append(flow("V2", "More than the voucher holds, or expired", "Unhappy", [
        ("You", "Groceries run, groceries, $30 CDC  (S$8 left)"), ("Bot", ":w: CDC has only S$8.00 left. Use it and pay the rest with another account? [Cash] [PayLah] [PayNow] [DBS Card]"),
        ("Bot", ":r: CDC Jan 26 batch 1 (S$8.00) expired on 31 Dec 26. Mark it as expired unused? [Confirm] [It was extended]")]))
    story.append(flow("T1", "Track a big purchase with its receipt", "Happy", [
        ("You", "standing desk 399 cc"), ("Bot", ":ok: Saved. Track as a big-ticket item? [Yes] [Skip]"), ("You", "(taps Yes, then 2 yrs)"),
        ("Bot", "Send the receipt or warranty now (photo or PDF)."), ("You", "(sends photo)"),
        ("Bot", ":ok: Saved. Warranty ends 18 Oct 28. Receipt link saved in the group."),
        ("You", "/item desk"), ("Bot", "Standing desk, S$399, warranty to 18 Oct 28. [Send file]")]))
    story.append(flow("T2", "Cheap item, odd file", "Edge", [
        ("You", "headphones 59 cc #big"), ("Bot", ":ok: Saved. Tracking as big-ticket. Send the receipt? [Skip]"),
        ("You", "(sends a photo with no caption)"), ("Bot", "Which item is this receipt for? [Standing desk] [Headphones] [Not an item]")]))
    story.append(PageBreak())

    story.append(Paragraph("2.11 Setup, settings and security", h2))
    story.append(flow("Z1", "First-time setup, minimal path", "Happy", [
        ("You", "/start"),
        ("Bot", "Welcome! Step 1/15 Basics: timezone Asia/Singapore, currency SGD, reports at 9:00 on the 1st, personality light, indicators on. [Confirm] [Skip] [Back]"),
        ("You", "(taps Confirm)"), ("Bot", "Step 2/15 Security: choose a PIN of 6 or more digits. I'll delete your message."),
        ("You", "482913"), ("Bot", "Send it once more to confirm."), ("You", "482913"),
        ("Bot", ":ok: PIN set. Step 3/15 Access check: I'll check that I can reach the group, that I'm an admin who can delete messages, that privacy mode is off, and that it's a supergroup (private is fine). [Check]"),
        ("You", "(taps Check)"), ("Bot", ":ok: I can reach your allowed group. :ok: I'm an admin. :ok: I can delete messages. :ok: Privacy mode is off. :ok: This is a supergroup. :ok: Your Google Sheet is connected."),
        ("Bot", "Step 4/15 Categories: I suggest Food, Groceries, Transport ... [Keep these]. Or type your own names."),
        ("Bot", "Step 5/15 Budgets ... then Step 6/15 Accounts: one account per line: Name, Type, Balance"),
        ("You", "DBS Bank, bank, 18200.50\nCash, cash, 240\nPayLah, ewallet, 85"),
        ("Bot", ":ok: DBS Bank (bank) with S$18,200.50  :ok: Cash (cash) with S$240.00  :ok: PayLah (ewallet) with S$85.00\nAdd more lines, or tap Done."),
        ("Bot", "Step 7/15 Credit cards: DBS, Altitude, 4444, 15, 22, 5000, 192, Mar, miles, 907, DBS Bank  (balance owed, and the account you pay the bill from)"),
        ("Bot", "... income, bills, people, places, insurance, vouchers, investments ..."),
        ("Bot", "Step 15/15 Finish: you have 10 categories, 4 accounts and 3 people. Tap Done to save your starting balances as your first snapshot. [Done]"),
        ("Bot", ":ok: All set. Your starting balances are saved as your first snapshot: net worth S$17,618. You're set. Log your first entry any time.")],
        "Credit cards and brokerage are not accepted in the Accounts step; they have their own steps. Your balances become the first snapshot, so you do not need /snapshot until month-end."))
    story.append(flow("Z2", "Pasting several lines, and one bad line", "Happy", [
        ("Bot", "Step 8/15 Income: regular income, one per line: Name, Amount, Pay day, Account"),
        ("You", "Salary, 3620, 25, DBS Bank"), ("Bot", ":ok: Salary S$3,620.00 on day 25 into DBS Bank\nAdd more lines, or tap Done."),
        ("You", "(in the Accounts step) DBS Bank, bank, 100\nOCBC, bank, lots\nCash, cash, 5"),
        ("Bot", ":ok: DBS Bank (bank) with S$100.00\n:x: Line 2: Balance must be a number, for example 18200.50.\nExpected: Name, Type, Balance\nExample: DBS Bank, bank, 18200.50\n:ok: Cash (cash) with S$5.00"),
        ("Bot", "(good lines are saved; only the bad one needs fixing)")]))
    story.append(flow("Z3", "Setup input problems", "Unhappy", [
        ("You", "123456  (as a PIN)"), ("Bot", "That PIN is too easy. Choose a different one of 6 or more digits."),
        ("You", "Phone, 32, 38, fixed  (a bill)"), ("Bot", "Due day must be a day from 1 to 31 (31 means the last day of shorter months).\nExpected: Name, Due day, Amount, Fixed or variable, Account, Remind days\nExample: DBS Card bill, 22, 800, variable, DBS Bank, 3"),
        ("You", "DBS, Altitude, 4111222233334444, 15, 22  (a card)"), ("Bot", "Last 4 must be exactly 4 digits, for example 4444. Never send the full number."),
        ("You", "Prudential, Life, Life, 900, half-yearly, 2026-11-12  (insurance)"), ("Bot", "I couldn't read \"2026-11-12\" as a next due.\nExpected: dd mmm yy\nExample: 31 Dec 26"),
        ("You", "DPS, Life, Life, 120, yearly, 01 Mar 27, CPF"), ("Bot", "Say which CPF account: MediSave, CPF OA or CPF SA."),
        ("You", "Tiger, brokerage, 350  (in Accounts)"), ("Bot", "Type must be one of: bank, cash, ewallet.")]))
    story.append(flow("Z4", "Leave and come back, or redo one part", "Edge", [
        ("You", "(stops at step 6; the bot restarts, or a day passes)"), ("You", "/setup"), ("Bot", "Step 6/15 Accounts ... (resumes at the first unfinished step; saved answers are kept)"),
        ("You", "/setup bills"), ("Bot", "Step 9/15 Bills and timings: bills, one per line: Name, Due day, Amount, Fixed or variable, Account, Remind days"),
        ("You", "/setup pause"), ("Bot", "Setup paused. Send /setup to continue. (your next message is logged normally)")],
        "A question waiting for an answer is kept in memory, so after a restart send /setup to resume."))
    story.append(flow("Z5", "Setup check failures", "Unhappy", [
        ("Bot", ":w: I'm not an admin. Make me an admin (Group settings > Administrators).\n:w: Privacy mode is on. Turn it off in BotFather (Bot Settings > Group Privacy), then remove me and add me again.\n:w: This isn't a supergroup yet, so I can't make receipt links (I'll send files instead). A private group becomes a supergroup when you set Chat history to visible; its ID then changes to start with -100, so update GROUP_CHAT_ID.\n[Check again] [Continue anyway]")],
        "A supergroup is just Telegram's group type. It can be private: only members can open its links."))
    story.append(flow("Z6", "Personality, indicators and PIN problems", "Happy", [
        ("You", "/settings persona"), ("Bot", "Personality: [Off] [Light] [Scold off]"), ("You", "(taps Off)"), ("Bot", "Okay. Plain wording from now on."),
        ("You", "/networth"), ("Bot", "This needs your PIN."), ("You", "111111"), ("Bot", "Wrong PIN. 2 tries left."),
        ("You", "(two more wrong tries)"), ("Bot", "Wrong PIN. Sensitive commands are locked for 15 minutes. Normal logging still works.")]))
    story.append(flow("Z7", "Someone else in the group", "Unhappy", [
        ("You", "(a stranger sends: lunch 8 cash)"), ("Bot", "(no reply, nothing is logged)")],
        "The bot answers only your Telegram account in your own private group. Everyone else is ignored silently."))

    story.append(Paragraph("2.12 Help", h2))
    story.append(flow("H1", "Ask for help", "Happy", [
        ("You", "/help"),
        ("Bot", "Need help ah? Quick list:\nLog: just type, e.g. chicken rice 5.50 paylah, or use /add\n/commands  every command in one list\n/templates  copy-paste forms for every comma-separated input\nInputs are comma-separated and dates are dd mmm yy (31 Dec 26).\nFull guide with examples of every flow (PDF):\n[Open guide (PDF)]"),
        ("You", "/help settle"), ("Bot", "/settle Person, Amount, Account\nRecord money a friend paid back. Example: /settle Bob, 40, PayNow"),
        ("You", "/commands"), ("Bot", "All commands ...\n\nLog and fix\n/add  Guided entry ...\n/income  Log income ...\n(grouped, one line each, no PDF needed)"),
        ("You", "/templates insurance"), ("Bot", "Insurance policy\nInsurer, Product, Type, Premium, Frequency, Next due, Paid by, CPF part, Notes\nPrudential, Life, Life, 900, half-yearly, 12 Nov 26, DBS Bank, , S$250k sum assured  (tap a form in Telegram to copy it)")]))
    story.append(flow("H2", "Link problems or unknown command", "Unhappy", [
        ("Bot", "(the guide link can't be reached) I'll attach the guide here instead. (file)"),
        ("You", "/hepl"), ("Bot", "I don't know that one. Did you mean /help?")]))

    story.append(PageBreak())
    story.append(Paragraph("2.13 Investments", h2))
    story.append(flow("D1", "Set up holdings, brokerage cash and a monthly plan", "Happy", [
        ("You", "/setup investments"), ("Bot", "Step 14/15 Investments: add your investing set-up. Brokerage cash is uninvested cash only (never the portfolio total); holdings are valued automatically from units and price. [Brokerage cash] [Holdings] [Monthly plans] [Done]"),
        ("You", "(taps Brokerage cash)"), ("Bot", "Platform, Cash, Currency\nExample: Tiger, 350  or  Tiger, 500, USD"), ("You", "Tiger, 350\nTiger, 500, USD"), ("Bot", ":ok: Tiger cash S$350.00  :ok: Tiger USD cash USD 500.00"),
        ("You", "(taps Back to menu, then Holdings)"), ("Bot", "Name, Symbol, Type, Units, Total cost, Platform\nExample: Invesco QQQ, QQQ, etf, 3.5, 2100, Tiger"),
        ("You", "Invesco QQQ, QQQ, etf, 3.5, 1800, Tiger, USD\nES3 STI ETF, ES3.SI, etf, 100, 330, Tiger"), ("Bot", ":ok: Invesco QQQ (QQQ): 3.5 units, cost USD 1,800.00  :ok: ES3 STI ETF (ES3.SI): 100 units, cost S$330.00"),
        ("You", "(Monthly plans)  QQQ, 500, 5, DBS Bank"), ("Bot", ":ok: QQQ: S$500.00 on day 5 each month. I'll remind you daily until you log it.")],
        "Currency is what the holding trades in (default SGD) and the total cost is in that currency. Its price is fetched in that currency and converted to SGD for net worth. Add one brokerage cash line per currency you hold. /snapshot asks for brokerage CASH only, in each account's own currency; holdings are valued from units x price, so entering the portfolio total would count them twice."))
    story.append(flow("D2", "Log a purchase: S$100 of a share, or by units", "Happy", [
        ("You", "/buy QQQ, 100, amount, , DBS Bank, 05 Oct 26"),
        ("Bot", ":ok: Bought 0.2 QQQ for S$100.00, paid from DBS Bank. You now hold 3.7 units (cost S$2,200.00).\nUnits are estimated at S$500.00 each. If your broker shows different units, tap Adjust units.\nA purchase is a transfer into investments, not spending. [Adjust units]"),
        ("You", "(taps Adjust units)"), ("Bot", "How many units does your broker show for this purchase? Example: 0.198732"), ("You", "0.198732"),
        ("Bot", ":ok: Corrected: 0.198732 QQQ, price S$503.20 each. You now hold 3.698732 units."),
        ("You", "/buy QQQ, 0.25, units, 480"), ("Bot", ":ok: Bought 0.25 QQQ for S$120.00 ... (price you gave, so nothing is estimated)")],
        "Fractional shares are fine. The money leaves the account you name (or the platform's cash account), the holding's units and cost go up, and your budgets are untouched."))
    story.append(flow("D5", "Buying a USD stock: from USD cash or from an SGD account", "Happy", [
        ("You", "/transfer 1000, DBS Bank, Tiger USD, 740"), ("Bot", ":ok: Transferred S$1,000.00 from DBS Bank to Tiger USD (USD 740.00 received). A transfer is not an expense or income."),
        ("You", "/buy QQQ, 100, amount, , Tiger USD"), ("Bot", ":ok: Bought 0.2 QQQ for USD 100.00, paid from Tiger USD. You now hold 3.7 units (cost USD 1,900.00). ... [Adjust units]"),
        ("You", "/buy QQQ, 135, amount, , DBS Bank"), ("Bot", ":ok: Bought 0.2 QQQ for USD 100.00, paid S$135.00 from DBS Bank. Units are estimated at USD 500.00 each; converted at today's rate (USD 1 = SGD 1.3500); if your broker shows different units, tap Adjust units."),
        ("You", "/snapshot"), ("Bot", "Step 5/7: balance of Tiger USD in USD?   (enter it in USD; the bot converts for your net worth)"),
        ("You", "Kopi, food, $2 Tiger USD"), ("Bot", "Tiger USD holds USD. Spending, income and repayments use SGD accounts; move money with /transfer, for example: /transfer 1000, DBS Bank, Tiger USD, 740 (1000 SGD sent, 740 USD received).")],
        "Each account is compared in its own currency, so exchange-rate moves never create a reconciliation gap. The report's net worth bridge shows moves on USD cash as Currency moves, and moves on shares (price and rate) under market gains. Any 3-letter currency works (HKD, JPY, ...). A rate that can't be fetched falls back to the last known one; a snapshot refuses to guess a rate it has never had."))
    story.append(flow("D6", "The same coin or stock on two platforms", "Happy", [
        ("You", "(Holdings step or /invest add)  Bitcoin, bitcoin, crypto, 0.1, 5000, Coinbase\nBitcoin, bitcoin, crypto, 0.05, 2800, Binance"),
        ("Bot", ":ok: Bitcoin (bitcoin): 0.1 units, cost S$5,000.00  :ok: Bitcoin (bitcoin): 0.05 units, cost S$2,800.00"),
        ("You", "Bitcoin, bitcoin, crypto, 1, 10, Binance"), ("Bot", ":x: bitcoin on Binance already exists. To add units use /buy; to hold it on another platform, give that platform."),
        ("You", "/buy bitcoin, 1000, amount, , Binance"), ("Bot", ":ok: Bought 0.01 bitcoin (Binance) for S$1,000.00, paid from Binance. ...  (the paying account's platform chose the holding)"),
        ("You", "/buy bitcoin@Coinbase, 1000, amount, , DBS Bank"), ("Bot", ":ok: Bought 0.01 bitcoin (Coinbase) ..."),
        ("You", "/buy bitcoin, 1000, amount, , DBS Bank"), ("Bot", "bitcoin is held on more than one platform. Which one is this purchase? [Bitcoin (Coinbase)] [Bitcoin (Binance)] [Cancel]"),
        ("You", "/invest"), ("Bot", "Investments S$16,000:\nBitcoin (Coinbase): S$11,000 (...)\nBitcoin (Binance): S$6,000 (...)\nbitcoin total: S$17,000 across Coinbase, Binance\n:w: bitcoin is 100% of your investments across all platforms (flag above 30%)."),
        ("You", "/invest plan bitcoin, 100, 5"), ("Bot", "bitcoin is held on Coinbase and Binance. Name one, for example bitcoin@Coinbase.")],
        "A holding is a symbol on a platform: the same symbol on the same platform is refused, on another platform it is a separate holding with its own cost. /buy decides which one from the account you pay from (Binance or Binance USD means the Binance holding), from SYMBOL@Platform, or by asking you. A symbol is priced once, and the concentration warning and the report's chart add its platforms together. /invest platform BTC, Coinbase gives an older holding a platform."))
    story.append(flow("D3", "The monthly investment reminder", "Happy", [
        ("You", "/invest plan QQQ, 500, 5, DBS Bank"), ("Bot", ":ok: QQQ: S$500.00 on day 5 each month. I'll remind you daily from the 5th until you log the buy (tap Skip this month to stop)."),
        ("Bot", "(5 Nov, 9:00) Reminder ah: QQQ: your S$500.00 monthly buy (planned for the 5th) isn't logged yet. [Log S$500 now] [Skip this month] [Snooze 3 days]"),
        ("Bot", "(6 Nov, 9:00) the same reminder again, every day until you log it"),
        ("You", "(taps Log S$500 now)"), ("Bot", ":ok: Bought 1 QQQ for S$500.00, paid from DBS Bank ... [Adjust units]  (no more reminders this month)")],
        "Skip this month silences it until next month; Snooze waits 3 days. Open plans: /invest plan."))
    story.append(flow("D4", "Price and funding problems", "Unhappy", [
        ("You", "/buy NOPE, 100, amount"), ("Bot", "I don't have NOPE. Add it first: /invest add Invesco QQQ, QQQ, etf, 3.5, 2100, Tiger"),
        ("You", "/buy QQQ, 100, amount  (no price available yet)"), ("Bot", "I don't have a price for QQQ yet, so tell me the units you got instead. Example: QQQ, 0.25, units"),
        ("You", "/buy QQQ, 100, amount, , Nowhere"), ("Bot", "I don't know the account Nowhere. Use one of your accounts, or leave it blank."),
        ("Bot", ":w: I couldn't fetch Bitcoin. Using the 30 Nov price (S$8,200), marked stale. Reconciliation is unaffected.")]))

    story.append(Paragraph("2.14 Trips, rewards and questions", h2))
    story.append(flow("F1", "A trip in foreign currency", "Happy", [
        ("You", "/trip start Japan, 20 Nov 26, 27 Nov 26, JPY, 3000"), ("Bot", ":ok: Trip mode on. Enjoy, but don't go crazy lah. Japan, JPY, from 20 Nov 26 to 27 Nov 26. Trip spend counts under your Yearly bucket. Optional trip limit S$3,000 (inside the Yearly bucket)."),
        ("You", "ramen 1200 yen sgd 11.40 cash"), ("Bot", ":ok: [Japan] Saved: 1,200 JPY = S$11.40 (rate from your numbers), Food, Cash.\n:g: Yearly bucket left: S$11,300 of S$12,000.")]))
    story.append(flow("F2", "Trip problems", "Unhappy", [
        ("You", "ramen 1200 yen cash"), ("Bot", ":ok: Saved: 1,200 yen is about S$11.52 (today's rate). Add the exact SGD later with Edit."),
        ("You", "lunch 8 cash  (28 Nov, trip ended 27 Nov)"), ("Bot", "Your Japan trip ended 27 Nov 26. Is this a trip expense or back home? [Japan] [Back home, end trip]"),
        ("You", "/trip start Bali, 1 Dec 26, , IDR  (Japan still on)"), ("Bot", "Japan is still on. End it or pause it first. [End it] [Pause it]")]))
    story.append(flow("F3", "Best card, and what each card charged", "Happy", [
        ("You", "/bestcard Grab, 20"), ("Bot", "1) DBS Altitude: 4 miles/S$ on online, cap used S$620 of S$1,000 (about S$1.20 on this). 2) UOB One: needs S$580 more spend this month to unlock 3.0% cashback. (Rules last verified 12 Aug 26.)"),
        ("You", "/cards spend DBS Altitude, Oct 26"), ("Bot", "DBS Altitude, 01 Oct 26 to 31 Oct 26: charged S$1,812.00 (what the card billed, not your share). Estimated earn 2,900 miles (about S$43.50). Check against your statements."),
        ("You", "/cards compare 2026"), ("Bot", "Card comparison ... what each card charged and earned, and what ALL your card spending would have earned on each card; best single card and the uplift.")],
        "Miles are audited on what the card CHARGED: a S$80 dinner split three ways is S$80 charged even after friends repay."))
    story.append(flow("F4", "Rewards, subscriptions, loans and the yearly plan", "Happy", [
        ("You", "/rewards confirm DBS Altitude, 24000, 31 Dec 26"), ("Bot", ":ok: Balance confirmed at 24,000. Adjusted by -120 from my estimate. Expires 31 Dec 26."),
        ("You", "/subs add Netflix, 17.98, 14 Nov 26"), ("Bot", ":ok: Tracking Netflix at S$17.98 a month, renews 14 Nov 26. I'll remind you 3 days before each renewal."),
        ("You", "/loans add Bank, 12000, 3.6, 1000"), ("Bot", ":ok: Added the Bank loan: S$12,000 at 3.6%, instalment S$1,000.00. Interest counts as spending; principal is a transfer."),
        ("You", "/yearplan add Prudential, 1800, Nov"), ("Bot", ":ok: Prudential S$1,800 planned for Nov. Set aside S$150 a month (virtual; your Monthly budget is untouched).")]))
    story.append(flow("F5", "Ask a question about your own data", "Happy", [
        ("You", "how much did I spend in Korea 3 years ago?"), ("Bot", 'Trip "Korea" (Oct 2023): S$2,340. Filters: trip = Korea, 2023. By category: Hotel S$900, Food S$610, ...'),
        ("You", "how much did I spend on food on my credit card this year?"), ("Bot", "S$1,284 charged to your credit cards on Food in 2026 (what the cards billed; your net spend after repayments is S$1,102)."),
        ("You", "log lunch 8 cash"), ("Bot", "I can only answer questions in this mode. To log, send: lunch 8 cash.")],
        "Question mode is read-only. It never writes or changes data."))
    story.append(PageBreak())

    # ---------------- copy-paste templates (generated from templates.py, so they can never drift from the parsers)
    story.append(Paragraph("3. Copy-paste templates", h1))
    story.append(Paragraph("Every input is comma-separated: spaces and capitals do not matter, and trailing optional fields can be dropped (leave an empty slot to skip one in the middle). Dates are dd mmm yy, for example 31 Dec 26. In Telegram, /templates shows the same forms and tapping one copies it. Fields marked * are optional.", note))
    for group, keys in GROUPS:
        story.append(Paragraph(group, h2))
        rows = [["Form", "Fields", "Example"]]
        for k in keys:
            t_ = T[k]
            rows.append([Paragraph(t_.title, cellb), Paragraph(t_.fields, cell), Paragraph(t_.example.replace("&", "&amp;").replace("<", "&lt;"), cell)])
        story.append(table(rows, [32 * mm, 70 * mm, 72 * mm], font=7.2))
    story.append(PageBreak())

    story.append(Paragraph("4. Coming later", h1))
    story.append(Paragraph("Planned for a later release. Not available yet.", note))
    story.append(Spacer(1, 4))
    story.append(table([["Feature", "What it will do"]] + [[Paragraph(a_, cellb), Paragraph(b_, cell)] for a_, b_ in COMING_LATER], [48 * mm, CW - 48 * mm]))
    story.append(PageBreak())

    # ---------------- glossary & troubleshooting
    story.append(Paragraph("5. Glossary", h1))
    gl = [
        ["Net spend", "What you paid, minus what friends have repaid and claims paid back. The full amount counts until repaid. Budgets, reports and the calendar use net spend."],
        ["Monthly bucket", "Everyday spending. Resets on the 1st with no rollover. Has per-category limits and a total."],
        ["Yearly bucket", "Lumpy or annual spending: travel, insurance, gifts, big purchases. One budget for the whole year."],
        ["Fixed assets", "Cash, bank accounts, e-wallets, money owed to you, less credit card balances. Used for reconciliation."],
        ["Variable assets", "Anything whose price changes by itself: stocks, ETFs, crypto. Prices are fetched automatically."],
        ["Reconciliation", "A monthly check that fixed assets match income, spending and transfers. Any gap is flagged. Only the gap left after review is written off."],
        ["Spent with", "Your own share of every entry a person is on, counted in full for each person present. Person totals overlap."],
        ["Outings", "The number of distinct days you spent with a person."],
        ["Receivable", "Money a friend owes you after you paid for them."],
        ["Savings buckets", "Virtual goals (house, car, retirement) that float across your combined assets."],
        ["Liquid runway", "Bank, cash and e-wallet balances divided by your average monthly net spend, in months."],
        ["Account currency", "A brokerage cash account can hold any currency (Tiger USD). Spending, income and repayments always use SGD accounts; move money in with /transfer giving both amounts. Net worth converts each balance at the snapshot's rate, which is stored with it."],
        ["Brokerage cash", "Uninvested cash (buying power) at a broker. It is a fixed asset you enter in /snapshot. Your holdings are variable assets valued from units and price, so never enter the portfolio total."],
        ["Charged (paid)", "What a card or account was billed. Miles and card audits use it; budgets use net spend. Friends repaying changes net spend, not what the card charged."],
        ["Paid from CPF", "A premium deducted from MediSave or CPF. It is a reminder and part of premium totals, never spending. CPF balances are not tracked."],
        ["Purchase (trade)", "Buying shares moves cash into holdings. It is a transfer, not an expense; units and cost basis go up."],
    ]
    story.append(table([[Paragraph(a, cellb), Paragraph(b, cell)] for a, b in gl], [36 * mm, CW - 36 * mm], header=False))
    story.append(Paragraph("6. Troubleshooting", h1))
    tr = [
        ["The bot ignores my messages", "Check you are in the allowed group and that privacy mode is off or the bot is an admin. Only your own account is answered."],
        ["It cannot read plain text, only commands", "Privacy mode is on. Turn it off in BotFather, then remove the bot from the group and add it again."],
        ["The PIN message stayed in the chat", "The bot needs admin rights with permission to delete messages. Without it, the bot refuses to take a PIN."],
        ["Receipt links do not work", "Message links only work in a supergroup. Otherwise the bot sends the file itself when you ask."],
        ["A save failed", "The bot queues it and retries. You are told once it is saved. Nothing is saved twice."],
        ["A number looks wrong in a report", "Net spend counts the full amount until repayment. Use /day and /search to see the entries behind a figure. Backdated entries offer to regenerate the report."],
        ["The report has a gap", "Run the monthly review. Add the missing expense, income or transfer. Only the gap left afterwards is written off."],
        ["I typed a name and it created a new one", "Typing a new place, friend, account or category while a question is open creates it. Undo the entry with /undo and retype, or fix it: /people set, /people rename, /settings category rename or archive. Near-matches (one typo away) are asked about first."],
        ["A question is stuck", "Send /cancel (or tap Cancel). Questions expire after 15 minutes, and after a restart; send /setup to resume the wizard."],
        ["The Sheet hit a rate limit", "The bot batches its writes and keeps unsaved rows queued, so nothing is lost. Avoid redeploying several times in a minute."],
        ["I want plainer messages", "/settings persona Off for plain wording. /settings indicators switches the traffic lights off."],
    ]
    story.append(table([["Problem", "What to do"]] + [[Paragraph(a, cellb), Paragraph(b, cell)] for a, b in tr], [58 * mm, CW - 58 * mm]))
    story.append(Spacer(1, 10))
    story.append(Paragraph(f"{VERSION}  |  Generated {TODAY}  |  Rebuilt on every deploy from the same flow definitions as the test cases.", note))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=14 * mm, bottomMargin=17 * mm, title="Finance Bot Help Guide", author="Finance Bot")
    fn = make_footer("Help guide")
    doc.build(story, onFirstPage=fn, onLaterPages=fn)
    return buf.getvalue()
