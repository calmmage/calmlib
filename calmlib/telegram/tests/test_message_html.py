from types import SimpleNamespace

from telethon import types

from calmlib.telegram import get_message_text, set_message_text
from calmlib.telegram.models import TelegramMessage
from calmlib.telegram.message_html import parse, unparse


def test_caption_roundtrip_through_detached_cache():
    html = ('<blockquote>🎉 В <a href="https://example.org/?x=1&amp;y=2">школу</a></blockquote>\n'
            '<blockquote expandable>29 <tg-emoji emoji-id="5274096818739781814">🧑‍💻</tg-emoji></blockquote>\n'
            '<tg-spoiler>x &lt; y</tg-spoiler>\n<pre><code class="language-py"> a &amp; b</code></pre>')
    obj = SimpleNamespace(message="", entities=[])
    wrapper = TelegramMessage(obj)
    wrapper.text = html
    assert wrapper.text == html
    assert get_message_text(obj, exclude_html=True) == "🎉 В школу\n29 🧑‍💻\nx < y\n a & b"
    link = next(e for e in obj.entities if isinstance(e, types.MessageEntityTextUrl))
    assert (link.offset, link.length) == (5, 5)
    set_message_text(obj, "<b>literal</b>", exclude_html=True)
    assert obj.entities == []
    assert wrapper.text == "&lt;b&gt;literal&lt;/b&gt;"
    assert TelegramMessage(obj, exclude_html=True).text == "<b>literal</b>"


def test_whitespace_and_literal_mail_link_label():
    text = '  <a href="mailto:a@example.org">write</a>  '
    assert unparse(*parse(text)) == text


def test_bot_api_caption_preserves_anchor_and_emoji_id():
    msg = {"caption": "🎉 школа 🧑‍💻", "caption_entities": [
        {"type": "text_link", "offset": 3, "length": 5, "url": "https://x.test/?a=1&b=2"},
        {"type": "custom_emoji", "offset": 9, "length": 5, "custom_emoji_id": "5274096818739781814"}]}
    assert get_message_text(msg) == ('🎉 <a href="https://x.test/?a=1&amp;b=2">школа</a> '
                                     '<tg-emoji emoji-id="5274096818739781814">🧑‍💻</tg-emoji>')
    assert get_message_text(msg, exclude_html=True) == msg["caption"]
