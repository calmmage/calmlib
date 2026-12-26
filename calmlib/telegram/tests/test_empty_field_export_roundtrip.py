"""Independent edges for the empty-field Telegram export.

The save path cleans once, before Telethon base64-encodes bytes. These
fixtures are fictional. They do not open a session or read a cache file
outside tmp_path.
"""

import datetime
import json

from telethon.tl import types
from telethon.tl.patched import Message
from telethon.tl.types import (
    Channel,
    Chat,
    ChatPhotoEmpty,
    DialogFilter,
    DialogFilterDefault,
    TextWithEntities,
    User,
    UserProfilePhoto,
)
from telethon.tl.types.messages import DialogFilters

from calmlib.telegram.models import TelegramChat, TelegramMessage
from calmlib.telegram.telegram_cache import (
    TelegramCache,
    _cleaned_tl_dict,
    _preserve_required_tl_field,
    _reconstruct_tl_class,
    _required_tl_params,
)
from calmlib.utils import cleanup_none

DATE = datetime.datetime(2026, 9, 17, 12, 0, tzinfo=datetime.timezone.utc)
EMPTIES = (None, [], {}, False, "")


def _cache():
    cache = object.__new__(TelegramCache)
    return cache


def _roundtrip(obj, none_entities=EMPTIES):
    stored = _cleaned_tl_dict(obj, none_entities)
    decoded = json.loads(json.dumps(stored))
    restored = TelegramCache.reconstruct_tl_object(decoded)
    return stored, restored


def test_empty_message_text_stays_a_string_and_serializes():
    original = Message(
        id=11,
        peer_id=types.PeerUser(user_id=1),
        date=DATE,
        message="",
        out=False,
        views=0,
        forwards=0,
        reply_to=types.MessageReplyHeader(reply_to_msg_id=0, poll_option=b""),
    )
    stored, restored = _roundtrip(original)
    assert stored["message"] == ""
    assert stored["views"] == 0
    assert stored["forwards"] == 0
    assert stored["reply_to"]["reply_to_msg_id"] == 0
    assert stored["reply_to"]["poll_option"] == ""
    assert "out" not in stored

    assert isinstance(restored, Message)
    assert restored.message == ""
    assert restored.date == DATE
    assert restored.views == 0
    assert restored.forwards == 0
    assert restored.reply_to.reply_to_msg_id == 0
    assert restored.reply_to.poll_option == b""
    assert bytes(restored) == bytes(original)
    assert TelegramMessage(restored).text == ""
    assert TelegramMessage(restored).reply_to_msg_id == 0


def test_participant_keeps_zero_empty_text_and_photo_bytes(tmp_path):
    original = User(
        id=5,
        access_hash=0,
        bot=False,
        premium=True,
        first_name="",
        phone="",
        photo=UserProfilePhoto(
            photo_id=0, dc_id=2, has_video=False, stripped_thumb=b""
        ),
        bot_active_users=0,
    )
    cache = _cache()
    cache._root_path = tmp_path
    cache._save_participants(5, [original])
    loaded = cache._load_participants(5)

    assert len(loaded) == 1
    restored = loaded[0]
    assert type(restored) is User
    assert type(restored.photo) is UserProfilePhoto
    assert restored.photo.stripped_thumb == b""
    assert restored.photo.photo_id == 0
    assert restored.access_hash == 0
    assert restored.bot_active_users == 0
    assert restored.premium is True
    assert restored.first_name == ""
    assert restored.phone == ""
    assert bytes(restored) == bytes(original)

    stored = json.loads((tmp_path / "participants_5.json").read_text())[0]
    assert stored["access_hash"] == 0
    assert "bot" not in stored
    assert stored["first_name"] == ""


def test_dialog_entity_and_filter_file_roundtrip(tmp_path):
    chat = Chat(
        id=3,
        title="",
        photo=ChatPhotoEmpty(),
        participants_count=0,
        date=DATE,
        version=0,
        creator=False,
    )
    channel = Channel(
        id=77,
        title="room",
        photo=ChatPhotoEmpty(),
        date=DATE,
        broadcast=True,
        megagroup=False,
        access_hash=0,
    )
    cache = _cache()
    entities_path = tmp_path / "dialog_entities.json"
    cache._save_dialog_entities([chat, channel], output_path=entities_path)
    loaded = cache._load_dialog_entities(entities_path)

    assert type(loaded[0]) is Chat
    assert type(loaded[0].photo) is ChatPhotoEmpty
    assert loaded[0].title == ""
    assert loaded[0].participants_count == 0
    assert loaded[0].version == 0
    assert loaded[0].date == DATE
    assert bytes(loaded[0]) == bytes(chat)
    assert hasattr(loaded[0], "_namespace_data")

    assert type(loaded[1]) is Channel
    assert loaded[1].broadcast is True
    assert loaded[1].access_hash == 0
    assert loaded[1].date == DATE
    assert bytes(loaded[1]) == bytes(channel)

    peers = [
        types.InputPeerEmpty(),
        types.InputPeerUser(user_id=0, access_hash=0),
        types.InputPeerEmpty(),
    ]
    filt = DialogFilter(
        id=2,
        title=TextWithEntities(text="", entities=[]),
        pinned_peers=[],
        include_peers=peers,
        exclude_peers=[],
        contacts=False,
        groups=True,
        emoticon="",
        color=0,
    )
    filters = DialogFilters(
        filters=[DialogFilterDefault(), filt], tags_enabled=False
    )
    filters_path = tmp_path / "dialog_filters.json"
    cache._save_raw_dialog_filters(filters, output_path=filters_path)
    restored = cache._load_raw_dialog_filters(filters_path)

    assert type(restored) is DialogFilters
    assert type(restored.filters[0]) is DialogFilterDefault
    assert type(restored.filters[1]) is DialogFilter
    include = restored.filters[1].include_peers
    assert [type(peer) for peer in include] == [
        types.InputPeerEmpty,
        types.InputPeerUser,
        types.InputPeerEmpty,
    ]
    assert include[1].user_id == 0
    assert include[1].access_hash == 0
    assert restored.filters[1].pinned_peers == []
    assert restored.filters[1].title.text == ""
    assert restored.filters[1].title.entities == []
    assert restored.filters[1].color == 0
    assert restored.filters[1].groups is True
    assert restored.filters[1].emoticon == ""
    assert bytes(restored) == bytes(filters)

    raw = json.loads(filters_path.read_text())
    assert raw["_"] == "DialogFilters"
    assert "tags_enabled" not in raw
    assert "contacts" not in raw["filters"][1]


def test_fictional_type_keeps_list_positions_and_drops_unknown_vectors():
    data = {
        "_": "NotARealType",
        "id": 0,
        "flag": False,
        "sizes": [],
        "rows": [0, False, "", None, {"_": "NotARealType", "sizes": []}, {"n": 1}],
    }
    cleanup_none(
        data, none_entities=EMPTIES, preserve=_preserve_required_tl_field
    )
    assert data["_"] == "NotARealType"
    assert data["id"] == 0
    assert "flag" not in data
    assert "sizes" not in data
    assert data["rows"][0] == 0
    assert data["rows"][1] is False
    assert data["rows"][2] == ""
    assert data["rows"][3] is None
    assert data["rows"][4] == {"_": "NotARealType"}
    assert data["rows"][5] == {"n": 1}

    skipped = {
        "_": "Photo",
        "id": 1,
        "access_hash": 2,
        "file_reference": b"",
        "date": DATE,
        "sizes": [],
        "dc_id": 2,
        "secret": {"flag": False, "blank": "", "sizes": []},
    }
    cleanup_none(
        skipped,
        none_entities=EMPTIES,
        skip_keys=("secret",),
        preserve=_preserve_required_tl_field,
    )
    assert skipped["sizes"] == []
    assert skipped["file_reference"] == b""
    assert skipped["secret"] == {"flag": False, "blank": "", "sizes": []}


def test_missing_vector_and_explicit_empty_vector_share_one_json_shape():
    """to_dict writes [] for a missing vector. Keeping that [] would load None as []."""
    absent = types.Photo(
        id=1,
        access_hash=2,
        file_reference=b"ab",
        date=DATE,
        sizes=[types.PhotoSizeEmpty(type="x")],
        dc_id=2,
    )
    explicit = types.Photo(
        id=1,
        access_hash=2,
        file_reference=b"ab",
        date=DATE,
        sizes=[types.PhotoSizeEmpty(type="x")],
        dc_id=2,
        video_sizes=[],
    )
    assert absent.video_sizes is None
    assert explicit.video_sizes == []
    assert absent.to_dict()["video_sizes"] == []
    assert explicit.to_dict()["video_sizes"] == []
    assert bytes(absent) != bytes(explicit)

    stored_absent, restored = _roundtrip(absent)
    stored_explicit, _restored_explicit = _roundtrip(explicit)
    assert "video_sizes" not in stored_absent
    assert stored_absent == stored_explicit
    assert restored.video_sizes is None
    assert bytes(restored) == bytes(absent)
    assert bytes(restored) != bytes(explicit)


def test_encoded_second_clean_is_not_idempotent_for_empty_bytes():
    original = Message(
        id=11,
        peer_id=types.PeerUser(user_id=1),
        date=DATE,
        message="photo",
        reply_to=types.MessageReplyHeader(reply_to_msg_id=4, poll_option=b""),
        media=types.MessageMediaPhoto(
            photo=types.Photo(
                id=1,
                access_hash=2,
                file_reference=b"",
                date=DATE,
                sizes=[],
                dc_id=2,
            )
        ),
    )
    stored, restored = _roundtrip(original)
    assert stored["media"]["photo"]["file_reference"] == ""
    assert stored["media"]["photo"]["sizes"] == []
    assert stored["reply_to"]["poll_option"] == ""
    assert type(restored.media.photo) is types.Photo
    assert restored.media.photo.file_reference == b""
    assert restored.media.photo.sizes == []
    assert restored.reply_to.poll_option == b""
    assert bytes(restored) == bytes(original)

    # Plain second pass has no preserve callback. Required empty vectors go
    # too. This is not the save path.
    again = json.loads(json.dumps(stored))
    cleanup_none(again, none_entities=EMPTIES)
    assert again != stored
    assert "file_reference" not in again["media"]["photo"]
    assert "sizes" not in again["media"]["photo"]

    # The save callback, applied after encoding, still drops optional bytes.
    # Required file_reference and sizes stay. The document is still not the
    # same as the one-pass save.
    preserved = json.loads(json.dumps(stored))
    cleanup_none(
        preserved, none_entities=EMPTIES, preserve=_preserve_required_tl_field
    )
    assert preserved != stored
    assert preserved["media"]["photo"]["file_reference"] == ""
    assert preserved["media"]["photo"]["sizes"] == []
    assert "poll_option" not in preserved["reply_to"]


def test_default_none_only_callers_still_keep_empty_containers():
    data = {
        "_": "Channel",
        "id": 0,
        "title": "",
        "megagroup": False,
        "sizes": [],
        "extra": {},
        "gone": None,
    }
    assert cleanup_none(data) is data
    assert data["title"] == ""
    assert data["megagroup"] is False
    assert data["sizes"] == []
    assert data["extra"] == {}
    assert "gone" not in data

    chat = Chat(
        id=3,
        title="",
        photo=ChatPhotoEmpty(),
        participants_count=0,
        date=DATE,
        version=0,
        creator=False,
    )
    exported = json.loads(TelegramChat.create(chat).to_json())
    assert exported["entity"]["title"] == ""
    assert exported["entity"]["creator"] is False
    assert exported["entity"]["participants_count"] == 0


def test_types_authorization_keeps_empty_country_and_required_fields():
    auth = types.Authorization(
        hash=0,
        device_model="m",
        platform="p",
        system_version="s",
        api_id=1,
        app_name="a",
        app_version="1",
        date_created=None,
        date_active=DATE,
        ip="203.0.113.4",
        country="",
        region="x",
    )
    stored, restored = _roundtrip(auth)
    assert stored["country"] == ""
    assert stored["hash"] == 0
    assert "date_created" in stored
    assert type(restored) is types.Authorization
    assert restored.country == ""
    assert restored.date_created is None
    assert bytes(restored) == bytes(auth)


def test_required_params_match_the_reconstructed_class():
    photo = _reconstruct_tl_class("Photo")
    assert photo.__module__ == "telethon.tl.types"
    assert {"sizes", "file_reference"} <= _required_tl_params("Photo")

    filters = _reconstruct_tl_class("DialogFilters")
    assert filters is DialogFilters
    assert "filters" in _required_tl_params("DialogFilters")

    auth = _reconstruct_tl_class("Authorization")
    assert auth.__module__ == "telethon.tl.types"
    assert "hash" in _required_tl_params("Authorization")
    assert "user" not in _required_tl_params("Authorization")

    assert _required_tl_params("DialogFilterDefault") == frozenset()
    assert _required_tl_params("ChatPhotoEmpty") == frozenset()
    assert _required_tl_params("NotARealType") == frozenset()
