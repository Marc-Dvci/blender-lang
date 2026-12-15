"""Add-on preferences: which model answers, and how."""

from __future__ import annotations

import json
import os
import urllib.parse

import bpy

from .llm import Endpoint

PROVIDERS = {
    "GATEWAY": {
        "label": "OpenUI Gateway",
        "base_url": "https://api.thesys.dev/v1",
        "model": "google/gemini-3.6-flash-free",
        "env": "THESYS_API_KEY",
        "hint": "Get a key at console.thesys.dev/keys (free models included)",
    },
    "OPENAI": {
        "label": "OpenAI-compatible",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5.6-mini",
        "env": "OPENAI_API_KEY",
        "hint": "Any endpoint that serves /chat/completions with streaming",
    },
    "OLLAMA": {
        "label": "Ollama (local)",
        "base_url": "http://localhost:11434/v1",
        "model": "qwen3:8b",
        "env": "",
        "hint": "Runs on this machine; no key needed",
    },
}


def _provider_changed(self: BlenderLangPreferences, _context: bpy.types.Context) -> None:
    preset = PROVIDERS[self.provider]
    self.base_url = preset["base_url"]
    self.model = preset["model"]


class BlenderLangPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    provider: bpy.props.EnumProperty(  # type: ignore[valid-type]
        name="Provider",
        items=[(key, p["label"], p["hint"]) for key, p in PROVIDERS.items()],
        default="GATEWAY",
        update=_provider_changed,
    )
    base_url: bpy.props.StringProperty(  # type: ignore[valid-type]
        name="Base URL", default=PROVIDERS["GATEWAY"]["base_url"]
    )
    model: bpy.props.StringProperty(  # type: ignore[valid-type]
        name="Model", default=PROVIDERS["GATEWAY"]["model"]
    )
    api_key: bpy.props.StringProperty(  # type: ignore[valid-type]
        name="API key",
        subtype="PASSWORD",
        description="Leave empty to read it from the provider's environment variable",
    )
    temperature: bpy.props.FloatProperty(  # type: ignore[valid-type]
        name="Temperature", default=0.2, min=0.0, max=2.0
    )
    max_tokens: bpy.props.IntProperty(  # type: ignore[valid-type]
        name="Max tokens", default=6000, min=256, max=64000
    )
    extra_body: bpy.props.StringProperty(  # type: ignore[valid-type]
        name="Extra request JSON",
        description='Merged into every request, for example {"enable_thinking": false}',
        default="",
    )
    monid_key: bpy.props.StringProperty(  # type: ignore[valid-type]
        name="Monid key",
        subtype="PASSWORD",
        description="Lets answers find and pay services that make objects and patterns. Leave empty to read $MONID_API_KEY",
    )
    monid_limit: bpy.props.FloatProperty(  # type: ignore[valid-type]
        name="Most one run may cost ($)",
        description="A run that costs more is refused before anything is spent",
        default=0.5,
        min=0.0,
        soft_max=5.0,
        precision=2,
    )
    pinned_program: bpy.props.StringProperty(default="", options={"HIDDEN"})  # type: ignore[valid-type]

    show_source: bpy.props.BoolProperty(  # type: ignore[valid-type]
        name="Show answer details",
        description="Statement count, timings and errors under each answer",
        default=True,
    )

    def draw(self, _context: bpy.types.Context) -> None:
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "provider")
        layout.prop(self, "base_url")
        layout.prop(self, "model")
        row = layout.row()
        row.prop(self, "api_key")
        env = PROVIDERS[self.provider]["env"]
        if env and not self.api_key:
            found = "found" if os.environ.get(env) else "not set"
            layout.label(text=f"Using ${env} ({found})", icon="INFO")
        layout.label(text=PROVIDERS[self.provider]["hint"], icon="QUESTION")
        col = layout.column(heading="Request")
        col.prop(self, "temperature")
        col.prop(self, "max_tokens")
        col.prop(self, "extra_body")
        col = layout.column(heading="Make new things")
        col.prop(self, "monid_key")
        col.prop(self, "monid_limit")
        if not self.monid_key:
            found = "found" if self.monid() else "not set"
            col.label(text=f"Using $MONID_API_KEY ({found}). Get a key at app.monid.ai", icon="INFO")
        layout.prop(self, "show_source")

    def monid(self) -> str:
        return self.monid_key or os.environ.get("MONID_API_KEY", "")

    def endpoint(self) -> Endpoint:
        env = PROVIDERS[self.provider]["env"]
        key = self.api_key or (os.environ.get(env, "") if env else "")
        try:
            extra = json.loads(self.extra_body) if self.extra_body.strip() else {}
        except json.JSONDecodeError:
            extra = {}
        return Endpoint(
            base_url=self.base_url,
            model=self.model,
            api_key=key,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            extra_body=extra if isinstance(extra, dict) else {},
        )


def needs_key(context: bpy.types.Context | None = None) -> bool:
    """Whether the chosen service needs a key: a server on this machine (Ollama, LM Studio) does not."""
    prefs = get(context)
    host = urllib.parse.urlparse(prefs.base_url).hostname or ""
    return bool(PROVIDERS[prefs.provider]["env"]) and host not in {"localhost", "127.0.0.1", "::1"}


def get(context: bpy.types.Context | None = None) -> BlenderLangPreferences:
    ctx = context or bpy.context
    return ctx.preferences.addons[__package__].preferences  # type: ignore[no-any-return]


classes = (BlenderLangPreferences,)
