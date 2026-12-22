"""Lev's card for calmlib Telegram sends. Words change, the shape does not."""
from __future__ import annotations

import html
import re
from types import SimpleNamespace
from typing import Any

try:
    import tg_kit
    from tg_kit import buttons as B
except ImportError:  # public installs and cloud bots: callers send the text as is
    tg_kit = B = None

_URL = re.compile(r"https?://[^\s<>'\"]+")
_BULLET = re.compile(r"^[-•–]\s+")
_TAG = re.compile(r"<(?:p|b|i|a|ul|ol|tg-)", re.I)
_SPACE = "<p>\u2800</p>"
_YES = {"yes", "да", "ок", "ok", "готово", "done"}
_NO = {"no", "нет", "cancel", "отмена"}


def message_card(text: str, *, icon: str | None = None, literal: bool = False) -> str:
    """One Lev card: bold icon heading, then the remaining words."""
    raw = (text or "").strip()
    if not raw:
        return ""
    if not literal and (_already(raw) or _TAG.search(raw)):
        return raw
    blocks = [block.strip() for block in re.split(r"\n\s*\n", raw) if block.strip()]
    title, rest = _split_title(blocks[0])
    mark = f"{{{icon}}} " if icon else ""
    parts = [f"<p><b>{mark}{_inline(title, literal)}</b></p>"]
    if rest:
        parts.append(_block(rest, literal))
    for block in blocks[1:]:
        parts.append(_SPACE + _block(block, literal))
    return "".join(parts)


def attach_markup(card: str, markup: object) -> str:
    """Buttons from an aiogram or Bot API keyboard, one bright per three, under the last line."""
    rows = "".join(B.row_html(group) for group in B.rows(_specs(markup)))
    return card + rows if rows else card


def deliver_options(kwargs: dict) -> dict:
    """Map aiogram send kwargs onto `tg_kit.deliver` (reply, thread, silent, edit)."""
    raw = dict(kwargs)
    raw.pop("parse_mode", None)
    raw.pop("exclude_html", None)
    options: dict = {}
    if raw.pop("disable_notification", None):
        options["silent"] = True
    if message_id := raw.pop("message_id", None):
        options["message_id"] = message_id
    reply = raw.pop("reply_to_message_id", None) or _reply_id(raw.pop("reply_parameters", None))
    if reply:
        options["reply_to"] = reply
    thread = raw.pop("message_thread_id", None)
    if thread and "message_id" not in options:
        options["thread"] = thread
    raw.pop("allow_sending_without_reply", None)
    raw.pop("disable_web_page_preview", None)
    extra = {key: value for key, value in raw.items() if _jsonable(value)}
    reply_markup = raw.get("reply_markup")
    if isinstance(reply_markup, dict):
        extra["reply_markup"] = reply_markup
    if extra:
        options["extra"] = extra
    return options


def _result_body(result: dict) -> dict:
    body = result.get("result")
    return body if isinstance(body, dict) else {}


async def send_bot_card(token: str, chat_id: int, text: str, *, markup: object = None, literal: bool = False, **kwargs):
    """Send one card. Buttons go through `asend_card` so a later click can grey them."""
    inline = markup if _rows(markup) else None
    card = attach_markup(message_card(text, literal=literal), inline)
    if markup is not None and inline is None:
        dumped = _dump_markup(markup)
        if dumped:
            kwargs = {**kwargs, "reply_markup": dumped}
    options = deliver_options(kwargs)
    send = tg_kit.asend_card if "<tg-button" in card else tg_kit.adeliver
    result: dict = await send(token, chat_id, card, **options)
    if not result.get("ok"):
        raise RuntimeError(str(result.get("description") or "delivery failed"))
    message_id = _result_body(result).get("message_id") or options.get("message_id")
    return result, message_id, card


def sent_view(result: dict, chat_id: int, text: str) -> SimpleNamespace:
    return SimpleNamespace(
        message_id=_result_body(result).get("message_id"),
        chat=SimpleNamespace(id=chat_id),
        text=text,
        raw=result,
    )


class SentCard:
    """Stand-in for the aiogram message botspot waits on. Edits stay on the card."""

    def __init__(self, message_id: int | None, chat_id: int, text: str, token: str, bot: Any):
        self.message_id = message_id
        self.chat_id = chat_id
        self.text = text
        self.token = token
        self.reply_markup = None
        self.timed_out = False
        self._bot = bot

    async def edit_text(self, text: str, reply_markup: object = None, **kwargs) -> dict:
        self.timed_out = True
        result, self.message_id, self.text = await send_bot_card(
            self.token, self.chat_id, text, message_id=self.message_id
        )
        return result

    async def delete(self) -> None:
        await self._bot.delete_message(self.chat_id, self.message_id)


def _already(raw: str) -> bool:
    return bool(re.search(r"<p>\s*<b>", raw, re.I))


def _split_title(block: str) -> tuple[str, str]:
    line, _, more = block.partition("\n")
    pieces = re.split(r"(?<=[.!?])\s+", line.strip(), maxsplit=1)
    if len(pieces) == 2 and len(pieces[0]) <= 80:
        title, rest = pieces[0].rstrip(".!?"), pieces[1]
    elif len(line) <= 90 and not more:
        return line.strip().rstrip(".!?"), ""
    else:
        words = line.split()
        title, rest = " ".join(words[:6]), " ".join(words[6:])
    if more:
        rest = f"{rest}\n{more}".strip()
    return title, rest


def _block(text: str, literal: bool) -> str:
    bullets: list[str] = []
    parts: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if _BULLET.match(line.strip()):
            bullets.append(_BULLET.sub("", line.strip()))
            continue
        parts.extend(_flush(bullets, literal))
        bullets = []
        parts.append(f"<p>{_inline(line.strip(), literal)}</p>")
    parts.extend(_flush(bullets, literal))
    return "".join(parts)


def _flush(bullets: list[str], literal: bool) -> list[str]:
    if not bullets:
        return []
    items = "".join(f"<li>{_inline(item, literal)}</li>" for item in bullets)
    return [f"<ul>{items}</ul>"]


def _inline(text: str, _literal: bool) -> str:
    parts: list[str] = []
    cursor = 0
    for match in _URL.finditer(text):
        parts.append(html.escape(text[cursor:match.start()], quote=False))
        url = match.group(0).rstrip(".,);]")
        label = re.sub(r"^https?://", "", url).split("/")[0] or "link"
        parts.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(label, quote=False)}</a>')
        parts.append(html.escape(match.group(0)[len(url):], quote=False))
        cursor = match.end()
    parts.append(html.escape(text[cursor:], quote=False))
    return "".join(parts)


def _specs(markup: object) -> list[dict]:
    specs = []
    for row in _rows(markup):
        for button in row:
            spec = _one_spec(button)
            if spec:
                specs.append(spec)
    return specs


def _rows(markup: object) -> list:
    if isinstance(markup, dict):
        return list(markup.get("inline_keyboard") or [])
    return list(getattr(markup, "inline_keyboard", None) or [])


def _field(button: object, name: str):
    if isinstance(button, dict):
        return button.get(name)
    return getattr(button, name, None)


def _label(button: object) -> str:
    raw = str(_field(button, "text") or "")
    clean = tg_kit.no_emoji.strip(raw).strip()
    return clean or "Open"


def _icon_for(label: str) -> str:
    key = label.lower()
    if key in _YES:
        return "check"
    if key in _NO:
        return "cross"
    if "?" in label:
        return "question"
    return "target"


def _copy_text(value: object) -> str:
    if isinstance(value, dict):
        return str(value.get("text") or "")
    return str(getattr(value, "text", value) or "")


def _one_spec(button: object) -> dict | None:
    label = _label(button)
    data = _field(button, "callback_data")
    url = _field(button, "url")
    copy = _field(button, "copy_text")
    try:
        if data:
            return B.spec(label, data=str(data), icon=_icon_for(label))
        if url:
            return B.spec(label, url=str(url), icon="link")
        if copy:
            return B.spec(label, copy_text=_copy_text(copy), icon="clip")
    except ValueError:
        return None
    return None


def _dump_markup(markup: object) -> dict | None:
    if isinstance(markup, dict):
        return markup
    dump = getattr(markup, "model_dump", None)
    if not callable(dump):
        return None
    dumped = dump(exclude_none=True)
    return dumped if isinstance(dumped, dict) else None


def _reply_id(params: object) -> int | None:
    if isinstance(params, dict):
        return params.get("message_id")
    return getattr(params, "message_id", None)


def _jsonable(value: object) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))
