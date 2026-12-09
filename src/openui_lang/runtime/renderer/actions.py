"""Action triggering. Port of lang-core src/runtime/renderer/actions.ts."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Callable

from ..._js import UNDEFINED, is_nullish
from ...parser.builtins import ACTION_STEPS
from ...parser.types import ActionEvent, ParseResult
from ..evaluator import EvaluationContext, evaluate
from ..query_manager import QueryManager
from ..store import Store


@dataclass(slots=True)
class TriggerActionDeps:
    bundle_blocked: bool
    query_manager: QueryManager
    evaluation_context: EvaluationContext
    store: Store
    actions: dict[str, Any] | None
    get_form_payload: Callable[[str | None], dict[str, Any]]
    on_action: Callable[[], Callable[[ActionEvent], None] | None]
    get_parse_result: Callable[[], ParseResult | None]


def create_trigger_action(deps: TriggerActionDeps) -> Callable[..., Any]:
    """Trigger an action: an ActionPlan runs steps in order; a legacy config or nothing fires
    continue_conversation with the label."""

    async def trigger(
        user_message: str, form_name: str | None = None, action: dict[str, Any] | None = None
    ) -> None:
        if deps.bundle_blocked:
            return
        handler = deps.on_action()

        # Legacy action config path (v0.1 compat): {type?, params?}.
        if action is not None and "steps" not in action:
            form_payload = deps.get_form_payload(form_name)
            action_type = action.get("type") or "continue_conversation"
            # Only a real call delivers a custom action; a legacy object cannot pose as one.
            if deps.actions is not None and action_type in deps.actions:
                return
            params = dict(action.get("params") or {})
            # v0.1 compat: url and context were top-level, not in params.
            if action.get("url"):
                params["url"] = action["url"]
            if action.get("context"):
                params["context"] = action["context"]
            if handler is not None:
                handler(_event(action_type, params, user_message, form_payload, form_name))
            return

        # ActionPlan path: sequential steps with halt-on-mutation-failure.
        # Form state is read per step so an earlier @Set in the same plan is visible.
        steps = (action or {}).get("steps")
        if steps is not None:
            for step in steps:
                t = step["type"]
                if t == ACTION_STEPS["Run"]:
                    if step["refType"] == "mutation":
                        result = deps.get_parse_result()
                        mn = next(
                            (
                                m
                                for m in (result["mutationStatements"] if result is not None else [])
                                if m["statementId"] == step["statementId"]
                            ),
                            None,
                        )
                        evaluated_args = (
                            evaluate(mn["argsAST"], deps.evaluation_context)
                            if mn is not None and mn["argsAST"] is not None
                            else {}
                        )
                        ok = await deps.query_manager.fire_mutation(step["statementId"], evaluated_args)
                        if not ok:
                            return  # halt on failure
                    else:
                        deps.query_manager.invalidate([step["statementId"]])
                elif t == ACTION_STEPS["ToAssistant"]:
                    if handler is not None:
                        params = {"context": step["context"]} if "context" in step else {}
                        handler(
                            _event(
                                "continue_conversation",
                                params,
                                step["message"],
                                deps.get_form_payload(form_name),
                                form_name,
                            )
                        )
                elif t == ACTION_STEPS["OpenUrl"]:
                    if handler is not None:
                        handler(
                            _event(
                                "open_url",
                                {"url": step["url"]},
                                "",
                                deps.get_form_payload(form_name),
                                form_name,
                            )
                        )
                elif t == "custom_action":
                    if handler is not None:
                        handler(
                            _event(
                                step["name"],
                                step["params"],
                                "",
                                deps.get_form_payload(form_name),
                                form_name,
                            )
                        )
                elif t == ACTION_STEPS["Set"]:
                    if step.get("valueAST") is None:
                        print(
                            f"[openui] Set action for {step['target']} has no valueAST — skipping",
                            file=sys.stderr,
                        )
                        continue
                    value = evaluate(step["valueAST"], deps.evaluation_context)
                    deps.store.set(step["target"], value)
                elif t == ACTION_STEPS["Reset"]:
                    result = deps.get_parse_result()
                    decls = result["stateDeclarations"] if result is not None else {}
                    for target in step["targets"]:
                        default = decls.get(target, UNDEFINED)
                        deps.store.set(target, None if is_nullish(default) else default, pristine=True)
            return

        # Default: continue_conversation with the label.
        if handler is not None:
            handler(
                _event(
                    "continue_conversation", {}, user_message, deps.get_form_payload(form_name), form_name
                )
            )

    return trigger


def _event(
    event_type: str,
    params: dict[str, Any],
    message: str,
    form_payload: dict[str, Any],
    form_name: str | None,
) -> ActionEvent:
    event: ActionEvent = {
        "type": event_type,
        "params": params,
        "humanFriendlyMessage": message,
        "formState": form_payload,
    }
    if form_name is not None:
        event["formName"] = form_name
    return event
