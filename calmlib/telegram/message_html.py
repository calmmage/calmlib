"""Telegram HTML for live messages and captions, including detached cache records."""
import re
from datetime import UTC
from html import escape
from itertools import pairwise

from telethon import types
from telethon.extensions.html import HTMLToTelegramParser
from telethon.helpers import add_surrogate, del_surrogate

# Telegram auto-detects bare URLs, addresses, @names, tags and commands.
TAGS = {"Bold": "b", "Italic": "i", "Underline": "u", "Strike": "s",
        "Spoiler": "tg-spoiler", "Code": "code"}


def _tags(entity):
    kind = type(entity).__name__.removeprefix("MessageEntity")
    if kind in TAGS:
        tag = TAGS[kind]
        return f"<{tag}>", f"</{tag}>"
    if kind == "TextUrl":
        return f'<a href="{escape(entity.url, quote=True)}">', "</a>"
    if kind == "MentionName":
        return f'<a href="tg://user?id={entity.user_id}">', "</a>"
    if kind == "Pre":
        if entity.language:
            return f'<pre><code class="language-{escape(entity.language)}">', "</code></pre>"
        return "<pre>", "</pre>"
    if kind == "CustomEmoji":
        return f'<tg-emoji emoji-id="{entity.document_id}">', "</tg-emoji>"
    if kind == "Blockquote":
        return ("<blockquote expandable>" if entity.collapsed else "<blockquote>"), "</blockquote>"
    if kind == "FormattedDate":
        flags = "".join(code for code, flag in DATE_FLAGS.items() if getattr(entity, flag))
        return f'<tg-time unix="{int(entity.date.timestamp())}" format="{flags}">', "</tg-time>"
    if kind in {"Unknown", "DiffInsert", "DiffReplace", "DiffDelete"}:
        raise ValueError(f"Telegram HTML cannot represent {kind}; retain the original entities")
    return None


DATE_FLAGS = {"r": "relative", "t": "short_time", "T": "long_time", "d": "short_date",
              "D": "long_date", "w": "day_of_week"}


def unparse(text, entities):
    if not text or not entities:
        return escape(text or "", quote=False)
    raw = text.encode("utf-16-le")
    spans = []
    for e in entities:
        pair = _tags(e)
        if pair and e.length:
            spans.append((e.offset, e.offset + e.length, *pair))
    spans.sort(key=lambda span: (span[0], -span[1]))
    boundaries = sorted({0, len(raw) // 2, *(i for s in spans for i in s[:2])})
    output, opened = [], []
    for start, stop in pairwise(boundaries):
        active = [s for s in spans if s[0] <= start < s[1]]
        same = 0
        while same < min(len(active), len(opened)) and active[same] == opened[same]:
            same += 1
        output.extend(s[3] for s in reversed(opened[same:]))
        output.extend(s[2] for s in active[same:])
        output.append(escape(raw[2*start:2*stop].decode("utf-16-le"), quote=False))
        opened = active
    output.extend(s[3] for s in reversed(opened))
    return "".join(output)


class _Parser(HTMLToTelegramParser):
    def handle_starttag(self, tag, attrs):
        tag = {"ins": "u", "strike": "s"}.get(tag, tag)
        super().handle_starttag(tag, attrs)
        attr = dict(attrs)
        entity = None
        if tag == "tg-emoji" and "emoji-id" in attr:
            entity = types.MessageEntityCustomEmoji(len(self.text), 0, int(attr["emoji-id"]))
        elif tag == "blockquote":
            entity = types.MessageEntityBlockquote(len(self.text), 0, collapsed="expandable" in attr)
        elif tag == "tg-spoiler" or (tag == "span" and attr.get("class") == "tg-spoiler"):
            entity = types.MessageEntitySpoiler(len(self.text), 0)
        elif tag == "tg-time":
            from datetime import datetime
            flags = {flag: True for c, flag in DATE_FLAGS.items() if c in attr.get("format", "")}
            entity = types.MessageEntityFormattedDate(len(self.text), 0,
                datetime.fromtimestamp(int(attr["unix"]), UTC), **flags)
        elif tag == "a" and attr.get("href", "").startswith("tg://user?id="):
            ident = attr["href"].removeprefix("tg://user?id=")
            if ident.isdecimal():
                entity = types.MessageEntityMentionName(len(self.text), 0, int(ident))
        elif tag == "a" and attr.get("href", "").startswith("mailto:"):
            self._open_tags_meta[0] = None
            entity = types.MessageEntityTextUrl(len(self.text), 0, del_surrogate(attr["href"]))
        if entity:
            self._building_entities[tag] = entity

    def handle_endtag(self, tag):
        super().handle_endtag({"ins": "u", "strike": "s"}.get(tag, tag))


def parse(value):
    parser = _Parser()
    parser.feed(add_surrogate(value or ""))
    parser.close()
    if parser._building_entities:
        raise ValueError("Unclosed Telegram HTML entity")
    return del_surrogate(parser.text), sorted(parser.entities, key=lambda e: (e.offset, -e.length))


def get_message_text(message, *, exclude_html=False):
    """Return HTML for Telethon, aiogram, cache documents or Bot API responses."""
    if isinstance(message, dict) and "message" in message:
        text = message.get("message") or ""
        if exclude_html:
            return text
        from .telegram_cache import TelegramCache
        entities = [TelegramCache.reconstruct_tl_object(e) for e in (message.get("entities") or [])]
        return unparse(text, entities)
    if isinstance(message, dict) or hasattr(message, "caption_entities"):
        from aiogram.types import MessageEntity
        from aiogram.utils.text_decorations import html_decoration
        fields = message if isinstance(message, dict) else message.model_dump(exclude_none=True)
        key = "text" if fields.get("text") is not None else "caption"
        text = fields.get(key) or ""
        if exclude_html:
            return text
        entities = []
        for data in fields.get("entities" if key == "text" else "caption_entities") or ():
            entity = MessageEntity.model_validate(data)
            if entity.url:
                entity = entity.model_copy(update={"url": escape(entity.url, quote=True)})
            entities.append(entity)
        return html_decoration.unparse(text, entities)
    text = getattr(message, "message", None) or ""
    return text if exclude_html else unparse(text, getattr(message, "entities", None))


def set_message_text(message, value, *, exclude_html=False):
    """Replace text and formatting together, including for a detached Telethon message."""
    message.message, message.entities = (value, []) if exclude_html else parse(value)
    message._text = None


_COMMAND = re.compile(r"^/[A-Za-z0-9_]+(?:@[A-Za-z0-9_]+)?(?:\s|$)")


def _is_command(text: str) -> bool:
    return bool(_COMMAND.match(text.strip()))


def _keep_raw(text, exclude_html: bool) -> bool:
    return exclude_html or not isinstance(text, str) or not text.strip() or _is_command(text)


class HTMLMessageClient:
    """Telethon mixin shared by all personal-account client factories."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        import sys

        from .lev_cards import tg_kit

        self._cards = tg_kit is not None
        if self._cards:
            self.parse_mode = sys.modules[__name__]

    async def send_message(self, entity, message="", *args, exclude_html=False, **kwargs):
        if not self._cards or _keep_raw(message, exclude_html) or args:
            if exclude_html:
                kwargs["parse_mode"] = None
            return await super().send_message(entity, message, *args, **kwargs)
        return await self._deliver_user(entity, message, message_id=None, kwargs=kwargs)

    async def edit_message(self, entity, message=None, text=None, *args, exclude_html=False, **kwargs):
        if not self._cards or _keep_raw(text, exclude_html) or args:
            if exclude_html:
                kwargs["parse_mode"] = None
            return await super().edit_message(entity, message, *args, text=text, **kwargs)
        message_id = message if isinstance(message, int) else getattr(message, "id", None)
        return await self._deliver_user(entity, text, message_id=message_id, kwargs=kwargs)

    async def send_file(self, *args, exclude_html=False, **kwargs):
        caption = kwargs.get("caption")
        if self._cards and not _keep_raw(caption, exclude_html):
            kwargs["caption"] = _caption_html(caption)
            kwargs["parse_mode"] = self.parse_mode
        elif exclude_html:
            kwargs["parse_mode"] = None
        return await super().send_file(*args, **kwargs)

    async def _deliver_user(self, entity, text: str, *, message_id: int | None, kwargs: dict):
        import asyncio

        import tg_kit

        from .lev_cards import message_card

        card = message_card(text, literal=False)
        loop = asyncio.get_running_loop()
        held: dict = {}
        send_kwargs = {key: value for key, value in kwargs.items() if key != "parse_mode"}

        def api(method: str, payload: dict) -> dict:
            if method == "sendRichMessage" or payload.get("rich_message"):
                return {"ok": False, "description": "user account"}
            body = payload.get("text") or ""
            if method == "editMessageText":
                coro = super(HTMLMessageClient, self).edit_message(
                    entity, message_id, text=body, parse_mode=self.parse_mode, **send_kwargs
                )
            elif method == "sendMessage":
                coro = super(HTMLMessageClient, self).send_message(
                    entity, body, parse_mode=self.parse_mode, **send_kwargs
                )
            else:
                return {"ok": False, "description": method}
            try:
                msg = asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=60)
            except Exception as exc:
                return {"ok": False, "description": str(exc)}
            held.setdefault("msg", msg)
            return {"ok": True, "result": {"message_id": getattr(msg, "id", message_id)}}

        chat_id = entity if isinstance(entity, int) else getattr(entity, "id", None)
        result = await asyncio.to_thread(tg_kit.deliver, api, chat_id, card, message_id=message_id)
        if not result.get("ok"):
            raise RuntimeError(str(result.get("description") or "delivery failed"))
        return held.get("msg")


def _caption_html(text: str) -> str:
    """File captions stay on the file. `deliver` has no sendDocument, so this is the standard-HTML card."""
    import tg_kit

    from .lev_cards import message_card

    return tg_kit.rich_to_standard_html(tg_kit.icons_off(tg_kit.prepare(message_card(text))))
