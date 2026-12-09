"""Port of lang-core src/runtime/__tests__/store.test.ts."""

from __future__ import annotations

import pytest

from openui_lang.parser.parser import create_parser, create_streaming_parser
from openui_lang.runtime.store import create_store

# From an end-to-end chat run: a long $ingredients list and a `@Each($dishes` tail.
PROGRAM = (
    "root = Col([shopping, copyButton, dinnerCards], 4)\n"
    '$ingredients = ["500 g (about 1 lb) ground beef", "12 small tortillas or taco shells", '
    '"1 packet taco seasoning (about 28 g / 1 oz)", "1 small head lettuce", "2 medium tomatoes", '
    '"1 small onion", "150 g (about 1½ cups) shredded cheddar", "2 avocados", '
    '"200 g (about ¾ cup) salsa", "150 g (about ⅔ cup) sour cream", "2 limes"]\n'
    "$checked = []\n"
    '$dishes = [{name: "Lemon chicken pasta", time: "30 minutes"}, '
    '{name: "Chickpea and spinach curry", time: "35 minutes"}]\n'
    'shopping = Card([Col(@Each($ingredients, "item", Pressable([Text(item)], '
    "@Set($checked, @Toggle($checked, item)), @Includes($checked, item))))])\n"
    'copyButton = Button("Copy whole shopping list", @CopyToClipboard(@Join($ingredients, "\\n")))\n'
    'dinnerCards = Grid(@Each($dishes, "dish", Card([Title(dish.name), '
    'Button("Get recipe", @ToAssistant("Recipe for " + dish.name, {dishName: dish.name}))])))\n'
)

schema: dict = {}


def stream_into(store, on_step=None):
    sp = create_streaming_parser(schema, "Col")
    for end in range(20, len(PROGRAM) + 20, 20):
        text = PROGRAM[:end]
        store.initialize(sp.set(text)["stateDeclarations"], {})
        if on_step is not None:
            on_step(text)


def test_ends_with_batch_parse_state():
    store = create_store()
    stream_into(store)
    batch = create_parser(schema, "Col").parse(PROGRAM)["stateDeclarations"]
    assert store.get_snapshot() == batch
    assert len(store.get("$ingredients")) == 11
    assert sorted(store.get_snapshot().keys()) == ["$checked", "$dishes", "$ingredients"]


def test_keeps_a_value_the_user_set_mid_stream():
    store = create_store()

    def on_step(text):
        current = store.get("$checked")
        if "$checked = []\n" in text and not (current or []):
            store.set("$checked", ["2 limes"])

    stream_into(store, on_step)
    assert store.get("$checked") == ["2 limes"]
    assert len(store.get("$ingredients")) == 11


@pytest.mark.parametrize("end", ["", "\n"])
def test_declares_a_name_that_ends_the_program(end):
    src = f"root = Col([Input(email)])\nemail = $email{end}"
    sp = create_streaming_parser(schema, "Col")
    store = create_store()
    for i in range(5, len(src), 5):
        store.initialize(sp.set(src[:i])["stateDeclarations"], {})
    store.initialize(sp.set(src, True)["stateDeclarations"], {})
    batch = create_parser(schema, "Col").parse(src)["stateDeclarations"]
    assert batch == {"$email": None}
    assert store.get_snapshot() == batch


def test_pristine_reset_value_can_still_be_replaced():
    store = create_store()
    store.initialize({"$title": "Quarterly rev"}, {})
    store.set("$title", "user edit")
    store.set("$title", "Quarterly rev", pristine=True)
    store.initialize({"$title": "Quarterly revenue"}, {})
    assert store.get("$title") == "Quarterly revenue"
