"""cleanup_none keeps Telegram JSON dumps free of configured empty fields.

The save path passes (None, [], {}, False, ""). Decoded containers are new
objects, and the same options have to apply inside nested dicts and lists.
"""

import json

from calmlib.utils import cleanup_none

TELEGRAM_EMPTIES = (None, [], {}, False, "")

# Same shape as the nomination probe, plus a nonempty string and a nested zero.
PAYLOAD = {
    "id": 0,
    "none": None,
    "empty_list": [],
    "empty_dict": {},
    "nested": {"flag": False, "blank": "", "gone": None, "n": 0, "text": "hello"},
    "rows": [
        {"flag": False, "empty": []},
        {"id": 7, "text": "kept", "tags": ["a"]},
    ],
}


def _decoded(data):
    """Fresh containers, the way json.loads builds a cache document."""
    return json.loads(json.dumps(data))


def test_default_removes_only_none_and_returns_the_same_object():
    data = _decoded(PAYLOAD)
    assert cleanup_none(data) is data
    assert data == {
        "id": 0,
        "empty_list": [],
        "empty_dict": {},
        "nested": {"flag": False, "blank": "", "n": 0, "text": "hello"},
        "rows": [
            {"flag": False, "empty": []},
            {"id": 7, "text": "kept", "tags": ["a"]},
        ],
    }


def test_configured_empties_drop_nested_blanks_and_keep_zero_and_rows():
    data = _decoded(PAYLOAD)
    # Identity would miss these; the bug left decoded [] and {} in place.
    assert data["empty_list"] is not TELEGRAM_EMPTIES[1]
    assert data["empty_dict"] is not TELEGRAM_EMPTIES[2]

    cleanup_none(data, none_entities=TELEGRAM_EMPTIES)

    assert data == {
        "id": 0,
        "nested": {"n": 0, "text": "hello"},
        "rows": [{}, {"id": 7, "text": "kept", "tags": ["a"]}],
    }
    again = _decoded(data)
    cleanup_none(again, none_entities=TELEGRAM_EMPTIES)
    assert again == data


def test_skip_keys_protects_the_subtree_and_false_does_not_eat_zero():
    data = {
        "z": 0,
        "f": False,
        "blank": "",
        "secret": {"flag": False, "blank": "", "gone": None, "items": []},
        "nested": {"z": 0, "flag": False, "items": [0, False, ""]},
    }
    cleanup_none(data, none_entities=TELEGRAM_EMPTIES, skip_keys=("secret",))
    assert data == {
        "z": 0,
        "secret": {"flag": False, "blank": "", "gone": None, "items": []},
        "nested": {"z": 0, "items": [0, False, ""]},
    }


def test_preserve_keeps_a_required_empty_after_its_children_are_cleaned():
    data = {
        "_": "Box",
        "box": {"flag": False, "n": 0},
        "blank": "",
    }

    def preserve(container, key, value):
        return key == "box"

    cleanup_none(data, none_entities=TELEGRAM_EMPTIES, preserve=preserve)
    assert data == {"_": "Box", "box": {"n": 0}}


def test_parent_key_drops_when_recursion_leaves_an_empty_collection():
    data = {"wrap": {"only": None, "inner": {"flag": False}}, "keep": {"n": 1}}
    cleanup_none(data, none_entities=TELEGRAM_EMPTIES)
    assert data == {"keep": {"n": 1}}

    defaulted = {"wrap": {"only": None}}
    cleanup_none(defaulted)
    assert defaulted == {"wrap": {}}
