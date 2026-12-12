"""Google Sheets repository (production storage), built around Google's quota.

Google allows about 60 read and 60 write requests per minute per user per project, and a batch
request counts as ONE request however many cells it touches. So this class:

  * creates every tab in one batch and checks every header in the same single read that loads the data
    (startup is ~3 requests however many tabs there are);
  * keeps the whole Sheet in memory and answers every read from there (no reads while the bot runs);
  * is write-behind: add/update/delete only change memory and queue the row; `flush()` sends ALL queued
    rows in one `values:batchUpdate` request. Writes to the same row coalesce, requests are spaced by
    `min_flush_interval`, and a failed flush keeps the queue for the next attempt (nothing is lost);
  * never deletes or shifts rows: a delete blanks the row, so queued row numbers stay valid;
  * keeps `ephemeral` entities (pending button callbacks, half-answered questions) in memory only;
  * re-reads the Sheet only when there is nothing waiting to be written (`refresh_if_idle`), so manual
    edits show up without ever overwriting unsaved bot changes.

Cells are written as RAW text, so Sheets never reinterprets a date, a number or a leading '=' or '+'.
A header that is only MISSING trailing columns (a release added fields) is extended automatically; a renamed or reordered
header still raises `SchemaError`. Last write wins; one bot, one user.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from typing import Callable

from gspread.exceptions import APIError

from ..domain.models import ALL_ENTITIES
from .codec import columns, from_row, to_row

log = logging.getLogger(__name__)

GRID_ROWS = 1000        # rows a new tab starts with; grown automatically when the data needs more
CHUNK = 400             # ranges per batch request (each request stays far below the payload limit)


class SchemaError(RuntimeError):
    pass


def _persisted() -> list:
    return [c for c in ALL_ENTITIES if not getattr(c, "__ephemeral__", False)]


class SheetsRepo:
    def __init__(self, spreadsheet, *, max_retries: int = 7, min_flush_interval: float = 1.5,
                 reload_interval: float = 300.0, monotonic: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._ss = spreadsheet
        self._max_retries, self._min_interval, self._reload_interval = max_retries, min_flush_interval, reload_interval
        self._mono, self._sleep = monotonic, sleep
        self._lock = threading.RLock()                 # guards the cache and the queue
        self._flush_lock = threading.Lock()            # one flusher at a time
        self._cache: dict[str, dict[str, object]] = {}
        self._rowno: dict[str, dict[str, int]] = {}
        self._nrows: dict[str, int] = {}               # last used row number in each tab, header included
        self._queue: dict[tuple[str, int], list[str]] = {}
        self._mem: dict[str, dict[str, object]] = {}   # ephemeral entities
        self._sheet_id: dict[str, int] = {}
        self._grid: dict[str, int] = {}
        self._gridcols: dict[str, int] = {}
        self._loaded = False
        self._last_flush = float("-inf")
        self._last_load = float("-inf")

    # ---- construction -----------------------------------------------------
    @classmethod
    def from_service_account(cls, credentials_json: dict, sheet_id: str, **kw) -> "SheetsRepo":
        import gspread
        gc = gspread.service_account_from_dict(credentials_json)
        return cls(gc.open_by_key(sheet_id), **kw)

    # ---- retry wrapper ----------------------------------------------------
    def _with_retry(self, fn: Callable, *args, **kwargs):
        """Retry quota and server errors with growing waits (2, 4, 8, 16, 30, 30 s: about a minute and a half,
        which outlasts one quota window)."""
        delay = 2.0
        for attempt in range(self._max_retries):
            try:
                return fn(*args, **kwargs)
            except APIError as e:
                status = getattr(e.response, "status_code", 0)
                if status in (429, 500, 502, 503) and attempt < self._max_retries - 1:
                    log.warning("Sheets returned %s; retrying in %.0fs (attempt %d)", status, delay, attempt + 1)
                    self._sleep(delay)
                    delay = min(delay * 2, 30)
                    continue
                raise

    # ---- startup: tabs, then ONE read for everything ----------------------------
    def _absorb_meta(self, meta) -> None:
        for sh in meta.get("sheets", []):
            p = sh["properties"]
            self._sheet_id[p["title"]] = p["sheetId"]
            self._grid[p["title"]] = p.get("gridProperties", {}).get("rowCount", GRID_ROWS)
            self._gridcols[p["title"]] = p.get("gridProperties", {}).get("columnCount", 26)

    def ensure_tabs(self) -> None:
        """Create any missing tab and its header: one metadata read, then at most two write requests in total."""
        self._absorb_meta(self._with_retry(self._ss.fetch_sheet_metadata))
        missing = [c for c in _persisted() if c.__table__ not in self._sheet_id]
        if not missing:
            return
        body = {"requests": [{"addSheet": {"properties": {"title": c.__table__, "gridProperties": {"rowCount": GRID_ROWS, "columnCount": max(len(columns(c)), 6)}}}} for c in missing]}
        resp = self._with_retry(self._ss.batch_update, body)
        for c, rep in zip(missing, resp["replies"]):
            props = rep["addSheet"]["properties"]
            self._sheet_id[c.__table__] = props["sheetId"]
            self._grid[c.__table__] = props.get("gridProperties", {}).get("rowCount", GRID_ROWS)
            self._gridcols[c.__table__] = props.get("gridProperties", {}).get("columnCount", max(len(columns(c)), 6))
        data = [{"range": f"'{c.__table__}'!A1", "values": [columns(c)]} for c in missing]
        self._with_retry(self._ss.values_batch_update, {"valueInputOption": "RAW", "data": data})

    def load_all(self) -> None:
        """Read every tab in one request, check every header, fill the cache. Raises SchemaError if a header was edited."""
        tables = _persisted()
        resp = self._with_retry(self._ss.values_batch_get, [f"'{c.__table__}'" for c in tables])
        cache, rowno, nrows, heal, migrate = {}, {}, {}, [], []
        for c, block in zip(tables, resp["valueRanges"]):
            values = block.get("values", [])
            expected = columns(c)
            header = values[0] if values else []
            if not any(h for h in header):             # a tab whose header never got written (half-created)
                heal.append(c)
                values = [expected]
            elif header[: len(expected)] != expected:
                h = list(header)
                while h and h[-1] == "":
                    h.pop()
                if len(h) < len(expected) and expected[: len(h)] == h:      # a release appended fields: extend the header
                    migrate.append(c)
                    values = [expected] + values[1:]
                    log.warning("Tab '%s' is missing %d new column(s); adding them", c.__table__, len(expected) - len(h))
                else:
                    raise SchemaError(f"Tab '{c.__table__}' header is {header[:len(expected)]}, expected {expected}. "
                                      "Fix the header row before the bot writes anything.")
            objs, rn = {}, {}
            for i, row in enumerate(values[1:], start=2):
                if not any(row):                       # blank rows are deleted records; skip them, never reuse them
                    continue
                o = from_row(c, row)
                objs[o.id], rn[o.id] = o, i
            cache[c.__table__], rowno[c.__table__], nrows[c.__table__] = objs, rn, max(len(values), 1)
        with self._lock:
            self._cache, self._rowno, self._nrows, self._loaded = cache, rowno, nrows, True
            for c in heal + migrate:
                self._queue[(c.__table__, 1)] = columns(c)
            self._last_load = self._mono()

    def verify_schema(self) -> None:
        """Header check. It is part of the single load, so this costs nothing extra once loaded."""
        self._ensure_loaded()

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.load_all()

    def refresh_if_idle(self) -> bool:
        """Re-read the Sheet (one request) so manual edits show up, but only when nothing is waiting to be written."""
        with self._lock:
            if not self._loaded or self._queue or self._mono() - self._last_load < self._reload_interval:
                return False
        self.load_all()
        return True

    @property
    def pending_ops(self) -> int:
        return len(self._queue)

    # ---- Repo API: memory first, queue the write ---------------------------
    @staticmethod
    def _eph(cls) -> bool:
        return bool(getattr(cls, "__ephemeral__", False))

    def _tab(self, cls) -> dict[str, object]:
        if self._eph(cls):
            return self._mem.setdefault(cls.__table__, {})
        self._ensure_loaded()
        return self._cache[cls.__table__]

    def add(self, obj):
        cls, t = type(obj), type(obj).__table__
        with self._lock:
            tab = self._tab(cls)
            if obj.id in tab:
                raise ValueError(f"duplicate id {obj.id}")
            tab[obj.id] = copy.deepcopy(obj)
            if not self._eph(cls):
                row = self._nrows[t] + 1
                self._nrows[t] = row
                self._rowno[t][obj.id] = row
                self._queue[(t, row)] = to_row(obj)
        return obj

    def get(self, cls, id):
        with self._lock:
            o = self._tab(cls).get(id)
            return copy.deepcopy(o) if o is not None else None

    def all(self, cls):
        with self._lock:
            return [copy.deepcopy(o) for o in self._tab(cls).values()]

    def find(self, cls, pred=None, **eq):
        with self._lock:
            return [copy.deepcopy(o) for o in self._tab(cls).values()
                    if all(getattr(o, k) == v for k, v in eq.items()) and (pred is None or pred(o))]

    def update(self, obj):
        cls, t = type(obj), type(obj).__table__
        with self._lock:
            tab = self._tab(cls)
            if obj.id not in tab:
                raise KeyError(obj.id)
            tab[obj.id] = copy.deepcopy(obj)
            if not self._eph(cls):
                self._queue[(t, self._rowno[t][obj.id])] = to_row(obj)
        return obj

    def delete(self, cls, id):
        t = cls.__table__
        with self._lock:
            tab = self._tab(cls)
            if id not in tab:
                return
            del tab[id]
            if not self._eph(cls):
                row = self._rowno[t].pop(id)
                self._queue[(t, row)] = [""] * len(columns(cls))      # blank the row; nothing below it moves

    def upsert(self, obj):
        return self.update(obj) if self.get(type(obj), obj.id) is not None else self.add(obj)

    # ---- the write-behind flush -----------------------------------------------
    def flush(self, force: bool = False) -> bool:
        """Send everything queued, in as few requests as possible. True when the queue is empty afterwards.

        Safe to call often: requests are spaced by `min_flush_interval` (unless forced), so the Sheets
        quota is never approached. If a request fails after its retries the rows stay queued.
        """
        with self._flush_lock:
            with self._lock:
                if not self._queue:
                    return True
                if not force and self._mono() - self._last_flush < self._min_interval:
                    return False
                batch = list(self._queue.items())
            sent = self._send(batch)
            with self._lock:
                for key, cells in batch[:sent]:
                    if self._queue.get(key) == cells:           # a newer write to the same row stays queued
                        del self._queue[key]
                if sent:
                    self._last_flush = self._mono()
                return not self._queue

    def _send(self, batch: list[tuple[tuple[str, int], list[str]]]) -> int:
        """Returns how many leading items were written."""
        sent = 0
        try:
            need_rows: dict[str, int] = {}
            need_cols: dict[str, int] = {}
            for (t, row), cells in batch:
                need_rows[t] = max(need_rows.get(t, 0), row)
                need_cols[t] = max(need_cols.get(t, 0), len(cells))
            if any(t not in self._sheet_id for t in need_rows):
                self._absorb_meta(self._with_retry(self._ss.fetch_sheet_metadata))
            reqs = []
            for t in need_rows:
                props, flds = {}, []
                if need_rows[t] > self._grid.get(t, 0):
                    props["rowCount"] = need_rows[t] + GRID_ROWS
                    flds.append("gridProperties.rowCount")
                if need_cols[t] > self._gridcols.get(t, 0):
                    props["columnCount"] = need_cols[t] + 4
                    flds.append("gridProperties.columnCount")
                if props:
                    reqs.append({"updateSheetProperties": {"properties": {"sheetId": self._sheet_id[t], "gridProperties": props}, "fields": ",".join(flds)}})
                    self._grid[t] = props.get("rowCount", self._grid.get(t, 0))
                    self._gridcols[t] = props.get("columnCount", self._gridcols.get(t, 0))
            if reqs:
                self._with_retry(self._ss.batch_update, {"requests": reqs})
            for i in range(0, len(batch), CHUNK):
                chunk = batch[i:i + CHUNK]
                data = [{"range": f"'{t}'!A{row}", "values": [cells]} for (t, row), cells in chunk]
                self._with_retry(self._ss.values_batch_update, {"valueInputOption": "RAW", "data": data})
                sent += len(chunk)
        except Exception:
            log.exception("Sheets flush failed; %d row(s) stay queued and will be retried", len(batch) - sent)
        return sent
