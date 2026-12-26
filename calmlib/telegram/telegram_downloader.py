import asyncio

from loguru import logger
from telethon import TelegramClient
from telethon.tl.custom.dialog import Dialog
from tqdm.asyncio import tqdm

from calmlib.telegram.telegram_cache import TelegramCache
from calmlib.utils import Singleton
from calmlib.utils.env_discovery import find_calmmage_env_key

# Downloader knobs. get_raw_messages treats any other kwarg as an uncached
# provider request, so these must never be forwarded, and this call must not
# write TelegramCache.enable_tqdm.
_OUTER_CALL_KEYS = frozenset({"concurrency", "progress"})


def _require_concurrency(concurrency: int) -> int:
    """A positive int. Default 1 is sequential; 5 is the useful explicit bound."""
    if isinstance(concurrency, bool) or not isinstance(concurrency, int):
        raise ValueError(f"concurrency must be an int >= 1, got {concurrency!r}")
    if concurrency < 1:
        raise ValueError(f"concurrency must be >= 1, got {concurrency}")
    return concurrency


def _require_progress(progress: bool) -> bool:
    if not isinstance(progress, bool):
        raise ValueError(f"progress must be True or False, got {progress!r}")
    return progress


def _dialog_is_ahead(dialog_date, latest) -> bool | None:
    """True when the dialog is strictly newer. None if the two cannot be ordered."""
    try:
        return dialog_date > latest
    except TypeError:
        return None


class TelegramDownloader(metaclass=Singleton):
    """
    Telegram downloader for synchronizing all chats with local cache.

    Features:
    - Smart incremental updates (only downloads chats with new messages)
    - One outer tqdm bar by default; progress=False skips that bar only
    - Optional bounded concurrency on the existing cache client (default 1)
    """

    def __init__(
        self,
        cache: TelegramCache | None = None,
        telethon_client: TelegramClient | None = None,
        telethon_account: str = "secondary",
        mongo_conn_str: str | None = None,
        db_name: str | None = None,
    ):
        if cache is None:
            if mongo_conn_str is None:
                mongo_conn_str = find_calmmage_env_key(
                    "CALMMAGE_TELEGRAM_CACHE_MONGO_CONN_STR",
                    default="mongodb://localhost:27017",
                )
            if db_name is None:
                db_name = find_calmmage_env_key(
                    "CALMMAGE_TELEGRAM_CACHE_MONGO_DB_NAME", default="telegram_cache"
                )

            cache = TelegramCache(
                telethon_client=telethon_client,
                telethon_account=telethon_account,
                mongo_conn_str=mongo_conn_str,
                db_name=db_name,
            )

        self.cache = cache

    async def get_telethon_client(self) -> TelegramClient:
        """Get the Telethon client instance."""
        return await self.cache.get_telethon_client()

    async def get_outdated_chats(self) -> list[tuple[Dialog, str]]:
        """
        Get list of chats that need updating.

        Returns:
            List of tuples (dialog, reason) where reason explains why it needs updating
        """
        logger.info("Checking for outdated chats...")

        # Get all dialogs
        dialogs = await self.cache.get_raw_dialogs()

        outdated_chats = []

        for dialog in dialogs:
            chat_id = dialog.entity.id
            dialog_date = dialog.date

            if dialog_date is None:
                continue

            # Check if we have any cached messages for this chat
            has_cache = await self.cache._has_cached_messages(chat_id)

            if not has_cache:
                outdated_chats.append((dialog, "No cached messages"))
                continue

            # Get the latest cached message timestamp
            if self.cache.mongo_enabled:
                try:
                    min_date, max_date, count = await self.cache._get_message_range(
                        chat_id
                    )
                    if max_date is None:
                        outdated_chats.append((dialog, "Empty cache"))
                        continue
                    latest_cached_date = max_date
                except Exception as e:
                    logger.debug(f"Error getting message range for chat {chat_id}: {e}")
                    outdated_chats.append((dialog, "Cache error"))
                    continue
            else:
                try:
                    latest_cached_date = self.cache._json_latest_saved_date(chat_id)
                except Exception as e:
                    logger.debug(f"Error reading JSON cache for chat {chat_id}: {e}")
                    outdated_chats.append((dialog, "Cache error"))
                    continue
                if latest_cached_date is None:
                    outdated_chats.append((dialog, "Empty JSON cache"))
                    continue
                if _dialog_is_ahead(dialog_date, latest_cached_date) is None:
                    outdated_chats.append((dialog, "JSON date is not comparable"))
                    continue

            # Compare with dialog date
            if dialog_date > latest_cached_date:
                time_diff = dialog_date - latest_cached_date
                outdated_chats.append((dialog, f"Behind by {time_diff}"))

        logger.info(
            f"Found {len(outdated_chats)} outdated chats out of {len(dialogs)} total"
        )
        return outdated_chats

    async def download_chat(
        self, chat_id: int, limit: int | None = None, **kwargs
    ) -> int:
        """
        Download/update messages for a single chat.

        Args:
            chat_id: ID of the chat to update
            limit: Maximum number of messages to fetch
            **kwargs: Additional arguments passed to get_raw_messages

        Returns:
            Number of new messages downloaded
        """
        logger.debug(f"Downloading chat {chat_id}...")

        # Count before the fetch. Mongo uses the range count. JSON uses saved ids,
        # so a follow-up that returns the whole file is not reported as all new.
        initial_count = 0
        json_ids_before = None
        if self.cache.mongo_enabled:
            try:
                _, _, initial_count = await self.cache._get_message_range(chat_id)
            except Exception:
                initial_count = 0  # Fallback if error
        else:
            json_ids_before = self.cache._json_saved_message_ids(chat_id)

        # Trigger message download (this will handle incremental updates automatically)
        await self.cache.get_raw_messages(chat_id, limit=limit, **kwargs)

        # Calculate new messages downloaded
        if self.cache.mongo_enabled:
            try:
                _, _, final_count = await self.cache._get_message_range(chat_id)
                new_messages = final_count - initial_count
            except Exception:
                new_messages = 0  # Can't determine new vs existing
        else:
            json_ids_after = self.cache._json_saved_message_ids(chat_id)
            new_messages = len(json_ids_after - json_ids_before)

        logger.debug(f"Downloaded {new_messages} new messages for chat {chat_id}")
        return new_messages

    async def download_all_chats(
        self,
        limit_per_chat: int | None = None,
        only_outdated: bool = True,
        chat_filters: dict | None = None,
        *,
        concurrency: int = 1,
        progress: bool = True,
        **kwargs,
    ) -> dict:
        """
        Download/update messages for all chats with progress tracking.

        Args:
            limit_per_chat: Maximum messages per chat (None = all)
            only_outdated: If True, only update chats that need it
            chat_filters: Filters to apply (min_users, max_users, is_owned, etc.)
            concurrency: In-flight download_chat calls on this cache's client.
                Default 1 keeps the old one-at-a-time order. An explicit 5 is a
                pool of 5 tasks, not 5 threads, processes, sessions or clients.
                The pool size is min(concurrency, selected dialogs): dialogs are
                not each given their own task. Values below 1 are rejected.
            progress: Outer tqdm bar for this call. True (default) creates it
                and closes it on success, on a raised error, and on cancellation.
                False does not construct the bar. Either way the cache's own
                enable_tqdm / inner bars are left alone.
            **kwargs: Forwarded to download_chat, then to the cache. concurrency
                and progress are not included. A new unknown kwarg still makes
                get_raw_messages skip the cache, same as before.

        Returns:
            Dictionary with download statistics. A per-chat error increments
            errors and the other selected chats still run. Nothing is retried.
            Cancellation cancels the pool and raises; it does not return partial
            stats or start a second download.
        """
        concurrency = _require_concurrency(concurrency)
        progress = _require_progress(progress)
        download_kwargs = {
            key: value for key, value in kwargs.items() if key not in _OUTER_CALL_KEYS
        }

        logger.info("Starting bulk chat download...")
        logger.debug(
            f"Outer progress {'on' if progress else 'off'}; concurrency {concurrency}"
        )

        # Get list of chats to download
        if only_outdated:
            outdated_info = await self.get_outdated_chats()
            dialogs_to_process = [dialog for dialog, reason in outdated_info]
            logger.info(f"Processing {len(dialogs_to_process)} outdated chats")
        else:
            dialogs_to_process = await self.cache.get_raw_dialogs()
            logger.info(f"Processing all {len(dialogs_to_process)} chats")

        # Apply chat filters if provided
        if chat_filters:
            filtered_dialogs = []
            for dialog in dialogs_to_process:
                entity = dialog.entity

                # Apply min_users filter
                if chat_filters.get("min_users"):
                    participants = getattr(entity, "participants_count", None)
                    if participants is None or participants < chat_filters["min_users"]:
                        continue

                # Apply max_users filter
                if chat_filters.get("max_users"):
                    participants = getattr(entity, "participants_count", None)
                    if (
                        participants is not None
                        and participants > chat_filters["max_users"]
                    ):
                        continue

                # Apply is_owned filter
                if chat_filters.get("is_owned") is not None:
                    creator = getattr(entity, "creator", False)
                    if chat_filters["is_owned"] != creator:
                        continue

                filtered_dialogs.append(dialog)

            dialogs_to_process = filtered_dialogs
            logger.info(f"After filtering: {len(dialogs_to_process)} chats to process")

        # Download with progress tracking
        stats = {
            "total_chats": len(dialogs_to_process),
            "processed_chats": 0,
            "total_new_messages": 0,
            "errors": 0,
            "skipped": 0,
        }

        if not dialogs_to_process:
            logger.info("No chats to process")
            return stats

        await self._download_selected(
            dialogs_to_process,
            limit_per_chat=limit_per_chat,
            concurrency=concurrency,
            progress=progress,
            download_kwargs=download_kwargs,
            stats=stats,
        )

        logger.info(
            f"Download complete! Processed {stats['processed_chats']} chats, "
            f"{stats['total_new_messages']} new messages, "
            f"{stats['errors']} errors, {stats['skipped']} already up-to-date"
        )

        return stats

    async def _download_selected(
        self,
        dialogs_to_process: list,
        *,
        limit_per_chat: int | None,
        concurrency: int,
        progress: bool,
        download_kwargs: dict,
        stats: dict,
    ) -> None:
        """Run at most `concurrency` download_chat calls. One pool, one client."""
        # Taken dialogs stay taken. Cancellation does not put them back.
        queue: asyncio.Queue = asyncio.Queue()
        for dialog in dialogs_to_process:
            queue.put_nowait(dialog)

        worker_count = min(concurrency, len(dialogs_to_process))
        stats_lock = asyncio.Lock()

        async def worker(progress_bar) -> None:
            while True:
                try:
                    dialog = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                await self._download_one_dialog(
                    dialog,
                    limit_per_chat=limit_per_chat,
                    download_kwargs=download_kwargs,
                    stats=stats,
                    stats_lock=stats_lock,
                    progress_bar=progress_bar,
                )

        progress_bar = None
        try:
            if progress:
                progress_bar = tqdm(
                    total=len(dialogs_to_process),
                    desc="Downloading chats",
                    unit="chat",
                )
            async with asyncio.TaskGroup() as tg:
                for index in range(worker_count):
                    tg.create_task(
                        worker(progress_bar), name=f"telegram-downloader-{index}"
                    )
        finally:
            if progress_bar is not None:
                progress_bar.close()

    async def _download_one_dialog(
        self,
        dialog,
        *,
        limit_per_chat: int | None,
        download_kwargs: dict,
        stats: dict,
        stats_lock: asyncio.Lock,
        progress_bar,
    ) -> None:
        chat_id = dialog.entity.id
        chat_title = getattr(
            dialog.entity,
            "title",
            getattr(dialog.entity, "first_name", f"Chat {chat_id}"),
        )
        try:
            if progress_bar is not None:
                progress_bar.set_description(f"Downloading: {chat_title[:30]}")
            new_messages = await self.download_chat(
                chat_id, limit=limit_per_chat, **download_kwargs
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"Error downloading chat {chat_id} ({chat_title}): {e}")
            async with stats_lock:
                stats["errors"] += 1
        else:
            async with stats_lock:
                stats["total_new_messages"] += new_messages
                stats["processed_chats"] += 1
                if new_messages == 0:
                    stats["skipped"] += 1
        if progress_bar is not None:
            progress_bar.update(1)

    async def sync_all(self, **kwargs) -> dict:
        """
        Convenience method to sync all chats (alias for download_all_chats).

        concurrency and progress are the same per-call knobs as download_all_chats.
        They are not forwarded to the cache.

        Args:
            **kwargs: Arguments passed to download_all_chats

        Returns:
            Download statistics dictionary
        """
        return await self.download_all_chats(**kwargs)
