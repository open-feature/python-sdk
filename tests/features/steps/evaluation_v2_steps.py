from __future__ import annotations

import asyncio
import contextlib
import copy
import itertools
import json
import threading
import typing
from collections.abc import Callable, Coroutine

from behave import given, then, use_step_matcher, when

from openfeature import api
from openfeature.evaluation_context import EvaluationContext
from openfeature.event import ProviderEventDetails
from openfeature.exception import ProviderFatalError
from openfeature.flag_evaluation import FlagEvaluationOptions
from openfeature.hook import Hook, HookContext, HookHints
from openfeature.provider import Metadata
from openfeature.provider._registry import provider_registry
from openfeature.provider.no_op_provider import NoOpProvider

use_step_matcher("re")


class _BlockingInitProvider(NoOpProvider):
    def __init__(self) -> None:
        self._release = threading.Event()

    def get_metadata(self) -> Metadata:
        return Metadata(name="Blocking Init Provider")

    def initialize(self, evaluation_context: EvaluationContext) -> None:
        self._release.wait(timeout=5.0)

    def shutdown(self) -> None:
        self._release.set()


class _InitErrorProvider(NoOpProvider):
    def __init__(self, error: Exception) -> None:
        self._error = error

    def get_metadata(self) -> Metadata:
        return Metadata(name="Init Error Provider")

    def initialize(self, evaluation_context: EvaluationContext) -> None:
        raise self._error


class _StaleProvider(NoOpProvider):
    def get_metadata(self) -> Metadata:
        return Metadata(name="Stale Provider")


class _OrderedHook(Hook):
    def __init__(self, name: str, events: list[str]) -> None:
        self._name = name
        self._events = events

    def before(
        self, hook_context: HookContext, hints: HookHints
    ) -> EvaluationContext | None:
        self._events.append(f"{self._name}:before")
        return None

    def after(
        self,
        hook_context: HookContext,
        details: typing.Any,
        hints: HookHints,
    ) -> None:
        self._events.append(f"{self._name}:after")

    def error(
        self,
        hook_context: HookContext,
        exception: Exception,
        hints: HookHints,
    ) -> None:
        self._events.append(f"{self._name}:error")

    def finally_after(
        self,
        hook_context: HookContext,
        details: typing.Any,
        hints: HookHints,
    ) -> None:
        self._events.append(f"{self._name}:finally")


@given("a not ready provider")
def step_impl_not_ready_provider(context: typing.Any) -> None:
    provider = _BlockingInitProvider()
    context.cleanups.append(provider.shutdown)
    api.set_provider(provider)
    context.client = api.get_client()


@given("a error provider")
def step_impl_error_provider(context: typing.Any) -> None:
    provider = _InitErrorProvider(RuntimeError("provider initialization failed"))
    with contextlib.suppress(RuntimeError):
        api.set_provider_and_wait(provider)
    context.client = api.get_client()


@given("a fatal provider")
def step_impl_fatal_provider(context: typing.Any) -> None:
    provider = _InitErrorProvider(ProviderFatalError("fatal provider initialization"))
    with contextlib.suppress(ProviderFatalError):
        api.set_provider_and_wait(provider)
    context.client = api.get_client()


@given("a stale provider")
def step_impl_stale_provider(context: typing.Any) -> None:
    provider = _StaleProvider()
    api.set_provider_and_wait(provider)
    provider.emit_provider_stale(ProviderEventDetails(message="provider is stale"))
    context.client = api.get_client()


def _parse_context_value(value_type: str, raw_value: str) -> typing.Any:
    kind = value_type.lower()
    if kind == "string":
        return raw_value
    if kind == "integer":
        return int(raw_value)
    if kind == "float":
        return float(raw_value)
    if kind == "boolean":
        return raw_value.lower() == "true"
    raise ValueError(f"Unsupported context value type: {value_type}")


@given(
    r'a context containing a key "([^"]*)", with type "([^"]*)" and with value "([^"]*)"'
)
def step_impl_context_entry(
    context: typing.Any, key: str, value_type: str, raw_value: str
) -> None:
    existing = getattr(context, "eval_context", None) or EvaluationContext()
    attrs = dict(existing.attributes)
    attrs[key] = _parse_context_value(value_type, raw_value)
    context.eval_context = EvaluationContext(
        targeting_key=existing.targeting_key, attributes=attrs
    )


@given(r'a context containing a key "([^"]*)" with null value')
def step_impl_null_context_entry(context: typing.Any, key: str) -> None:
    existing = getattr(context, "eval_context", None) or EvaluationContext()
    attrs = dict(existing.attributes)
    attrs[key] = None  # type: ignore[assignment]
    context.eval_context = EvaluationContext(
        targeting_key=existing.targeting_key, attributes=attrs
    )


@given("an evaluation context with modifiable data")
def step_impl_modifiable_context(context: typing.Any) -> None:
    attrs = {"modifiable": "original"}
    context.modifiable_attrs = attrs
    context.eval_context = EvaluationContext(attributes=attrs)
    context.eval_ctx_snapshot = copy.deepcopy(attrs)


@given("evaluation options containing specific hooks")
def step_impl_eval_options_hooks(context: typing.Any) -> None:
    events: list[str] = []
    context.option_hook_events = events
    context.eval_options = FlagEvaluationOptions(
        hooks=[_OrderedHook("first", events), _OrderedHook("second", events)]
    )


@when("the flag was evaluated with details using the evaluation options")
def step_impl_evaluate_with_options(context: typing.Any) -> None:
    client = context.client
    flag_type, key, default_value = context.flag
    eval_ctx = getattr(context, "eval_context", None)
    eval_opts = getattr(context, "eval_options", None)
    method = getattr(client, f"get_{flag_type.lower()}_details")
    context.evaluation = method(key, default_value, eval_ctx, eval_opts)


async def _eval_async_with_heartbeat(
    provider: typing.Any,
    async_resolver_name: str,
    eval_call: Callable[[], Coroutine[typing.Any, typing.Any, typing.Any]],
) -> tuple[typing.Any, int, float]:
    orig_resolver = getattr(provider, async_resolver_name)

    async def _delayed_resolver(*args: typing.Any, **kwargs: typing.Any) -> typing.Any:
        await asyncio.sleep(0.05)
        return await orig_resolver(*args, **kwargs)

    loop = asyncio.get_running_loop()
    tick_times: list[float] = []
    collecting = False
    done = asyncio.Event()

    async def _heartbeat() -> None:
        while not done.is_set():
            if collecting:
                tick_times.append(loop.time())
            await asyncio.sleep(0.002)

    setattr(provider, async_resolver_name, _delayed_resolver)
    heartbeat_task = asyncio.create_task(_heartbeat())
    try:
        # Yield once so heartbeat starts before awaiting flag evaluation.
        await asyncio.sleep(0)
        collecting = True
        eval_start = loop.time()
        result = await eval_call()
        eval_end = loop.time()
    finally:
        collecting = False
        done.set()
        await heartbeat_task
        setattr(provider, async_resolver_name, orig_resolver)

    boundaries = [eval_start, *tick_times, eval_end]
    max_gap = max(b - a for a, b in itertools.pairwise(boundaries))
    return result, len(tick_times), max_gap


@when("the flag was evaluated with details asynchronously")
def step_impl_evaluate_async(context: typing.Any) -> None:
    client = context.client
    flag_type, key, default_value = context.flag
    kind = flag_type.lower()
    eval_ctx = getattr(context, "eval_context", None)
    eval_opts = getattr(context, "eval_options", None)
    method = getattr(client, f"get_{kind}_details_async")
    provider = provider_registry.get_provider(client.domain)

    # Bound retries tolerate an isolated OS scheduler pause without masking
    # deterministic synchronous blocking inside SDK evaluation.
    max_attempts = 3
    for attempt in range(max_attempts):
        (
            context.evaluation,
            context.async_heartbeat_ticks,
            context.async_heartbeat_max_gap,
        ) = asyncio.run(
            _eval_async_with_heartbeat(
                provider,
                f"resolve_{kind}_details_async",
                lambda: method(key, default_value, eval_ctx, eval_opts),
            )
        )
        if (
            context.async_heartbeat_ticks >= 5
            and context.async_heartbeat_max_gap < 0.025
        ) or attempt == max_attempts - 1:
            break
    context.async_completed = True


@then(r'the resolved details value should be "(.*)"')
def step_impl_resolved_details_value(context: typing.Any, expected_raw: str) -> None:
    flag_type, _, _ = context.flag
    kind = flag_type.lower()
    actual = context.evaluation.value
    if kind == "boolean":
        assert actual is (expected_raw.lower() == "true"), (
            f"expected {expected_raw}, got {actual!r}"
        )
    elif kind == "integer":
        assert actual == int(expected_raw) and not isinstance(actual, bool), (
            f"expected {expected_raw}, got {actual!r}"
        )
    elif kind == "float":
        assert actual == float(expected_raw), f"expected {expected_raw}, got {actual!r}"
    elif kind == "object":
        expected_obj = json.loads(expected_raw.replace('\\"', '"'))
        assert actual == expected_obj, f"expected {expected_obj!r}, got {actual!r}"
    else:
        assert actual == expected_raw, f"expected {expected_raw!r}, got {actual!r}"


@then(r'the reason should be "([^"]*)"')
def step_impl_reason(context: typing.Any, expected: str) -> None:
    assert context.evaluation.reason == expected, (
        f"expected reason {expected!r}, got {context.evaluation.reason!r}"
    )


@then(r'the error-code should be "([^"]*)"')
def step_impl_error_code(context: typing.Any, expected: str) -> None:
    actual = (
        context.evaluation.error_code.value if context.evaluation.error_code else None
    )
    assert actual == expected, f"expected error code {expected!r}, got {actual!r}"


@then(r'the flag key should be "([^"]*)"')
def step_impl_flag_key(context: typing.Any, expected: str) -> None:
    assert context.evaluation.flag_key == expected


@then(r'the variant should be "([^"]*)"')
def step_impl_variant(context: typing.Any, expected: str) -> None:
    assert context.evaluation.variant == expected


@then("the specified hooks should execute during evaluation")
def step_impl_hooks_executed(context: typing.Any) -> None:
    events = set(context.option_hook_events)
    for hook in ("first", "second"):
        for phase in ("before", "after", "finally"):
            assert f"{hook}:{phase}" in events, (
                f"missing {hook}:{phase} in {context.option_hook_events}"
            )


@then("the hook order should be maintained")
def step_impl_hook_order(context: typing.Any) -> None:
    want = [
        "first:before",
        "second:before",
        "second:after",
        "first:after",
        "second:finally",
        "first:finally",
    ]
    assert context.option_hook_events == want, (
        f"expected {want}, got {context.option_hook_events}"
    )


@then(r'the provider status should be "([^"]*)"')
def step_impl_provider_status(context: typing.Any, expected: str) -> None:
    assert context.client.get_provider_status().value == expected


@then("the original evaluation context should remain unmodified")
def step_impl_context_unmodified(context: typing.Any) -> None:
    assert context.eval_context.attributes == context.eval_ctx_snapshot
    assert context.modifiable_attrs == context.eval_ctx_snapshot


@then("the evaluation details should be immutable")
def step_impl_details_immutable(context: typing.Any) -> None:
    # Verify returned flag_metadata rejects direct mutation and remains isolated
    # from the flag's stored metadata across repeated evaluations.
    metadata_details = context.client.get_boolean_details("metadata-flag", True)
    snapshot = dict(metadata_details.flag_metadata)
    try:
        metadata_details.flag_metadata["mutated"] = "yes"
    except TypeError:
        pass
    else:
        raise AssertionError("expected flag_metadata to reject item assignment")
    fresh_details = context.client.get_boolean_details("metadata-flag", True)
    assert dict(fresh_details.flag_metadata) == snapshot


@then("the evaluation should complete without blocking")
def step_impl_async_completed(context: typing.Any) -> None:
    assert context.async_completed is True
    assert context.async_heartbeat_ticks >= 5, (
        f"expected concurrent event-loop ticks while awaiting evaluation, got {context.async_heartbeat_ticks}"
    )
    assert context.async_heartbeat_max_gap < 0.025, (
        f"expected non-blocking heartbeat gaps < 0.025s during evaluation, got {context.async_heartbeat_max_gap:.4f}s"
    )


use_step_matcher("parse")
