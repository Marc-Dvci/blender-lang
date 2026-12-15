"""The Monid client against a local server that answers as the service does. Nothing here spends anything."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "extension" / "blender_lang" / "monid.py"
spec = importlib.util.spec_from_file_location("blender_lang_monid", SOURCE)
assert spec and spec.loader
monid = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = monid  # dataclasses look their module up
spec.loader.exec_module(monid)


def usd(value: float, kind: str = "PER_CALL") -> dict[str, Any]:
    return {"type": kind, "amount": {"value": value, "currency": "USD"}}


# The shapes of three real makers, as Monid's inspect gave them on 15 December 2026.
SCULPTOR = {
    "providerName": "Sculptor",
    "description": "Generate a detailed, textured 3D model from a text prompt.",
    "input": {
        "body": {
            "required": ["prompt", "model", "texture"],
            "properties": {
                "prompt": {"type": "string", "maxLength": 40},
                "model": {"type": "string", "enum": ["new", "steady"]},
                "texture": {"type": "boolean"},
                "face_limit": {"type": "integer"},
                "quad": {"type": "boolean"},
            },
        }
    },
    "price": {
        **usd(0.1, "TIERED"),
        "tiers": [
            {"when": {"model": "new"}, "price": usd(0.3), "role": "primary"},
            {"when": {"model": "steady"}, "price": usd(0.1), "role": "primary"},
            {"when": {"texture": True}, "price": usd(0.1)},
            {"when": {"quad": True}, "price": usd(0.05)},
        ],
    },
    "metrics": {"runTimeMs": {"p50": 84993}},
}
MESHER = {
    "providerName": "Mesher",
    "input": {
        "body": {
            "required": ["prompt"],
            "properties": {
                "prompt": {"type": "string"},
                "ai_model": {"type": "string", "enum": ["big", "lite"]},
                "detail": {"type": "string", "enum": ["standard", "4k"]},
            },
        }
    },
    "price": {
        **usd(0.15, "PER_UNIT_MATRIX"),
        "selectors": [{"key": "ai_model"}, {"key": "detail", "default": "standard"}],
        "variants": [
            {"when": {"ai_model": "big", "detail": "standard"}, "price": usd(0.6)},
            {"when": {"ai_model": "lite", "detail": "standard"}, "price": usd(0.15)},
            {"when": {"ai_model": "lite", "detail": "4k"}, "price": usd(0.9)},
        ],
    },
}
FROM_PHOTO = {
    "input": {"body": {"required": ["image_url"], "properties": {"image_url": {"type": "string"}}}},
    "price": usd(0.2),
}
CARDS = {"/sculpt": SCULPTOR, "/mesh": MESHER, "/photo": FROM_PHOTO}
GLB = "https://files.example/run/cactus.glb?Signature=abc"


class Service(BaseHTTPRequestHandler):
    log: list[tuple[str, str, Any]] = []
    output: Any = {"model_url": GLB, "preview": "https://files.example/run/cactus.webp"}
    ends: str = "COMPLETED"

    def log_message(self, *_args: Any) -> None:
        pass

    def reply(self, body: Any, status: int = 200) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        type(self).log.append(("GET", self.path, None))
        if self.path == "/v1/wallet/balance":
            return self.reply({"balance": {"value": 0.8, "currency": "USD"}})
        polls = sum(1 for verb, path, _ in self.log if verb == "GET" and path.startswith("/v1/runs/"))
        if polls < 2:
            return self.reply({"runId": "r1", "status": "RUNNING"})
        self.reply({"runId": "r1", "status": self.ends, "cost": {"value": 0.2}, "output": self.output})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).log.append(("POST", self.path, body))
        if self.headers["Authorization"] != "Bearer good":
            return self.reply({"code": 401, "message": "no"}, 401)
        if self.path == "/v1/discover/endpoints":
            return self.reply({"items": [{"provider": "acme", "endpoint": e} for e in CARDS]})
        if self.path == "/v1/inspect":
            return self.reply(CARDS[body["endpoint"]])
        self.reply({"runId": "r1", "status": "RUNNING"}, 202)


@pytest.fixture
def service() -> Iterator[type[Service]]:
    handler = type("Handler", (Service,), {"log": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    handler.url = f"http://127.0.0.1:{server.server_port}"  # type: ignore[attr-defined]
    yield handler
    server.shutdown()
    server.server_close()


def client(service: Any, key: str = "good") -> Any:
    return monid.Monid(key, service.url)


def test_makers_are_listed_cheapest_first_with_the_price_of_the_request_they_will_get(service: Any) -> None:
    makers = client(service).makers("model", "a small round cactus")
    assert [(m.name, m.price, m.exact) for m in makers] == [
        ("Mesher", "$0.15", True),
        ("Sculptor", "$0.20", True),
    ]
    assert makers[1].body == {
        "prompt": "a small round cactus",
        "texture": True,
        "face_limit": 20000,
        "model": "steady",
    }
    assert round(makers[1].typical) == 85
    # Asking is free: nothing was run.
    assert not [path for _, path, _ in service.log if path == "/v1/run"]
    assert service.log[0][2]["category"] == "3d-generation"


def test_a_maker_that_needs_more_than_words_is_not_offered(service: Any) -> None:
    assert client(service).maker("acme", "/photo", "model", "a cactus") is None


def test_a_long_prompt_is_cut_to_what_the_maker_takes(service: Any) -> None:
    maker = client(service).maker("acme", "/sculpt", "model", "x" * 100)
    assert len(maker.body["prompt"]) == 40


def test_a_run_is_followed_to_its_file(service: Any) -> None:
    c = client(service)
    made = c.make(c.maker("acme", "/sculpt", "model", "a cactus"), "model", wait=0.01)
    assert (made.url, made.cost, made.maker) == (GLB, 0.2, "Sculptor")
    sent = next(body for verb, path, body in service.log if path == "/v1/run")
    assert sent["input"]["body"]["prompt"] == "a cactus"


def test_a_run_that_completes_with_nothing_is_a_failure(service: Any) -> None:
    service.output = {"message": "The prompt was refused"}
    c = client(service)
    with pytest.raises(monid.MonidError, match="Sculptor made nothing: The prompt was refused"):
        c.make(c.maker("acme", "/sculpt", "model", "a cactus"), "model", wait=0.01)


def test_stop_ends_the_run_at_the_service_too(service: Any) -> None:
    c = client(service)
    with pytest.raises(monid.MonidError, match="Stopped"):
        c.make(c.maker("acme", "/sculpt", "model", "a cactus"), "model", cancelled=lambda: True, wait=0.01)
    assert ("POST", "/v1/runs/r1/stop", {}) in service.log


def test_a_refused_key_is_said_in_one_sentence_without_the_key(service: Any) -> None:
    with pytest.raises(monid.MonidError) as error:
        client(service, "secret-key").makers("model")
    assert (
        str(error.value) == "Monid refused the key. Check it in Edit > Preferences > Add-ons > Blender Lang."
    )


def test_only_https_files_of_the_right_kind_are_taken() -> None:
    output = {"a": "http://files.example/x.glb", "b": ["https://files.example/y.png", {"c": GLB}]}
    assert list(monid.files(output, (".glb",))) == [(GLB, ".glb")]
    with pytest.raises(monid.MonidError, match="not https"):
        monid.download("http://files.example/x.glb", "unused")


def test_a_bare_link_is_known_by_its_content_type() -> None:
    # What an image maker returned on 15 December 2026, with its link shortened.
    image = {
        "download_link": "https://sfs.monid.ai/t3IS?e=1",
        "content_type": "image/jpeg",
        "link_expires_at": "x",
    }
    output = {"status": "completed", "image_count": 1, "image": image}
    assert list(monid.files(output, (".png", ".jpg"))) == [("https://sfs.monid.ai/t3IS?e=1", ".jpg")]
    assert list(monid.files(output, (".glb",))) == []


@pytest.mark.parametrize(("value", "text"), [(0.2, "$0.20"), (0.0035, "$0.0035"), (1, "$1.00"), (0, "$0.00")])
def test_money_keeps_the_cents_that_matter(value: float, text: str) -> None:
    assert monid.money(value) == text


def test_a_price_metered_on_the_output_is_an_estimate() -> None:
    tiers = [{"selector": {"in": "output"}, "price": usd(0.001, "PER_UNIT")}]
    assert monid.price_of({**usd(0.03, "TIERED"), "tiers": tiers}, {"prompt": "x"}) == (0.03, False)
