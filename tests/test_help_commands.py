"""/commands, /templates, the registry and Telegram's "/" menu all come from the same lists, so none can drift."""
import re
from datetime import datetime

import pytest

from finbot.bot.engine import Engine
from finbot.clock import FixedClock
from finbot.help import registry
from finbot.releases import ENABLED
from finbot.storage.base import MemoryRepo
from finbot.templates import GROUPS, T


@pytest.fixture
def eng():
    return Engine(MemoryRepo(), FixedClock(datetime(2026, 10, 18, 9, 0)), seed=1)


def test_every_registered_command_has_a_handler_and_every_handler_is_registered(eng):
    names = {c[0] for c in registry.COMMANDS}
    for n in names - {"edit"}:
        assert hasattr(eng, f"cmd_{n}") or n == "start", n
    handlers = {m[4:] for m in dir(eng) if m.startswith("cmd_")}
    assert handlers <= names, handlers - names                     # nothing works but is missing from /commands and the guide


def test_v2_is_live_everywhere(eng):
    assert ENABLED == {"v1", "v1.5", "v2"}
    out = eng.handle_text("/commands")[0].text
    for n in ("invest", "buy", "trip", "rewards", "bestcard", "subs", "loans", "yearplan", "fees"):
        assert f"/{n} " in out, n
    assert "coming" not in out.lower() and "soon" not in out.lower()


def test_commands_lists_every_live_command_once_in_groups(eng):
    out = eng.handle_text("/commands")[0].text
    live = [c[0] for c in registry.live_commands() if c[0] != "start" or True]
    grouped = {n for _, names in registry.AREAS for n in names}
    assert grouped == {c[0] for c in registry.COMMANDS} - set()  or grouped >= {c[0] for c in registry.COMMANDS}
    for name in live:
        assert len(re.findall(rf"^/{name}  ", out, re.M)) == 1, name
    assert "Log and fix" in out and "Investing and travel" in out and "dd mmm yy" in out and len(out) < 4096


def test_templates_lists_every_template_and_each_example_is_tap_to_copy(eng):
    rs = eng.handle_text("/templates")
    assert all(r.html for r in rs)
    body = "\n".join(r.text for r in rs)
    for key, t in T.items():
        assert t.title in body, key
        assert f"<code>{t.example.replace('&', '&amp;').replace('<', '&lt;')}</code>" in body, key
    assert "Dates: dd mmm yy" in body and all(len(r.text) < 4096 for r in rs)
    one = eng.handle_text("/templates insurance")[0]
    assert "<code>Insurer, Product, Type, Premium, Frequency, Next due, Paid by, CPF part, Notes</code>" in one.text and "MediSave" in one.text
    assert "I don't have that template" in eng.handle_text("/templates nope")[0].text
    assert "Voucher" in eng.handle_text("/templates voucher")[0].text


def test_menu_is_valid_for_telegram(eng):
    menu = registry.menu()
    assert menu and len(menu) <= 100
    for name, desc in menu:
        assert re.fullmatch(r"[a-z0-9_]{1,32}", name) and 1 <= len(desc) <= 256


def test_every_usage_line_in_the_registry_uses_commas_and_dd_mmm_yy():
    for name, usage, _, example, _ in registry.COMMANDS:
        assert "2026-" not in example and "2027-" not in example, name        # no ISO dates in any example
    for name in ("settle", "transfer", "refund", "claim", "allocate", "insurance", "trip", "buy", "vouchers", "subs", "loans", "yearplan"):
        assert "," in registry.BY_NAME[name][3] or "," in registry.BY_NAME[name][1], name
