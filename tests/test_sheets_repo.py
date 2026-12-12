"""SheetsRepo against a fake spreadsheet that counts API requests the way Google's quota does:
one `values_batch_update` is ONE write request however many rows it carries."""
from datetime import date, datetime
from decimal import Decimal

import pytest
from gspread.exceptions import APIError

from finbot.bot.engine import Engine
from finbot.clock import FixedClock
from finbot.domain.enums import Bucket
from finbot.domain.models import ALL_ENTITIES, AuditEntry, Category, Expense, Payment, Pending, Processed
from finbot.storage.codec import columns
from finbot.storage.sheets import GRID_ROWS, SchemaError, SheetsRepo

PERSISTED = [c for c in ALL_ENTITIES if not getattr(c, "__ephemeral__", False)]


class Resp:
    def __init__(self, status):
        self.status_code, self.text = status, "quota"

    def json(self):
        return {"error": {"code": self.status_code, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}


class FakeSS:
    def __init__(self):
        self.tabs, self.reads, self.writes, self.fail_writes, self.bodies, self._id = {}, 0, 0, 0, [], 0

    def _add(self, title, grid=1000, cols=6):
        self._id += 1
        self.tabs[title] = {"id": self._id, "grid": grid, "cols": cols, "rows": []}
        return self.tabs[title]

    def fetch_sheet_metadata(self):
        self.reads += 1
        return {"sheets": [{"properties": {"title": t, "sheetId": v["id"], "gridProperties": {"rowCount": v["grid"], "columnCount": v["cols"]}}} for t, v in self.tabs.items()]}

    def batch_update(self, body):
        self.writes += 1
        self.bodies.append(("batch_update", body))
        out = []
        for r in body["requests"]:
            if "addSheet" in r:
                p = r["addSheet"]["properties"]
                t = self._add(p["title"], p["gridProperties"]["rowCount"], p["gridProperties"]["columnCount"])
                out.append({"addSheet": {"properties": {"title": p["title"], "sheetId": t["id"], "gridProperties": {"rowCount": t["grid"]}}}})
            elif "updateSheetProperties" in r:
                p = r["updateSheetProperties"]["properties"]
                tab = next(v for v in self.tabs.values() if v["id"] == p["sheetId"])
                tab["grid"] = p["gridProperties"].get("rowCount", tab["grid"])
                tab["cols"] = p["gridProperties"].get("columnCount", tab["cols"])
                out.append({})
        return {"replies": out}

    def values_batch_get(self, ranges, params=None):
        self.reads += 1
        vr = []
        for rng in ranges:
            rows = [[c for c in r] for r in self.tabs[rng.strip("'")]["rows"]]
            rows = [r[: max((i + 1 for i, c in enumerate(r) if c != ""), default=0)] for r in rows]    # the API trims empty cells
            while rows and not rows[-1]:
                rows.pop()
            vr.append({"range": rng, **({"values": rows} if rows else {})})
        return {"valueRanges": vr}

    def values_batch_update(self, body):
        self.writes += 1
        if self.fail_writes:
            self.fail_writes -= 1
            raise APIError(Resp(429))
        self.bodies.append(("values", body))
        for d in body["data"]:
            title, a1 = d["range"].split("!")
            t = self.tabs[title.strip("'")]
            row = int("".join(ch for ch in a1 if ch.isdigit()))
            if row > t["grid"] or len(d["values"][0]) > t["cols"]:
                raise APIError(Resp(400))                      # writing beyond the grid is an error in the real API
            while len(t["rows"]) < row:
                t["rows"].append([])
            t["rows"][row - 1] = list(d["values"][0])
        return {}


def make(ss=None, **kw):
    ss = ss or FakeSS()
    kw.setdefault("min_flush_interval", 0)
    kw.setdefault("sleep", lambda s: None)
    return ss, SheetsRepo(ss, **kw)


def boot(**kw):
    ss, repo = make(**kw)
    repo.ensure_tabs()
    repo.load_all()
    return ss, repo


# ------------------------------------------------------------------------------------------- startup
def test_startup_is_a_handful_of_requests_however_many_tabs():
    ss, repo = make()
    repo.ensure_tabs()
    repo.load_all()
    assert len(ss.tabs) == len(PERSISTED) and "pending" not in ss.tabs          # scratch state has no tab
    assert ss.reads <= 2 and ss.writes <= 2                                       # was 76 writes + 76 reads
    ss.reads = ss.writes = 0
    _, again = make(ss)                                                           # a restart
    again.ensure_tabs()
    again.load_all()
    assert ss.reads == 2 and ss.writes == 0                                       # was 77 reads


def test_headers_are_checked_in_the_same_single_read():
    ss, repo = boot()
    ss.tabs["categories"]["rows"][0][1] = "title"                                 # someone renamed a header by hand
    _, other = make(ss)
    with pytest.raises(SchemaError, match="categories"):
        other.load_all()


def test_half_created_tab_heals_itself_instead_of_crashing_every_restart():
    ss, repo = boot()
    ss.tabs["loans"]["rows"] = []                                                 # tab exists but its header never got written
    _, other = make(ss)
    other.load_all()                                                              # no SchemaError
    assert other.pending_ops == 1 and other.flush(True)
    assert ss.tabs["loans"]["rows"][0] == columns(next(c for c in PERSISTED if c.__table__ == "loans"))


# ------------------------------------------------------------------------------------------- persistence
def test_roundtrip_delete_blanks_the_row_and_nothing_shifts():
    ss, repo = boot()
    for i in (1, 2, 3):
        repo.add(Category(id=f"c{i}", name=f"Cat{i}"))
    repo.flush(True)
    repo.delete(Category, "c2")
    c3 = repo.get(Category, "c3")
    c3.name = "Renamed"
    repo.update(c3)                                                               # row 4 stays row 4 after the blank at row 3
    repo.add(Category(id="c4", name="Cat4"))                                      # appended after the last row, blank row not reused
    repo.flush(True)
    rows = ss.tabs["categories"]["rows"]
    assert [r[0] if r else "" for r in rows[1:]] == ["c1", "", "c3", "c4"]
    _, fresh = make(ss)
    fresh.load_all()
    assert sorted(c.id for c in fresh.all(Category)) == ["c1", "c3", "c4"] and fresh.get(Category, "c3").name == "Renamed"


def test_manual_values_stay_text_and_round_trip_exactly():
    ss, repo = boot()
    e = Expense(id="e1", amount=Decimal("5.50"), category_id="c1", bucket=Bucket.MONTHLY, payments=[Payment("a1", Decimal("5.50"))],
                spend_date=date(2026, 10, 18), entry_date=date(2026, 10, 18), description="=SUM(A1) +5", people=["p1"])
    repo.add(e)
    repo.flush(True)
    assert ss.bodies[-1][1]["valueInputOption"] == "RAW"                          # never reinterpreted as a formula or a date
    _, fresh = make(ss)
    fresh.load_all()
    assert fresh.get(Expense, "e1") == e


def test_pending_questions_cost_no_sheet_requests():
    ss, repo = boot()
    w = ss.writes
    p = repo.add(Pending(id="p1", kind="draft", payload={"a": 1}, created=datetime(2026, 10, 18)))
    p.payload["a"] = 2
    repo.update(p)
    assert repo.get(Pending, "p1").payload["a"] == 2 and repo.pending_ops == 0
    repo.delete(Pending, "p1")
    assert ss.writes == w and repo.pending_ops == 0
    repo.add(Pending(id="p2", kind="draft"))
    _, fresh = make(ss)
    fresh.load_all()
    assert fresh.all(Pending) == []                                               # lost on restart, by design


# ------------------------------------------------------------------------------------------- the write-behind queue
def test_many_changes_leave_in_one_request_and_same_row_coalesces():
    ss, repo = boot()
    w = ss.writes
    for i in range(30):
        repo.add(AuditEntry(id=f"a{i}", at=datetime(2026, 10, 18), action="create", table="expenses"))
    c = repo.add(Category(id="c1", name="Food"))
    for n in ("A", "B", "C"):
        c.name = n
        repo.update(c)
    assert repo.pending_ops == 31                                                 # 30 audit rows + ONE row for the category
    assert repo.flush(True) and ss.writes - w == 1
    assert ss.tabs["categories"]["rows"][1][1] == "C"


def test_flush_is_spaced_so_the_quota_is_never_approached():
    t = [0.0]
    ss, repo = boot(min_flush_interval=1.5, monotonic=lambda: t[0])
    repo.add(Category(id="c1", name="A"))
    assert repo.flush() and ss.writes > 0
    w = ss.writes
    repo.add(Category(id="c2", name="B"))
    t[0] = 1.0
    assert repo.flush() is False and ss.writes == w and repo.pending_ops == 1     # too soon: stays queued
    t[0] = 1.6
    assert repo.flush() and ss.writes == w + 1
    repo.add(Category(id="c3", name="C"))
    assert repo.flush(True) and ss.writes == w + 2                                # forced flushes ignore the spacing


def test_a_failed_flush_loses_nothing():
    sleeps = []
    ss, repo = boot(sleep=sleeps.append, max_retries=3)
    repo.add(Category(id="c1", name="Food"))
    ss.fail_writes = 99
    assert repo.flush(True) is False and repo.pending_ops == 1                    # still queued
    assert repo.get(Category, "c1").name == "Food"                                # and still in memory
    repo.add(Category(id="c2", name="Fun"))
    ss.fail_writes = 0
    assert repo.flush(True) and repo.pending_ops == 0
    _, fresh = make(ss)
    fresh.load_all()
    assert [c.id for c in fresh.all(Category)] == ["c1", "c2"]
    assert sleeps == [2.0, 4.0]                                                   # waited between the failed attempts


def test_rate_limit_errors_are_retried_with_growing_waits():
    sleeps = []
    ss, repo = boot(sleep=sleeps.append)
    repo.add(Category(id="c1", name="Food"))
    ss.fail_writes = 3
    assert repo.flush(True)
    assert sleeps == [2.0, 4.0, 8.0]


def test_writes_made_during_a_flush_are_not_dropped():
    ss, repo = boot()
    repo.add(Category(id="c1", name="A"))
    original = ss.values_batch_update

    def sneaky(body):
        repo.add(Category(id="c2", name="B"))                                     # a handler adds a row while the request is in flight
        return original(body)
    ss.values_batch_update = sneaky
    repo.flush(True)
    ss.values_batch_update = original
    assert repo.pending_ops == 1 and repo.flush(True)
    assert [r[0] for r in ss.tabs["categories"]["rows"][1:]] == ["c1", "c2"]


def test_tabs_grow_when_the_data_outgrows_the_grid():
    ss, repo = boot()
    n = GRID_ROWS + 150
    for i in range(n):
        repo.add(AuditEntry(id=f"a{i}", at=datetime(2026, 10, 18), action="x", table="t"))
    assert repo.flush(True)
    assert ss.tabs["audit"]["grid"] >= n + 1
    _, fresh = make(ss)
    fresh.load_all()
    assert len(fresh.all(AuditEntry)) == n


def test_refresh_only_when_idle_so_manual_edits_show_up_and_nothing_is_overwritten():
    ss, repo = boot(reload_interval=0)
    repo.add(Category(id="c1", name="Food"))
    repo.flush(True)
    ss.tabs["categories"]["rows"][1][1] = "Edited by hand"
    repo.add(Category(id="c2", name="Fun"))                                       # unsaved bot change
    assert repo.refresh_if_idle() is False and repo.get(Category, "c1").name == "Food"
    repo.flush(True)
    assert repo.refresh_if_idle() and repo.get(Category, "c1").name == "Edited by hand"
    assert repo.get(Category, "c2").name == "Fun"


# ------------------------------------------------------------------------------------------- the whole bot on top of it
def test_bot_footprint_per_message_and_per_setup():
    ss, repo = boot()
    clock = FixedClock(datetime(2026, 10, 18, 9, 0))
    eng = Engine(repo, clock, seed=1)
    btn = lambda rs, label: eng.handle_callback(next(b.data for r in rs for row in r.buttons for b in row if b.label == label))
    msgs = 0

    def say(text):
        nonlocal msgs
        msgs += 1
        out = eng.handle_text(text, update_id=msgs)
        repo.flush(True)                                                          # worst case: a flush after every single message
        return out

    def tap(rs, label):
        nonlocal msgs
        msgs += 1
        out = btn(rs, label)
        repo.flush(True)
        return out
    w0 = ss.writes
    r = say("/start"); r = tap(r, "Confirm"); r = say("482913"); r = say("482913"); r = tap(r, "Check"); r = tap(r, "Keep these")
    r = say("2000"); r = say("Food, 600\nGroceries, 400"); r = say("12000")
    r = say("Cash, cash, 100\nDBS Bank, bank, 5000"); r = tap(r, "Done")
    while any("Step" in x.text for x in r):                                       # skip the remaining modules
        r = tap(r, "Skip")
    setup_writes = ss.writes - w0
    assert setup_writes <= msgs and setup_writes <= 30                            # one request per message; was ~130 writes
    assert eng.settings().pin_hash and len(repo.all(Category)) == 10
    w1 = ss.writes
    for i in range(12):
        say(f"lunch {i + 1} cash")
    assert ss.writes - w1 == 12                                                    # 12 requests (one each), not 60 writes
    assert "processed" in ss.tabs and ss.tabs["processed"]["rows"] == [columns(next(c for c in PERSISTED if c.__table__ == "processed"))]
    # with the production spacing the same burst collapses further
    clock2 = [0.0]
    ss2, repo2 = boot(min_flush_interval=1.5, monotonic=lambda: clock2[0])
    from finbot.seed import demo_world
    demo_world(repo2, clock.now())
    repo2.flush(True)
    w2 = ss2.writes
    eng2 = Engine(repo2, FixedClock(datetime(2026, 10, 18, 9, 0)), seed=1)
    for i in range(12):
        clock2[0] += 0.4
        eng2.handle_text(f"lunch {i + 1} cash", update_id=i)
        repo2.flush()
    repo2.flush(True)
    assert ss2.writes - w2 <= 6 and not repo2.pending_ops


def test_update_ids_are_remembered_in_memory_not_written_to_the_sheet():
    from finbot.seed import demo_world
    ss, repo = boot()
    clock = FixedClock(datetime(2026, 10, 18, 9, 0))
    demo_world(repo, clock.now())
    eng = Engine(repo, clock, seed=1)
    a = eng.handle_text("lunch 8 cash", update_id=5)
    b = eng.handle_text("lunch 8 cash", update_id=5)
    assert a and b == [] and repo.all(Processed) == []
    repo.flush(True)
    assert len(repo.all(Expense)) == 1


def test_stale_questions_expire_from_memory():
    ss, repo = boot()
    clock = FixedClock(datetime(2026, 10, 18, 9, 0))
    eng = Engine(repo, clock, seed=1)
    eng.handle_text("bubble tea 6.2 paylah")
    assert len(repo.all(Pending)) >= 1
    clock.advance(hours=25)
    eng.pend("noop", {})
    assert len(repo.all(Pending)) == 1


# ------------------------------------------------------------------------------------------- schema migration
def test_a_release_that_adds_fields_extends_existing_headers_instead_of_crashing():
    ss, repo = boot()
    tab = ss.tabs["vouchers"]
    tab["rows"][0] = tab["rows"][0][:-1]                                          # pretend the Sheet predates the last field
    _, fresh = make(ss)
    fresh.load_all()                                                              # no SchemaError
    assert fresh.pending_ops == 1 and fresh.flush(True)
    assert ss.tabs["vouchers"]["rows"][0] == columns(next(c for c in PERSISTED if c.__table__ == "vouchers"))


def test_renamed_or_reordered_headers_are_still_refused():
    ss, repo = boot()
    row = ss.tabs["vouchers"]["rows"][0]
    row[0], row[1] = row[1], row[0]
    _, fresh = make(ss)
    with pytest.raises(SchemaError):
        fresh.load_all()


def test_columns_grow_when_a_release_adds_more_fields_than_the_tab_has():
    ss, repo = boot()
    ss.tabs["categories"]["cols"] = 3                                             # an old, narrow tab
    _, repo = make(ss)                                                            # a fresh process learns the real width from the metadata
    repo.ensure_tabs()
    repo.load_all()
    repo.add(Category(id="cX", name="Pets"))
    assert repo.flush(True)                                                       # would be a 400 without column growth
    assert ss.tabs["categories"]["cols"] >= len(columns(Category))
