"""Cloud bots install calmlib without tg_kit. Every send must still go out, unchanged."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

from calmlib.telegram import lev_cards, message_html, service_bot
from calmlib.utils.user_interactions import engines


@pytest.fixture(autouse=True)
def no_kit(monkeypatch):
    monkeypatch.setattr(lev_cards, "tg_kit", None)
    monkeypatch.setattr(lev_cards, "B", None)


class Recorder:
    def __init__(self):
        self.sent = []

    async def send_message(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return "message"

    async def send_file(self, *args, **kwargs):
        self.sent.append((args, kwargs))


class Client(message_html.HTMLMessageClient, Recorder):
    pass


def test_import_survives_without_the_kit(monkeypatch):
    import importlib

    monkeypatch.setitem(sys.modules, "tg_kit", None)
    try:
        assert importlib.reload(lev_cards).tg_kit is None
    finally:
        monkeypatch.undo()
        importlib.reload(lev_cards)


def test_user_client_sends_text_and_captions_unchanged():
    client = Client()
    asyncio.run(client.send_message(1, "**hi** there"))
    asyncio.run(client.send_file(1, "a.png", caption="**cap**"))
    assert client.sent == [((1, "**hi** there"), {}), ((1, "a.png"), {"caption": "**cap**"})]
    assert not hasattr(client, "parse_mode")


def test_service_bot_sends_plain(monkeypatch):
    monkeypatch.setitem(sys.modules, "botspot", None)
    bot = Recorder()
    assert asyncio.run(service_bot.send_message(5, "hello", bot, reply_markup="kb")) == "message"
    assert bot.sent == [((5, "hello"), {"reply_markup": "kb"})]


def test_http_engine_posts_to_the_service(monkeypatch):
    posted = []
    engine = engines.ServiceTelegramHttpEngine(base_url="http://x", chat_id=7)

    async def post(path, payload):
        posted.append((path, payload))

    monkeypatch.setattr(engine, "_post", post)
    monkeypatch.setattr(engines, "_interactions_token", lambda: "token")
    asyncio.run(engine.notify_user("hey"))
    assert posted == [("/notify", {"message": "hey", "chat_id": 7})]


def test_botspot_engine_asks_directly():
    engine = SimpleNamespace(_bot=lambda: pytest.fail("no card without the kit"))

    async def call():
        return "answer"

    assert asyncio.run(engines.BotspotEngine._through_card(engine, call)) == ("answer", None)
