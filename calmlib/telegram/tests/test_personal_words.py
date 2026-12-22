"""Messages from a personal account carry the person's exact words, never a restyled card."""
import asyncio

import pytest

from calmlib.telegram import message_html


class Recorder:
    def __init__(self):
        self.sent = []

    async def send_message(self, *args, **kwargs):
        self.sent.append((args, kwargs))

    edit_message = send_file = send_message


class Client(message_html.HTMLMessageClient, Recorder):
    pass


@pytest.mark.parametrize("text", ["Привет! Как дела?", "a < b & c", "/start", "First line.\nSecond.", "<b>x</b> y"])
def test_words_are_untouched(text):
    client = Client()
    asyncio.run(client.send_message(1, text))
    asyncio.run(client.edit_message(1, 2, text))
    asyncio.run(client.send_file(1, "a.png", caption=text))
    assert client.sent == [((1, text), {}), ((1, 2, text), {}), ((1, "a.png"), {"caption": text})]
    assert client.parse_mode is message_html


def test_plain_text_survives_the_html_layer_and_can_skip_it():
    assert message_html.parse("Привет! Как дела? a < b & c") == ("Привет! Как дела? a < b & c", [])
    client = Client()
    asyncio.run(client.send_message(1, "<b>literal</b>", exclude_html=True))
    assert client.sent == [((1, "<b>literal</b>"), {"parse_mode": None})]
