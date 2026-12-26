"""JSON-cache follow-up counts. Real cache, fictional Telethon, no session.

Run:
  PYTHONPATH=. python -m pytest calmlib/telegram/tests/test_json_cache_followup.py -q
"""

import asyncio
import json
from datetime import datetime, timezone

import pytest
from telethon.helpers import TotalList
from telethon.tl import types
from telethon.tl.patched import Message

import calmlib.telegram.telegram_downloader as downloader_mod
from calmlib.telegram.telegram_cache import TelegramCache
from calmlib.telegram.telegram_downloader import TelegramDownloader
from calmlib.utils.utils import Singleton

pytestmark = pytest.mark.asyncio

T0 = datetime(2026, 9, 17, 12, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 9, 18, 12, 0, tzinfo=timezone.utc)
EMPTY_ROW_SHA = "4b1d10f7aa73d77813d03602eac370e68d410d4bef3e417f03e704e1bdcb9359"


class Entity:
    def __init__(self, chat_id, title):
        self.id = chat_id
        self.title = title
        self.participants_count = 1
        self.creator = False


class Dialog:
    def __init__(self, chat_id, title, when=T0):
        self.entity = Entity(chat_id, title)
        self.date = when


class RecordingBar:
    instances = []

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.n = 0
        self.closed = False
        RecordingBar.instances.append(self)

    def set_description(self, *args, **kwargs):
        return None

    def update(self, n=1):
        self.n += n

    def close(self):
        self.closed = True


class RefusingTqdm:
    def __init__(self, *args, **kwargs):
        raise AssertionError(f"outer tqdm constructed: args={args!r} kwargs={kwargs!r}")


class CM:
    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, *args):
        return False


def message(message_id, when, text=""):
    return Message(
        id=message_id,
        peer_id=types.PeerUser(user_id=1),
        date=when,
        message=text,
        out=False,
        views=0,
        forwards=0,
    )


class Server:
    """Fake Telegram server. Messages are yielded newest first."""

    def __init__(self):
        self.rows = {}
        self.totals = {}
        self.fail = {}
        self.hold_gate = None
        self.hold_ids = set()
        self.block_release = None
        self.entered = asyncio.Event()
        self.iter_calls = []
        self.get_messages_calls = []
        self.active = 0
        self.max_active = 0

    async def get_dialogs(self):
        raise AssertionError("get_dialogs")

    async def get_messages(self, chat_id, limit=None):
        self.get_messages_calls.append(chat_id)
        found = TotalList()
        found.total = self.totals.get(chat_id, len(self.rows.get(chat_id, [])))
        return found

    def iter_messages(self, chat_id, limit=None, **kwargs):
        leaked = {"concurrency", "progress", "enable_tqdm"} & set(kwargs)
        if leaked:
            raise AssertionError(leaked)
        rows = sorted(
            self.rows.get(chat_id, []), key=lambda row: row.date, reverse=True
        )
        offset_date = kwargs.get("offset_date")
        if offset_date is not None and kwargs.get("reverse"):
            rows = [row for row in rows if row.date >= offset_date]
        elif offset_date is not None:
            rows = [row for row in rows if row.date < offset_date]
        if limit is not None:
            rows = rows[:limit]
        return self._iter(chat_id, rows)

    async def _iter(self, chat_id, rows):
        self.iter_calls.append(chat_id)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.hold_gate is not None:
                if self.active >= self.hold_gate:
                    self.entered.set()
                await self.block_release.wait()
            if chat_id in self.hold_ids:
                self.entered.set()
                await self.block_release.wait()
            await asyncio.sleep(0)
            if chat_id in self.fail:
                raise self.fail[chat_id]
            for row in rows:
                yield row
        finally:
            self.active -= 1


def build(root, server, dialogs):
    cache = object.__new__(TelegramCache)
    cache._root_path = root
    cache.mongo_enabled = False
    cache.enable_tqdm = False
    cache._dialogs = {dialog.entity.id: dialog for dialog in dialogs}
    cache._migration_map = {}
    cache._migrated_chat_ids = set()
    cache._newest_message_call_count = 0
    cache._client_verified = True
    cache._entity_cache = {}
    cache._user_id = 1
    cache.telethon_account = "fictional"
    cache._telethon_client_cm = CM(server)

    async def get_raw_dialogs():
        return list(dialogs)

    cache.get_raw_dialogs = get_raw_dialogs
    return cache


def saved(root, chat_id):
    path = root / f"messages_{chat_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def sha(root, chat_id):
    path = root / f"messages_{chat_id}.json"
    if not path.exists():
        return None
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def _isolated():
    Singleton._instances.pop(TelegramDownloader, None)
    Singleton._instances.pop(TelegramCache, None)
    RecordingBar.instances = []
    yield
    Singleton._instances.pop(TelegramDownloader, None)
    Singleton._instances.pop(TelegramCache, None)


async def test_second_sync_does_not_recount_the_saved_empty_row(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RecordingBar)
    dialog = Dialog(801, "Fictional empty")
    server = Server()
    server.rows[801] = [message(11, T0)]
    cache = build(tmp_path, server, [dialog])
    downloader = TelegramDownloader(cache=cache)

    first = await downloader.download_all_chats(only_outdated=False, progress=False)
    assert first["total_new_messages"] == 1
    assert first["errors"] == 0
    assert sha(tmp_path, 801) == EMPTY_ROW_SHA
    row = saved(tmp_path, 801)[0]
    assert row["message"] == ""
    assert row["views"] == 0
    assert "out" not in row
    assert server.iter_calls == [801]
    iters = len(server.iter_calls)
    gets = len(server.get_messages_calls)

    second = await downloader.download_all_chats()
    assert second == {
        "total_chats": 0,
        "processed_chats": 0,
        "total_new_messages": 0,
        "errors": 0,
        "skipped": 0,
    }
    assert server.iter_calls == [801]
    assert len(server.iter_calls) == iters
    assert len(server.get_messages_calls) == gets
    assert sha(tmp_path, 801) == EMPTY_ROW_SHA
    assert saved(tmp_path, 801)[0]["message"] == ""
    assert RecordingBar.instances == []

    forced = await downloader.download_all_chats(only_outdated=False, progress=False)
    assert forced == {
        "total_chats": 1,
        "processed_chats": 1,
        "total_new_messages": 0,
        "errors": 0,
        "skipped": 1,
    }
    assert len(server.iter_calls) == iters
    assert sha(tmp_path, 801) == EMPTY_ROW_SHA


async def test_larger_server_total_is_not_a_chat_error(tmp_path):
    dialog = Dialog(801, "Fictional short")
    server = Server()
    server.rows[801] = [message(11, T0)]
    cache = build(tmp_path, server, [dialog])
    downloader = TelegramDownloader(cache=cache)
    await downloader.download_all_chats(only_outdated=False, progress=False)
    before = sha(tmp_path, 801)
    server.totals[801] = 5
    gets = len(server.get_messages_calls)

    stats = await downloader.download_all_chats(only_outdated=False, progress=False)
    assert stats == {
        "total_chats": 1,
        "processed_chats": 1,
        "total_new_messages": 0,
        "errors": 0,
        "skipped": 1,
    }
    assert sha(tmp_path, 801) == before
    assert [row["id"] for row in saved(tmp_path, 801)] == [11]
    assert saved(tmp_path, 801)[0]["message"] == ""
    assert len(server.get_messages_calls) > gets
    assert server.iter_calls == [801]


async def test_appended_message_counts_only_the_new_id(tmp_path):
    dialog = Dialog(801, "Fictional append")
    server = Server()
    server.rows[801] = [message(11, T0)]
    cache = build(tmp_path, server, [dialog])
    downloader = TelegramDownloader(cache=cache)
    await downloader.download_all_chats(progress=False)
    server.rows[801] = [message(11, T0), message(12, T1, text="appended")]
    server.totals[801] = 9
    dialog.date = T1

    stats = await downloader.download_all_chats(progress=False)
    assert stats["total_new_messages"] == 1
    assert stats["errors"] == 0
    assert stats["processed_chats"] == 1
    rows = saved(tmp_path, 801)
    assert [row["id"] for row in rows] == [12, 11]
    by_id = {row["id"]: row for row in rows}
    assert by_id[11]["message"] == ""
    assert by_id[11]["views"] == 0
    assert "out" not in by_id[11]
    assert by_id[12]["message"] == "appended"
    assert server.iter_calls == [801, 801]

    again = await downloader.download_all_chats()
    assert again["total_new_messages"] == 0
    assert again["errors"] == 0
    assert [row["id"] for row in saved(tmp_path, 801)] == [12, 11]


async def test_empty_json_file_fetches_without_a_mongo_range(tmp_path):
    dialog = Dialog(801, "Fictional blank file")
    server = Server()
    server.rows[801] = [message(11, T0)]
    (tmp_path / "messages_801.json").write_text("[]", encoding="utf-8")
    cache = build(tmp_path, server, [dialog])
    downloader = TelegramDownloader(cache=cache)

    stats = await downloader.download_all_chats(progress=False)
    assert stats == {
        "total_chats": 1,
        "processed_chats": 1,
        "total_new_messages": 1,
        "errors": 0,
        "skipped": 0,
    }
    assert [row["id"] for row in saved(tmp_path, 801)] == [11]
    assert saved(tmp_path, 801)[0]["message"] == ""


async def test_one_chat_error_keeps_the_other_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RecordingBar)
    dialogs = [Dialog(900 + i, f"Fictional chat {i}") for i in range(5)]
    server = Server()
    server.rows[900] = [message(1, T0), message(2, T1)]
    dialogs[0].date = T1
    server.rows[901] = [message(3, T0)]
    server.fail[901] = RuntimeError("fictional chat 901 failed")
    server.rows[902] = [message(4, T0)]
    server.rows[903] = []
    server.rows[904] = [message(5, T0, text="kept")]
    server.hold_gate = 5
    server.block_release = asyncio.Event()
    cache = build(tmp_path, server, dialogs)
    downloader = TelegramDownloader(cache=cache)

    async def release():
        await server.entered.wait()
        assert server.active == 5
        server.block_release.set()

    releaser = asyncio.create_task(release())
    stats = await downloader.download_all_chats(concurrency=5, progress=True)
    await releaser

    assert stats == {
        "total_chats": 5,
        "processed_chats": 4,
        "total_new_messages": 4,
        "errors": 1,
        "skipped": 1,
    }
    assert server.max_active == 5
    assert saved(tmp_path, 901) is None
    assert [row["id"] for row in saved(tmp_path, 900)] == [2, 1]
    assert saved(tmp_path, 902)[0]["message"] == ""
    assert saved(tmp_path, 903) == []
    assert saved(tmp_path, 904)[0]["message"] == "kept"
    bar = RecordingBar.instances[0]
    assert bar.kwargs["total"] == 5
    assert bar.n == 5
    assert bar.closed is True
    assert cache.enable_tqdm is False


async def test_cancellation_keeps_the_finished_chat(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RecordingBar)
    dialogs = [Dialog(801, "Fictional first"), Dialog(802, "Fictional held")]
    server = Server()
    server.rows[801] = [message(11, T0)]
    server.rows[802] = [message(21, T0, text="held")]
    server.hold_ids.add(802)
    server.block_release = asyncio.Event()
    cache = build(tmp_path, server, dialogs)
    downloader = TelegramDownloader(cache=cache)

    run = asyncio.create_task(downloader.download_all_chats(progress=True))
    await asyncio.wait_for(server.entered.wait(), timeout=2)
    assert saved(tmp_path, 801)[0]["message"] == ""
    assert saved(tmp_path, 802) is None
    assert RecordingBar.instances[0].closed is False

    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run

    assert RecordingBar.instances[0].closed is True
    assert RecordingBar.instances[0].n == 1
    assert saved(tmp_path, 801)[0]["id"] == 11
    assert saved(tmp_path, 802) is None
    calls = list(server.iter_calls)
    server.block_release.set()
    await asyncio.sleep(0)
    assert server.iter_calls == calls
    assert cache.enable_tqdm is False


async def test_concurrent_five_then_second_sync_is_zero(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RecordingBar)
    dialogs = [Dialog(910 + i, f"Fictional pool {i}") for i in range(5)]
    server = Server()
    for index, dialog in enumerate(dialogs):
        server.rows[dialog.entity.id] = [message(100 + index, T0, text=f"m{index}")]
    server.hold_gate = 5
    server.block_release = asyncio.Event()
    cache = build(tmp_path, server, dialogs)
    downloader = TelegramDownloader(cache=cache)

    async def release():
        await server.entered.wait()
        assert server.active == 5
        server.block_release.set()

    releaser = asyncio.create_task(release())
    first = await downloader.sync_all(concurrency=5, progress=True)
    await releaser
    assert first["total_new_messages"] == 5
    assert first["errors"] == 0
    assert first["processed_chats"] == 5
    assert server.max_active == 5
    hashes = {dialog.entity.id: sha(tmp_path, dialog.entity.id) for dialog in dialogs}
    assert all(hashes.values())
    assert RecordingBar.instances[0].closed is True
    assert RecordingBar.instances[0].n == 5

    second = await downloader.download_all_chats()
    assert second["total_new_messages"] == 0
    assert second["errors"] == 0
    assert second["total_chats"] == 0
    assert {
        dialog.entity.id: sha(tmp_path, dialog.entity.id) for dialog in dialogs
    } == hashes
    assert len(server.iter_calls) == 5


async def test_default_concurrency_is_serial_and_quiet(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RefusingTqdm)
    dialogs = [Dialog(801, "Fictional one"), Dialog(802, "Fictional two")]
    server = Server()
    server.rows[801] = [message(11, T0)]
    server.rows[802] = [message(12, T0)]
    cache = build(tmp_path, server, dialogs)
    downloader = TelegramDownloader(cache=cache)

    stats = await downloader.download_all_chats(progress=False)
    assert stats["total_new_messages"] == 2
    assert stats["errors"] == 0
    assert server.max_active == 1
    assert server.iter_calls == [801, 802]
    assert cache.enable_tqdm is False
    assert RecordingBar.instances == []
