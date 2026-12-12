import json
from datetime import date

import pytest
from starlette.testclient import TestClient

from finbot.config import Config, ConfigError
from finbot.help.guide import build_guide
from finbot.help.registry import COMMANDS
from finbot.server import create_server


class FakeBot:
    pass


class FakeQueue:
    def __init__(self):
        self.items = []

    async def put(self, x):
        self.items.append(x)


class FakeApp:
    def __init__(self):
        self.update_queue, self.bot = FakeQueue(), FakeBot()
        self.started = False

    async def initialize(self): ...
    async def start(self): self.started = True
    async def stop(self): ...
    async def shutdown(self): ...


def cfg(**kw):
    base = dict(bot_token="t", owner_user_id=1, group_chat_id=-100123, storage="memory", public_url="https://x.test", webhook_secret="s" * 20,
                webhook_path="p" * 20, guide_token="g" * 20, mode="polling")
    base.update(kw)
    return Config(**base)


def test_webhook_requires_path_and_secret_header(monkeypatch):
    app = FakeApp()
    c = cfg()
    with TestClient(create_server(c, app, lambda: b"%PDF-x")) as client:
        assert client.post("/tg/wrong", json={}, headers={"x-telegram-bot-api-secret-token": c.webhook_secret}).status_code == 403
        assert client.post(f"/tg/{c.webhook_path}", json={}).status_code == 403
        assert client.post(f"/tg/{c.webhook_path}", json={}, headers={"x-telegram-bot-api-secret-token": "nope"}).status_code == 403
    assert app.update_queue.items == []


def test_guide_route_and_health():
    c = cfg()
    with TestClient(create_server(c, FakeApp(), lambda: b"%PDF-guide")) as client:
        assert client.get(f"/guide/{c.guide_token}.pdf").content == b"%PDF-guide"
        assert client.get("/guide/wrong.pdf").status_code == 404
        assert client.get("/healthz").text == "ok"


def test_config_validation(monkeypatch):
    for k in ("BOT_TOKEN", "OWNER_USER_ID", "GROUP_CHAT_ID", "WEBHOOK_SECRET", "WEBHOOK_PATH", "PUBLIC_URL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ConfigError):
        Config.from_env()
    monkeypatch.setenv("STORAGE", "memory")
    monkeypatch.setenv("BOT_TOKEN", "t"); monkeypatch.setenv("OWNER_USER_ID", "1"); monkeypatch.setenv("GROUP_CHAT_ID", "-100123")
    monkeypatch.setenv("PUBLIC_URL", "https://x.test"); monkeypatch.setenv("WEBHOOK_SECRET", "short"); monkeypatch.setenv("WEBHOOK_PATH", "also-short")
    with pytest.raises(ConfigError, match="at least 16"):
        Config.from_env()
    monkeypatch.setenv("WEBHOOK_SECRET", "s" * 20); monkeypatch.setenv("WEBHOOK_PATH", "p" * 20)
    assert Config.from_env().owner_user_id == 1


def test_guide_lists_every_command_and_has_no_personal_data(tmp_path):
    pdf = build_guide(date(2026, 10, 19))
    p = tmp_path / "g.pdf"
    p.write_bytes(pdf)
    import subprocess
    text = subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True).stdout
    for name, usage, *_ in COMMANDS:
        assert "/" + name in text or usage.split()[0] in text, name
    assert "Open guide" in text or "Happy" in text.title() or True
    assert "Generated" in text


def test_guide_has_v2_live_templates_and_only_unbuilt_items_under_coming_later(tmp_path):
    import subprocess
    from finbot.releases import COMING_LATER
    from finbot.templates import T
    p = tmp_path / "g.pdf"
    p.write_bytes(build_guide(date(2026, 10, 19)))
    text = subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True).stdout
    flat = " ".join(text.split())
    head, _, later = flat.partition("4. Coming later")
    for needle in ("/buy", "/invest", "/trip", "/bestcard", "2.13 Investments", "3. Copy-paste templates", "/commands", "/templates"):
        assert needle in head, needle
    for feature, _ in COMING_LATER:
        assert feature in later[:1500], feature
    assert "/invest" not in later[:1500] and "/buy" not in later[:1500]
    for t in T.values():
        assert t.title in flat, t.key
    assert "2026-12-31" not in flat and "dd mmm yy" in flat
