"""
Engine implementations for user interaction backends
"""

from abc import ABC, abstractmethod
from typing import Any

import httpx
from calmlib.utils.env_discovery import find_calmmage_env_key
from loguru import logger


def _interactions_token() -> str | None:
    try:
        return find_calmmage_env_key("CALMMAGE_INTERACTIONS_BOT_TOKEN")
    except ValueError:
        return None


class UserInteractionEngine(ABC):
    """Base class for user interaction engines"""

    @abstractmethod
    async def ask_user(self, question: str, timeout: float | None = None) -> str | None:
        """Ask user a text question and get string response"""
        raise NotImplementedError

    @abstractmethod
    async def ask_user_choice(
        self,
        question: str,
        choices: list[str] | dict[str, str],
        timeout: float | None = None,
    ) -> str | None:
        """Ask user to choose from options"""
        raise NotImplementedError

    @abstractmethod
    async def ask_user_confirmation(
        self, question: str, timeout: float | None = None
    ) -> bool | None:
        """Ask user yes/no question and get boolean response"""
        raise NotImplementedError

    @abstractmethod
    async def ask_user_raw(
        self, question: str, timeout: float | None = None
    ) -> Any | None:
        """Ask user and return raw response object"""
        raise NotImplementedError

    @abstractmethod
    async def notify_user(self, message: str):
        """Notify user with a message"""
        raise NotImplementedError


class PythonInputEngine(UserInteractionEngine):
    """Basic Python input() engine"""

    async def ask_user(self, question: str, timeout: float | None = None) -> str | None:
        import asyncio

        async def _input():
            try:
                loop = asyncio.get_event_loop()
                return await loop.run_in_executor(
                    None, lambda: input(f"{question}: ").strip()
                )
            except (KeyboardInterrupt, EOFError):
                return None

        try:
            if timeout:
                return await asyncio.wait_for(_input(), timeout=timeout)
            else:
                return await _input()
        except TimeoutError:
            print(
                f"\nTimeout after {timeout}s - WARNING: stdin may be polluted, press Enter to clear before next input"
            )
            return None

    async def ask_user_choice(
        self,
        question: str,
        choices: list[str] | dict[str, str],
        timeout: float | None = None,
    ) -> str | None:
        import asyncio

        if isinstance(choices, list):
            choices_dict = {str(i + 1): choice for i, choice in enumerate(choices)}
        else:
            choices_dict = choices

        async def _input():
            print(f"\n{question}")
            for key, value in choices_dict.items():
                print(f"  {key}) {value}")

            try:
                loop = asyncio.get_event_loop()
                response = await loop.run_in_executor(
                    None, lambda: input("Choice: ").strip()
                )
                if response in choices_dict:
                    return (
                        choices_dict[response]
                        if isinstance(choices, list)
                        else response
                    )
                # Allow direct text input for choice value
                for key, value in choices_dict.items():
                    if response.lower() == value.lower():
                        return value if isinstance(choices, list) else key
                return response  # Return raw input if no match
            except (KeyboardInterrupt, EOFError):
                return None

        try:
            if timeout:
                return await asyncio.wait_for(_input(), timeout=timeout)
            else:
                return await _input()
        except TimeoutError:
            print(
                f"\nTimeout after {timeout}s - WARNING: stdin may be polluted, press Enter to clear before next input"
            )
            return None

    async def ask_user_confirmation(
        self, question: str, timeout: float | None = None
    ) -> bool | None:
        import asyncio

        async def _input():
            try:
                loop = asyncio.get_event_loop()
                response = await loop.run_in_executor(
                    None, lambda: input(f"{question} (y/n): ").strip().lower()
                )
                if response in ["y", "yes", "1", "true"]:
                    return True
                elif response in ["n", "no", "0", "false"]:
                    return False
                return None
            except (KeyboardInterrupt, EOFError):
                return None

        try:
            if timeout:
                return await asyncio.wait_for(_input(), timeout=timeout)
            else:
                return await _input()
        except TimeoutError:
            print(
                f"\nTimeout after {timeout}s - WARNING: stdin may be polluted, press Enter to clear before next input"
            )
            return None

    async def ask_user_raw(
        self, question: str, timeout: float | None = None
    ) -> Any | None:
        # For basic input engine, raw is the same as regular
        return await self.ask_user(question, timeout=timeout)

    async def notify_user(self, message: str):
        """Notify user with a message"""
        print(message)


class TyperEngine(UserInteractionEngine):
    """Typer CLI engine using rich prompts"""

    def __init__(self):
        import typer
        from rich.prompt import Confirm, Prompt

        self.typer = typer
        self.Prompt = Prompt
        self.Confirm = Confirm

    async def ask_user(self, question: str, timeout: float | None = None) -> str | None:
        import asyncio

        async def _input():
            try:
                loop = asyncio.get_event_loop()
                return await loop.run_in_executor(
                    None, lambda: self.Prompt.ask(question)
                )
            except (KeyboardInterrupt, EOFError):
                return None

        try:
            if timeout:
                return await asyncio.wait_for(_input(), timeout=timeout)
            else:
                return await _input()
        except TimeoutError:
            print(
                f"\nTimeout after {timeout}s - WARNING: stdin may be polluted, press Enter to clear before next input"
            )
            return None

    async def ask_user_choice(
        self,
        question: str,
        choices: list[str] | dict[str, str],
        timeout: float | None = None,
    ) -> str | None:
        import asyncio

        choices_list = choices if isinstance(choices, list) else list(choices.values())

        async def _input():
            try:
                from rich.prompt import Prompt

                loop = asyncio.get_event_loop()
                return await loop.run_in_executor(
                    None, lambda: Prompt.ask(question, choices=choices_list)
                )
            except (KeyboardInterrupt, EOFError):
                return None

        try:
            if timeout:
                return await asyncio.wait_for(_input(), timeout=timeout)
            else:
                return await _input()
        except TimeoutError:
            print(
                f"\nTimeout after {timeout}s - WARNING: stdin may be polluted, press Enter to clear before next input"
            )
            return None

    async def ask_user_confirmation(
        self, question: str, timeout: float | None = None
    ) -> bool | None:
        import asyncio

        async def _input():
            try:
                loop = asyncio.get_event_loop()
                return await loop.run_in_executor(
                    None, lambda: self.Confirm.ask(question)
                )
            except (KeyboardInterrupt, EOFError):
                return None

        try:
            if timeout:
                return await asyncio.wait_for(_input(), timeout=timeout)
            else:
                return await _input()
        except TimeoutError:
            print(
                f"\nTimeout after {timeout}s - WARNING: stdin may be polluted, press Enter to clear before next input"
            )
            return None

    async def ask_user_raw(
        self, question: str, timeout: float | None = None
    ) -> Any | None:
        return await self.ask_user(question, timeout=timeout)

    async def notify_user(self, message: str):
        """Notify user with a message"""
        self.typer.echo(message)


class BotspotEngine(UserInteractionEngine):
    """Botspot Telegram engine. Questions go out as Lev's card; answers still come back through botspot."""

    def __init__(self, chat_id: int | None = None, state=None):
        try:
            from botspot.user_interactions import (
                ask_user,
                ask_user_choice,
                ask_user_confirmation,
                ask_user_raw,
            )
        except ImportError as exc:
            raise ImportError("botspot is required for BotspotEngine") from exc
        self.botspot_ask_user = ask_user
        self.botspot_ask_user_choice = ask_user_choice
        self.botspot_ask_user_confirmation = ask_user_confirmation
        self.botspot_ask_user_raw = ask_user_raw
        self.chat_id = chat_id
        self.state = state

    def _bot(self):
        from botspot.core.dependency_manager import get_dependency_manager

        return get_dependency_manager().bot

    async def _through_card(self, call):
        from calmlib.telegram.lev_cards import SentCard, send_bot_card, tg_kit

        if tg_kit is None:
            return await call(), None
        bot = self._bot()
        original = bot.send_message
        sent: dict[str, SentCard | None] = {"card": None}

        async def patched(chat_id, text="", reply_markup=None, **kwargs):
            bot.send_message = original
            _result, message_id, card = await send_bot_card(
                bot.token, chat_id, text or "", markup=reply_markup, **kwargs
            )
            holder = SentCard(message_id, chat_id, card, bot.token, bot)
            sent["card"] = holder
            return holder

        bot.send_message = patched
        try:
            return await call(), sent["card"]
        finally:
            if bot.send_message is patched:
                bot.send_message = original

    async def _grey(self, sent, data: str | None) -> None:
        import tg_kit

        if sent is None or sent.timed_out or not data or not sent.message_id:
            return
        await tg_kit.amark_done(sent.token, sent.chat_id, sent.message_id, data)

    def _target(self) -> tuple[int, Any]:
        if self.chat_id is None or self.state is None:
            raise RuntimeError("BotspotEngine needs chat_id and state")
        return self.chat_id, self.state

    async def ask_user(self, question: str, timeout: float | None = None) -> str | None:
        chat_id, state = self._target()
        result, _sent = await self._through_card(
            lambda: self.botspot_ask_user(chat_id, question, state, timeout=timeout)
        )
        return result

    async def ask_user_choice(
        self,
        question: str,
        choices: list[str] | dict[str, str],
        timeout: float | None = None,
    ) -> str | None:
        chat_id, state = self._target()
        result, sent = await self._through_card(
            lambda: self.botspot_ask_user_choice(chat_id, question, choices, state, timeout=timeout)
        )
        await self._grey(sent, None if result is None else f"choice_{result}")
        return result

    async def ask_user_confirmation(
        self, question: str, timeout: float | None = None
    ) -> bool | None:
        chat_id, state = self._target()
        result, sent = await self._through_card(
            lambda: self.botspot_ask_user_confirmation(chat_id, question, state, timeout=timeout)
        )
        clicked = {True: "choice_yes", False: "choice_no"}.get(result)
        await self._grey(sent, clicked)
        return result

    async def ask_user_raw(
        self, question: str, timeout: float | None = None
    ) -> Any | None:
        chat_id, state = self._target()
        result, _sent = await self._through_card(
            lambda: self.botspot_ask_user_raw(chat_id, question, state, timeout=timeout)
        )
        return result

    async def notify_user(self, message: str):
        from calmlib.telegram.lev_cards import send_bot_card, tg_kit

        if self.chat_id is None:
            raise RuntimeError("BotspotEngine needs chat_id")
        if tg_kit is None:
            from botspot.utils import send_safe

            return await send_safe(self.chat_id, message)
        bot = self._bot()
        result, _message_id, _card = await send_bot_card(bot.token, self.chat_id, message)
        return result


class ServiceTelegramHttpEngine(UserInteractionEngine):
    """User interaction engine backed by local FastAPI service."""

    def __init__(
        self,
        base_url: str | None = None,
        chat_id: int | None = None,
        timeout: int | None = None,
    ):
        if base_url is None:
            base_url = find_calmmage_env_key(
                "CALMMAGE_USER_INTERACTIONS_SERVICE_URL",
                default="http://127.0.0.1:8777",
            )
        self.base_url = base_url.rstrip("/")
        self.chat_id = chat_id
        self.timeout = timeout
        self._client = httpx.AsyncClient(timeout=None)

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            res = await self._client.post(url, json=payload)
            res.raise_for_status()
            return res.json()
        except Exception as exc:
            logger.error(f"ServiceTelegramHttpEngine request failed: {exc}")
            raise

    async def ask_user(self, question: str, timeout: float | None = None) -> str | None:
        payload = {
            "question": question,
            "timeout_sec": int(timeout) if timeout else self.timeout,
            "chat_id": self.chat_id,
        }
        data = await self._post("/ask/text", payload)
        return data.get("response")

    async def ask_user_choice(
        self,
        question: str,
        choices: list[str] | dict[str, str],
        timeout: float | None = None,
    ) -> str | None:
        payload: dict[str, Any] = {
            "question": question,
            "timeout_sec": int(timeout) if timeout else self.timeout,
            "chat_id": self.chat_id,
        }
        if isinstance(choices, list):
            payload["choices"] = choices
        else:
            payload["choices_map"] = choices
        data = await self._post("/ask/choice", payload)
        return data.get("response")

    async def ask_user_confirmation(
        self, question: str, timeout: float | None = None
    ) -> bool | None:
        payload = {
            "question": question,
            "timeout_sec": int(timeout) if timeout else self.timeout,
            "chat_id": self.chat_id,
        }
        data = await self._post("/ask/confirmation", payload)
        return data.get("response")

    async def ask_user_raw(
        self, question: str, timeout: float | None = None
    ) -> Any | None:
        return await self.ask_user(question, timeout=timeout)

    async def notify_user(self, message: str):
        from calmlib.telegram.lev_cards import send_bot_card, tg_kit

        token = _interactions_token()
        if tg_kit is not None and token and self.chat_id is not None:
            _result, _message_id, _card = await send_bot_card(token, self.chat_id, message)
            return
        await self._post("/notify", {"message": message, "chat_id": self.chat_id})
