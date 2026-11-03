"""Bounded pool on TelegramDownloader. Fake cache only: no session, no Mongo, no Telegram.

Run:
  python -m pytest calmlib/telegram/tests/test_downloader_concurrency.py -q
  python -m calmlib.telegram.tests.test_downloader_concurrency
"""

import asyncio
from collections import Counter
from datetime import datetime, timezone

import pytest

import calmlib.telegram.telegram_downloader as downloader_mod
from calmlib.telegram.telegram_downloader import TelegramDownloader
from calmlib.utils.utils import Singleton

pytestmark = pytest.mark.asyncio

T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)
T1 = datetime(2026, 5, 31, tzinfo=timezone.utc)


class Entity:
    def __init__(self, chat_id, title, participants=10, creator=True):
        self.id = chat_id
        self.title = title
        self.participants_count = participants
        self.creator = creator


class Dialog:
    def __init__(self, entity, when=T1):
        self.entity = entity
        self.date = when


class FakeCache:
    """Stand-in for TelegramCache. Records calls. Never opens a client or a database."""

    def __init__(self, dialogs):
        self.dialogs = list(dialogs)
        self.client = object()
        self.mongo_enabled = True
        self._enable_tqdm = True
        self.enable_tqdm_writes = 0
        self.client_lookups = 0
        self.calls = []
        self.active = 0
        self.max_active = 0
        self.fail = {}
        self.added = {}
        self.stored = {}
        self.block_release = None
        self.hold_gate = None
        self.entered = asyncio.Event()

    @property
    def enable_tqdm(self):
        return self._enable_tqdm

    @enable_tqdm.setter
    def enable_tqdm(self, value):
        self.enable_tqdm_writes += 1
        self._enable_tqdm = value

    async def get_telethon_client(self):
        self.client_lookups += 1
        return self.client

    async def get_raw_dialogs(self):
        return list(self.dialogs)

    async def _has_cached_messages(self, chat_id):
        return chat_id in self.stored

    async def _get_message_range(self, chat_id):
        return self.stored.get(chat_id, (None, None, 0))

    async def get_raw_messages(self, chat_id, limit=None, **kwargs):
        self.calls.append({"chat_id": chat_id, "limit": limit, "kwargs": dict(kwargs)})
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        if self.hold_gate is not None and self.active >= self.hold_gate:
            self.entered.set()
        try:
            if self.block_release is not None:
                await self.block_release.wait()
            else:
                await asyncio.sleep(0)
            if chat_id in self.fail:
                raise self.fail[chat_id]
            extra = self.added.get(chat_id, 0)
            previous = self.stored.get(chat_id, (T0, T0, 0))
            dialog = next(d for d in self.dialogs if d.entity.id == chat_id)
            caught_up = dialog.date or T1
            self.stored[chat_id] = (previous[0], caught_up, previous[2] + extra)
            return [object()] * extra
        finally:
            self.active -= 1


class RecordingBar:
    """Outer-bar spy. __init__ means the downloader constructed tqdm."""

    instances = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.n = 0
        self.closed = False
        self.descriptions = []
        RecordingBar.instances.append(self)

    def set_description(self, desc, *args, **kwargs):
        self.descriptions.append(desc)

    def update(self, n=1):
        self.n += n

    def close(self):
        self.closed = True

    def __iter__(self):
        raise AssertionError("outer bar iterated dialogs; pool would be unbounded")


class RefusingTqdm:
    def __init__(self, *args, **kwargs):
        raise AssertionError(f"outer tqdm constructed: args={args!r} kwargs={kwargs!r}")


def _dialogs(n):
    return [Dialog(Entity(1000 + i, f"Fictional chat {i}")) for i in range(n)]


def _worker_tasks():
    return [
        task
        for task in asyncio.all_tasks()
        if task.get_name().startswith("telegram-downloader") and not task.done()
    ]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    Singleton._instances.pop(TelegramDownloader, None)
    RecordingBar.instances = []

    class Refuse:
        def __init__(self, *args, **kwargs):
            raise AssertionError(f"constructed {type(self)} {args!r} {kwargs!r}")

    monkeypatch.setattr(downloader_mod, "TelegramClient", Refuse)
    monkeypatch.setattr(downloader_mod, "TelegramCache", Refuse)
    yield
    Singleton._instances.pop(TelegramDownloader, None)


async def test_parallel_five_and_default_one_use_the_same_cache():
    cache = FakeCache(_dialogs(10))
    for dialog in cache.dialogs:
        cache.added[dialog.entity.id] = 1
    cache.hold_gate = 5
    cache.block_release = asyncio.Event()
    downloader = TelegramDownloader(cache=cache)
    client = await downloader.get_telethon_client()
    lookups = cache.client_lookups

    run = asyncio.create_task(
        downloader.sync_all(only_outdated=False, concurrency=5, progress=False)
    )
    await asyncio.wait_for(cache.entered.wait(), timeout=2)
    assert cache.active == 5
    assert cache.max_active == 5
    assert len(cache.calls) == 5
    assert len(_worker_tasks()) == 5
    assert cache.enable_tqdm_writes == 0
    assert downloader.cache is cache

    cache.block_release.set()
    stats = await run
    assert stats["total_chats"] == 10
    assert stats["processed_chats"] == 10
    assert stats["errors"] == 0
    assert stats["total_new_messages"] == 10
    assert stats["skipped"] == 0
    assert cache.max_active == 5
    assert cache.active == 0
    assert Counter(call["chat_id"] for call in cache.calls) == {
        dialog.entity.id: 1 for dialog in cache.dialogs
    }
    assert all(call["kwargs"] == {} for call in cache.calls)
    assert cache.client_lookups == lookups
    assert await downloader.get_telethon_client() is client
    assert cache.enable_tqdm is True and cache.enable_tqdm_writes == 0

    # concurrency 5 with only two selected dialogs still does not open five workers
    cache.dialogs = cache.dialogs[:2]
    cache.calls.clear()
    cache.max_active = 0
    cache.active = 0
    cache.entered.clear()
    cache.hold_gate = 2
    cache.block_release = asyncio.Event()
    small = asyncio.create_task(
        downloader.sync_all(only_outdated=False, concurrency=5, progress=False)
    )
    await asyncio.wait_for(cache.entered.wait(), timeout=2)
    assert cache.active == 2
    assert cache.max_active == 2
    assert len(_worker_tasks()) == 2
    cache.block_release.set()
    await small

    cache.dialogs = _dialogs(10)
    for dialog in cache.dialogs:
        cache.added[dialog.entity.id] = 1
    cache.calls.clear()
    cache.max_active = 0
    cache.block_release = None
    cache.hold_gate = None
    sequential = await downloader.download_all_chats(
        only_outdated=False, progress=False
    )
    assert cache.max_active == 1
    assert sequential["processed_chats"] == 10
    assert sequential["errors"] == 0
    assert downloader.cache is cache
    assert await downloader.get_telethon_client() is client


async def test_bad_concurrency_and_progress_do_not_start():
    cache = FakeCache(_dialogs(2))
    downloader = TelegramDownloader(cache=cache)
    for bad in (0, -3, True, False, 1.5, "5", None):
        with pytest.raises(ValueError):
            await downloader.download_all_chats(concurrency=bad)
    with pytest.raises(ValueError):
        await downloader.sync_all(progress="off")
    assert cache.calls == []
    assert cache.client_lookups == 0


async def test_one_failure_finishes_the_rest_with_honest_counters():
    dialogs = _dialogs(4)
    cache = FakeCache(dialogs)
    cache.added = {1000: 2, 1001: 9, 1002: 0, 1003: 4}
    cache.fail[1001] = RuntimeError("fictional chat 1001 failed")
    cache.hold_gate = 4
    cache.block_release = asyncio.Event()
    downloader = TelegramDownloader(cache=cache)

    async def release_once_all_in_flight():
        await cache.entered.wait()
        assert cache.active == 4
        cache.block_release.set()

    releaser = asyncio.create_task(release_once_all_in_flight())
    stats = await downloader.download_all_chats(
        only_outdated=False, concurrency=4, progress=False
    )
    await releaser

    assert stats == {
        "total_chats": 4,
        "processed_chats": 3,
        "total_new_messages": 6,
        "errors": 1,
        "skipped": 1,
    }
    assert Counter(call["chat_id"] for call in cache.calls) == {
        1000: 1,
        1001: 1,
        1002: 1,
        1003: 1,
    }
    assert 1001 not in cache.stored
    assert cache.max_active > 1
    assert cache.active == 0
    assert cache.enable_tqdm_writes == 0


async def test_cancellation_stops_outstanding_work_and_closes_the_bar(monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RecordingBar)
    cache = FakeCache(_dialogs(10))
    cache.hold_gate = 5
    cache.block_release = asyncio.Event()
    downloader = TelegramDownloader(cache=cache)

    run = asyncio.create_task(
        downloader.download_all_chats(only_outdated=False, concurrency=5, progress=True)
    )
    await asyncio.wait_for(cache.entered.wait(), timeout=2)
    assert len(RecordingBar.instances) == 1
    bar = RecordingBar.instances[0]
    assert bar.closed is False
    assert len(cache.calls) == 5
    assert len(_worker_tasks()) == 5

    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run

    assert bar.closed is True
    assert cache.active == 0
    assert Counter(call["chat_id"] for call in cache.calls) == {
        call["chat_id"]: 1 for call in cache.calls
    }
    assert len(cache.calls) == 5
    assert _worker_tasks() == []
    pending = [
        task
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task() and not task.done()
    ]
    assert pending == []

    # releasing the gate afterwards must not produce a second download
    cache.block_release.set()
    await asyncio.sleep(0)
    assert len(cache.calls) == 5
    assert cache.enable_tqdm_writes == 0


async def test_quiet_outer_bar_adds_no_cache_kwargs(monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RefusingTqdm)
    cache = FakeCache(_dialogs(3))
    cache.added = {dialog.entity.id: 1 for dialog in cache.dialogs}
    downloader = TelegramDownloader(cache=cache)

    stats = await downloader.sync_all(
        only_outdated=False,
        concurrency=3,
        progress=False,
        fictional_marker="keep",
    )

    assert stats["processed_chats"] == 3
    assert stats["errors"] == 0
    assert [call["kwargs"] for call in cache.calls] == [
        {"fictional_marker": "keep"}
    ] * 3
    forbidden = {"concurrency", "progress", "enable_tqdm"}
    assert all(forbidden.isdisjoint(call["kwargs"]) for call in cache.calls)
    assert cache.enable_tqdm is True
    assert cache.enable_tqdm_writes == 0
    assert RecordingBar.instances == []


async def test_repeat_filter_and_limit_keep_selection_and_default_progress(monkeypatch):
    monkeypatch.setattr(downloader_mod, "tqdm", RecordingBar)
    dialogs = [
        Dialog(Entity(1, "Fictional owned", participants=10, creator=True), T1),
        Dialog(Entity(2, "Fictional small", participants=2, creator=True), T1),
        Dialog(Entity(3, "Fictional fresh", participants=10, creator=True), T1),
        Dialog(Entity(4, "Fictional other", participants=30, creator=False), T1),
        Dialog(Entity(5, "Fictional zero", participants=8, creator=True), T1),
        Dialog(Entity(6, "Fictional undated", participants=12, creator=True), None),
        Dialog(
            Entity(7, "Fictional unknown size", participants=None, creator=True), T1
        ),
    ]
    cache = FakeCache(dialogs)
    cache.stored = {
        1: (T0, T0, 4),
        2: (T0, T0, 1),
        3: (T0, T1, 8),
        4: (T0, T0, 1),
        5: (T0, T0, 2),
        7: (T0, T0, 1),
    }
    cache.added = {1: 3, 2: 5, 3: 9, 4: 1, 5: 0, 6: 4, 7: 2}
    downloader = TelegramDownloader(cache=cache)
    filters = {"min_users": 5, "is_owned": True}

    first = await downloader.download_all_chats(
        limit_per_chat=7, only_outdated=True, chat_filters=filters
    )
    assert first == {
        "total_chats": 2,
        "processed_chats": 2,
        "total_new_messages": 3,
        "errors": 0,
        "skipped": 1,
    }
    assert [call["chat_id"] for call in cache.calls] == [1, 5]
    assert [call["limit"] for call in cache.calls] == [7, 7]
    assert [call["kwargs"] for call in cache.calls] == [{}, {}]
    assert len(RecordingBar.instances) == 1
    bar = RecordingBar.instances[0]
    assert bar.kwargs["total"] == 2
    assert bar.kwargs["desc"] == "Downloading chats"
    assert bar.n == 2
    assert bar.closed is True
    assert cache.enable_tqdm_writes == 0

    before = len(cache.calls)
    second = await downloader.download_all_chats(
        limit_per_chat=7, only_outdated=True, chat_filters=filters
    )
    assert second == {
        "total_chats": 0,
        "processed_chats": 0,
        "total_new_messages": 0,
        "errors": 0,
        "skipped": 0,
    }
    assert len(cache.calls) == before
    assert len(RecordingBar.instances) == 1


async def _demo():
    """Same three checks, printable without pytest."""
    Singleton._instances.pop(TelegramDownloader, None)
    cache = FakeCache(_dialogs(10))
    for dialog in cache.dialogs:
        cache.added[dialog.entity.id] = 1
    cache.hold_gate = 5
    cache.block_release = asyncio.Event()

    async def release_when_full():
        await cache.entered.wait()
        seen = cache.max_active
        cache.block_release.set()
        return seen

    downloader = TelegramDownloader(cache=cache)
    watcher = asyncio.create_task(release_when_full())
    stats = await downloader.sync_all(
        only_outdated=False, concurrency=5, progress=False
    )
    peak = await watcher
    print(
        f"parallel peak={peak} processed={stats['processed_chats']} cache={downloader.cache is cache}"
    )

    Singleton._instances.pop(TelegramDownloader, None)
    failing = FakeCache(_dialogs(4))
    failing.added = {1000: 2, 1002: 0, 1003: 4}
    failing.fail[1001] = RuntimeError("fictional chat 1001 failed")
    failed = await TelegramDownloader(cache=failing).download_all_chats(
        only_outdated=False, concurrency=4, progress=False
    )
    print(
        f"errors={failed['errors']} processed={failed['processed_chats']} "
        f"new={failed['total_new_messages']} skipped={failed['skipped']}"
    )

    Singleton._instances.pop(TelegramDownloader, None)
    original = downloader_mod.tqdm
    downloader_mod.tqdm = RefusingTqdm
    try:
        quiet = FakeCache(_dialogs(2))
        await TelegramDownloader(cache=quiet).download_all_chats(
            only_outdated=False, progress=False
        )
        print(
            f"quiet kwargs={quiet.calls[0]['kwargs']} tqdm_writes={quiet.enable_tqdm_writes}"
        )
    finally:
        downloader_mod.tqdm = original
        Singleton._instances.pop(TelegramDownloader, None)


if __name__ == "__main__":
    asyncio.run(_demo())
