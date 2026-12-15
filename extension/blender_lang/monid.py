"""Makers outside Blender, found and paid per call through Monid (https://monid.ai).

An answer can ask for something the scene does not have: a cactus next to the mug, a pattern for its glaze. Monid
lists the services that make it (``discover``), says what each one needs and costs (``inspect``), runs one and bills
one balance (``run``). No service is named here: any maker in the catalogue that takes a text prompt is offered, and
its request is filled from the schema it publishes.

Standard library only, and nothing of Blender: ``scene/makers.py`` calls this from a worker thread and brings the
result into the scene.
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

BASE_URL = "https://api.monid.ai"
USER_AGENT = "blender-lang/1.3.0"

# What an answer can ask for: the words and the category the catalogue is searched with, and the files a run must
# give back.
KINDS = {
    "model": ("generate a 3D model from a text prompt", "3d-generation", (".glb",)),
    "image": ("generate an image from a text prompt", "image-generation", (".png", ".jpg", ".jpeg", ".webp")),
}

# Options many makers share, set when the schema has them. Everything else keeps the maker's own default.
_WANTED: dict[str, dict[str, Any]] = {
    "model": {"texture": True, "pbr": True, "face_limit": 20000, "target_polycount": 20000},
    "image": {"aspect_ratio": "1:1", "output_format": "png"},
}

_TYPES = {
    "model/gltf-binary": ".glb",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}

_ENDED = {"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}
_MAX_FILE = 80 * 1024 * 1024


class MonidError(RuntimeError):
    """Monid, or the maker behind it, could not do what was asked; the message is shown in the answer."""


@dataclass(slots=True)
class Maker:
    """One service that makes what was asked, with the request it will get and what that request costs."""

    provider: str
    endpoint: str
    name: str
    does: str
    body: dict[str, Any]
    cost: float
    exact: bool
    typical: float = 0.0  # seconds a run usually takes, when Monid knows

    @property
    def id(self) -> str:
        return f"{self.provider} {self.endpoint}"

    @property
    def price(self) -> str:
        return ("" if self.exact else "about ") + money(self.cost)


@dataclass(slots=True)
class Made:
    """A finished run: the file it gave back, what it cost and how long it took."""

    url: str
    ending: str  # ".glb", ".jpg"
    cost: float
    seconds: float
    run_id: str = ""
    maker: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def money(value: float) -> str:
    """Dollars with the cents a reader needs: $0.20, and $0.0035 for less than a cent."""
    return f"${value:.2f}" if value == 0 or value >= 0.01 else f"${value:.4f}".rstrip("0")


# ─── prices and requests ────────────────────────────────────────────────────


def _matches(when: Any, body: dict[str, Any], defaults: dict[str, Any]) -> bool:
    return isinstance(when, dict) and all(body.get(k, defaults.get(k)) == v for k, v in when.items())


def _amount(price: Any) -> float | None:
    value = ((price or {}).get("amount") or {}).get("value")
    return float(value) if isinstance(value, int | float) else None


def price_of(price: dict[str, Any], body: dict[str, Any]) -> tuple[float, bool] | None:
    """What one run of ``body`` costs, and whether that is the exact bill or an estimate.

    Monid publishes flat prices, prices that depend on the options chosen, and prices metered on the output.
    Only the last kind is an estimate.
    """
    base = _amount(price)
    if base is None:
        return None
    kind = price.get("type")
    if kind == "PER_CALL":
        return base, True
    if kind == "PER_RESULT":
        fee = ((price.get("flatFee") or {}).get("value")) or 0.0
        return base + float(fee), True
    if kind == "PER_UNIT_MATRIX":
        defaults = {s["key"]: s["default"] for s in price.get("selectors") or [] if "default" in s}
        for variant in price.get("variants") or []:
            if _matches(variant.get("when"), body, defaults):
                amount = _amount(variant.get("price"))
                if amount is not None:
                    return amount, True
        return base, False
    if kind == "TIERED":
        tiers = [t for t in price.get("tiers") or [] if isinstance(t.get("when"), dict)]
        amounts = [_amount(t.get("price")) or 0.0 for t in tiers if _matches(t["when"], body, {})]
        return (sum(amounts), True) if amounts else (base, False)
    return base, False


def request_for(
    schema: dict[str, Any], price: dict[str, Any], kind: str, prompt: str
) -> dict[str, Any] | None:
    """The cheapest request a maker accepts for ``prompt``, or None when it needs more than words.

    Options with a fixed list of values take the value that costs least, so a maker is offered at its real lowest
    price and not at whatever its newest model asks for.
    """
    properties = schema.get("properties") or {}
    words = properties.get("prompt")
    if not isinstance(words, dict) or words.get("type") != "string":
        return None
    body: dict[str, Any] = {"prompt": prompt[: int(words.get("maxLength") or 1000)]}
    for key, value in _WANTED[kind].items():
        allowed = (properties.get(key) or {}).get("enum")
        if key in properties and (allowed is None or value in allowed):
            body[key] = value
    priced = {s.get("key") for s in price.get("selectors") or []}
    priced |= {
        k for t in price.get("tiers") or [] for k in (t.get("when") or {}) if t.get("role") == "primary"
    }
    for key, rules in properties.items():
        if key in body or not isinstance(rules, dict):
            continue
        required = key in (schema.get("required") or [])
        options = rules.get("enum")
        if options and (required or key in priced) and "default" not in rules:
            costs = [
                ((price_of(price, {**body, key: o}) or (float("inf"), False))[0], i)
                for i, o in enumerate(options)
            ]
            body[key] = options[min(costs)[1]]
        elif required and "default" not in rules:
            return None
    return body


def files(value: Any, endings: tuple[str, ...]) -> Iterator[tuple[str, str]]:
    """Every https file of these kinds in a run's output, with its ending, in the order it is written.

    Some makers name the file in the link; others give a bare link beside its content type.
    """
    if isinstance(value, str):
        parts = urllib.parse.urlparse(value)
        ending = "." + parts.path.lower().rpartition(".")[2]
        if parts.scheme == "https" and ending in endings:
            yield value, ending
    elif isinstance(value, dict):
        typed = _TYPES.get(str(value.get("content_type") or value.get("contentType")), "")
        for item in value.values():
            if typed in endings and isinstance(item, str) and item.startswith("https://"):
                yield item, typed
            else:
                yield from files(item, endings)
    elif isinstance(value, list):
        for item in value:
            yield from files(item, endings)


# ─── the service ────────────────────────────────────────────────────────────


class Monid:
    """Monid's HTTP API. Every call blocks, so call it from a worker thread."""

    def __init__(self, key: str, base_url: str = BASE_URL) -> None:
        self.key = key
        self.base_url = base_url.rstrip("/")

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        request = urllib.request.Request(
            self.base_url + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.key}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(
                request, timeout=120, context=ssl.create_default_context()
            ) as response:
                return dict(json.load(response))
        except urllib.error.HTTPError as error:
            raise MonidError(_problem(error.code, error.read())) from None
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            raise MonidError(f"Monid could not be reached: {error}") from None

    def balance(self) -> float:
        """What the account can still spend."""
        return float((self._call("GET", "/v1/wallet/balance").get("balance") or {}).get("value") or 0.0)

    def makers(self, kind: str, prompt: str = "", limit: int = 4) -> list[Maker]:
        """The services that make this kind of thing from words, cheapest first. Free: nothing is run."""
        if kind not in KINDS:
            raise MonidError(f"Ask for one of: {', '.join(KINDS)}")
        words, category, _ = KINDS[kind]
        found = self._call(
            "POST", "/v1/discover/endpoints", {"q": words, "category": category, "limit": 10, "minScore": 0.5}
        )
        cards = [(str(c.get("provider")), str(c.get("endpoint"))) for c in found.get("items") or []]
        # Each service publishes its schema and its price separately: they are asked all at once.
        with ThreadPoolExecutor(max_workers=8) as pool:
            asked = list(pool.map(lambda card: self.maker(*card, kind, prompt), cards))
        makers = [maker for maker in asked if maker is not None][:limit]
        return sorted(makers, key=lambda m: m.cost)

    def maker(self, provider: str, endpoint: str, kind: str, prompt: str) -> Maker | None:
        """One service with its request filled in and priced, or None when a prompt is not enough for it."""
        card = self._call("POST", "/v1/inspect", {"provider": provider, "endpoint": endpoint})
        price = card.get("price") or {}
        body = request_for((card.get("input") or {}).get("body") or {}, price, kind, prompt)
        cost = None if body is None else price_of(price, body)
        if body is None or cost is None:
            return None
        return Maker(
            provider=provider,
            endpoint=endpoint,
            name=str(card.get("providerName") or provider.title()),
            does=str(card.get("description") or ""),
            body=body,
            cost=cost[0],
            exact=cost[1],
            typical=float((((card.get("metrics") or {}).get("runTimeMs") or {}).get("p50")) or 0) / 1000,
        )

    def make(
        self,
        maker: Maker,
        kind: str,
        cancelled: Callable[[], bool] = lambda: False,
        wait: float = 3.0,
        patience: float = 600.0,
    ) -> Made:
        """Run a maker and wait for its file. This is the one call that spends money."""
        started = time.monotonic()
        run = self._call(
            "POST",
            "/v1/run",
            {"provider": maker.provider, "endpoint": maker.endpoint, "input": {"body": maker.body}},
        )
        run_id = str(run.get("runId") or run.get("id") or "")
        while run.get("status") not in _ENDED:
            if cancelled() or time.monotonic() - started > patience:
                self._stop(run_id)
                raise MonidError("Stopped" if cancelled() else f"{maker.name} took too long and was stopped")
            time.sleep(wait)
            run = self._call("GET", f"/v1/runs/{urllib.parse.quote(run_id)}")
        # Monid reports a run as completed even when the maker returned nothing, so the file decides.
        found = next(files(run.get("output"), KINDS[kind][2]), None)
        if run.get("status") != "COMPLETED" or found is None:
            raise MonidError(f"{maker.name} made nothing: {_reason(run)}")
        return Made(
            url=found[0],
            ending=found[1],
            cost=float((run.get("cost") or {}).get("value") or maker.cost),
            seconds=time.monotonic() - started,
            run_id=run_id,
            maker=maker.name,
        )

    def _stop(self, run_id: str) -> None:
        try:
            self._call("POST", f"/v1/runs/{urllib.parse.quote(run_id)}/stop", {})
        except MonidError:
            pass  # a run that has just ended cannot be stopped


def download(url: str, path: str) -> None:
    """Save a made file. Links are signed and short-lived, so this follows the run at once."""
    if urllib.parse.urlparse(url).scheme != "https":
        raise MonidError("The maker gave a link that is not https")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120, context=ssl.create_default_context()) as response:
            data = response.read(_MAX_FILE + 1)
    except (urllib.error.URLError, TimeoutError) as error:
        raise MonidError(f"The made file could not be downloaded: {error}") from None
    if len(data) > _MAX_FILE:
        raise MonidError("The made file is larger than 80 MB")
    with open(path, "wb") as handle:
        handle.write(data)


def _reason(run: dict[str, Any]) -> str:
    response = run.get("providerResponse") or {}
    for source in (run.get("error"), response.get("error"), run.get("message"), run.get("output")):
        if isinstance(source, dict):
            source = source.get("message") or source.get("error")
        if isinstance(source, str) and source.strip():
            return " ".join(source.split())[:200]
    status = str(run.get("status") or "unknown").lower()
    return "it returned no file" if status == "completed" else status.replace("_", " ")


def _problem(status: int, body: bytes) -> str:
    """One readable line for a refused request."""
    try:
        message = str(json.loads(body).get("message") or "")
    except (ValueError, AttributeError):
        message = ""
    if status in (401, 403):
        return "Monid refused the key. Check it in Edit > Preferences > Add-ons > Blender Lang."
    if status == 402:
        return "The Monid balance is too low for this run. Top it up at app.monid.ai."
    return f"Monid answered HTTP {status}. {' '.join(message.split())[:200]}".strip()
