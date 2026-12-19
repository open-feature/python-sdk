from numbers import Number
from unittest.mock import MagicMock

import pytest

from openfeature.evaluation_context import EvaluationContext
from openfeature.event import ProviderEvent
from openfeature.exception import ErrorCode
from openfeature.flag_evaluation import FlagResolutionDetails, Reason
from openfeature.provider.in_memory_provider import (
    InMemoryFlag,
    InMemoryProvider,
    InMemoryTrackingEvent,
)
from openfeature.track import TrackingEventDetails


def test_should_return_in_memory_provider_metadata():
    # Given
    provider = InMemoryProvider({})
    # When
    metadata = provider.get_metadata()
    # Then
    assert metadata is not None
    assert metadata.name == "In-Memory Provider"


@pytest.mark.asyncio
async def test_should_handle_unknown_flags_correctly():
    # Given
    provider = InMemoryProvider({})
    # When
    flag_sync = provider.resolve_boolean_details(flag_key="Key", default_value=True)
    flag_async = await provider.resolve_boolean_details_async(
        flag_key="Key", default_value=True
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value is True
        assert flag.reason == Reason.ERROR
        assert flag.error_code == ErrorCode.FLAG_NOT_FOUND
        assert flag.error_message == "Flag 'Key' not found"


@pytest.mark.asyncio
async def test_calls_context_evaluator_if_present():
    # Given
    def context_evaluator(flag: InMemoryFlag, evaluation_context: dict):
        return FlagResolutionDetails(
            value=False,
            reason=Reason.TARGETING_MATCH,
        )

    provider = InMemoryProvider(
        {
            "Key": InMemoryFlag(
                "true",
                {"true": True, "false": False},
                context_evaluator=context_evaluator,
            )
        }
    )
    # When
    flag_sync = provider.resolve_boolean_details(flag_key="Key", default_value=False)
    flag_async = await provider.resolve_boolean_details_async(
        flag_key="Key", default_value=False
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value is False
        assert isinstance(flag.value, bool)
        assert flag.reason == Reason.TARGETING_MATCH


@pytest.mark.asyncio
async def test_should_resolve_boolean_flag_from_in_memory():
    # Given
    provider = InMemoryProvider(
        {"Key": InMemoryFlag("true", {"true": True, "false": False})}
    )
    # When
    flag_sync = provider.resolve_boolean_details(flag_key="Key", default_value=False)
    flag_async = await provider.resolve_boolean_details_async(
        flag_key="Key", default_value=False
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value is True
        assert isinstance(flag.value, bool)
        assert flag.variant == "true"


@pytest.mark.asyncio
async def test_should_resolve_integer_flag_from_in_memory():
    # Given
    provider = InMemoryProvider(
        {"Key": InMemoryFlag("hundred", {"zero": 0, "hundred": 100})}
    )
    # When
    flag_sync = provider.resolve_integer_details(flag_key="Key", default_value=0)
    flag_async = await provider.resolve_integer_details_async(
        flag_key="Key", default_value=0
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value == 100
        assert isinstance(flag.value, Number)
        assert flag.variant == "hundred"


@pytest.mark.asyncio
async def test_should_resolve_float_flag_from_in_memory():
    # Given
    provider = InMemoryProvider(
        {"Key": InMemoryFlag("ten", {"zero": 0.0, "ten": 10.23})}
    )
    # When
    flag_sync = provider.resolve_float_details(flag_key="Key", default_value=0.0)
    flag_async = await provider.resolve_float_details_async(
        flag_key="Key", default_value=0.0
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value == 10.23
        assert isinstance(flag.value, Number)
        assert flag.variant == "ten"


@pytest.mark.asyncio
async def test_should_resolve_string_flag_from_in_memory():
    # Given
    provider = InMemoryProvider(
        {
            "Key": InMemoryFlag(
                "stringVariant",
                {"defaultVariant": "Default", "stringVariant": "String"},
            )
        }
    )
    # When
    flag_sync = provider.resolve_string_details(flag_key="Key", default_value="Default")
    flag_async = await provider.resolve_string_details_async(
        flag_key="Key", default_value="Default"
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value == "String"
        assert isinstance(flag.value, str)
        assert flag.variant == "stringVariant"


@pytest.mark.asyncio
async def test_should_resolve_list_flag_from_in_memory():
    # Given
    provider = InMemoryProvider(
        {"Key": InMemoryFlag("twoItems", {"empty": [], "twoItems": ["item1", "item2"]})}
    )
    # When
    flag_sync = provider.resolve_object_details(flag_key="Key", default_value=[])
    flag_async = await provider.resolve_object_details_async(
        flag_key="Key", default_value=[]
    )
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value == ["item1", "item2"]
        assert isinstance(flag.value, list)
        assert flag.variant == "twoItems"


@pytest.mark.asyncio
async def test_should_resolve_object_flag_from_in_memory():
    # Given
    return_value = {
        "String": "string",
        "Number": 2,
        "Boolean": True,
    }
    provider = InMemoryProvider(
        {"Key": InMemoryFlag("obj", {"obj": return_value, "empty": {}})}
    )
    # When
    flag_sync = provider.resolve_object_details(flag_key="Key", default_value={})
    flag_async = provider.resolve_object_details(flag_key="Key", default_value={})
    # Then
    assert flag_sync == flag_async
    for flag in [flag_sync, flag_async]:
        assert flag is not None
        assert flag.value == return_value
        assert isinstance(flag.value, dict)
        assert flag.variant == "obj"


def test_should_track_event():
    provider = InMemoryProvider(
        {"Key": InMemoryFlag("hundred", {"zero": 0, "hundred": 100})}
    )
    provider.track(
        tracking_event_name="test",
        evaluation_context=EvaluationContext(attributes={"key": "value"}),
        tracking_event_details=TrackingEventDetails(
            value=1, attributes={"key": "value"}
        ),
    )
    assert provider._tracking_events == {
        "test": InMemoryTrackingEvent(
            value=1, details={"key": "value"}, eval_context_attributes={"key": "value"}
        )
    }


def test_update_flags_replaces_all_flags_and_copies_input():
    old_flag = InMemoryFlag("old", {"old": True})
    new_flag = InMemoryFlag("new", {"new": False})
    provider = InMemoryProvider({"old-key": old_flag})

    provider.update_flags({"new-key": new_flag})

    assert provider.flag("old-key") is None
    assert provider.flag("new-key") is new_flag


def test_update_flags_emits_configuration_changed_for_old_and_new_keys():
    provider = InMemoryProvider({"old-key": InMemoryFlag("old", {"old": True})})
    provider._on_emit = MagicMock()

    provider.update_flags({"new-key": InMemoryFlag("new", {"new": False})})

    provider._on_emit.assert_called_once()
    emitted_provider, event, details = provider._on_emit.call_args.args
    assert emitted_provider is provider
    assert event == ProviderEvent.PROVIDER_CONFIGURATION_CHANGED
    assert details.flags_changed == ["new-key", "old-key"]
    assert details.message == "flag configuration changed"


def test_update_flag_adds_and_replaces_a_flag():
    original_flag = InMemoryFlag("original", {"original": True})
    replacement_flag = InMemoryFlag("replacement", {"replacement": False})
    provider = InMemoryProvider({})

    provider.update_flag("key", original_flag)
    assert provider.flag("key") is original_flag

    provider.update_flag("key", replacement_flag)
    assert provider.flag("key") is replacement_flag


def test_update_flag_emits_configuration_changed_for_updated_key():
    provider = InMemoryProvider({})
    provider._on_emit = MagicMock()

    provider.update_flag("key", InMemoryFlag("default", {"default": True}))

    provider._on_emit.assert_called_once()
    emitted_provider, event, details = provider._on_emit.call_args.args
    assert emitted_provider is provider
    assert event == ProviderEvent.PROVIDER_CONFIGURATION_CHANGED
    assert details.flags_changed == ["key"]
    assert details.message == "flag configuration changed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flag", "default_value", "resolve_sync", "resolve_async"),
    [
        (
            InMemoryFlag(
                "true",
                {"true": True, "false": False},
                state=InMemoryFlag.State.DISABLED,
            ),
            False,
            "resolve_boolean_details",
            "resolve_boolean_details_async",
        ),
        (
            InMemoryFlag(
                "stringVariant",
                {"defaultVariant": "Default", "stringVariant": "String"},
                state=InMemoryFlag.State.DISABLED,
            ),
            "Default",
            "resolve_string_details",
            "resolve_string_details_async",
        ),
        (
            InMemoryFlag(
                "hundred",
                {"zero": 0, "hundred": 100},
                state=InMemoryFlag.State.DISABLED,
            ),
            0,
            "resolve_integer_details",
            "resolve_integer_details_async",
        ),
        (
            InMemoryFlag(
                "ten",
                {"zero": 0.0, "ten": 10.23},
                state=InMemoryFlag.State.DISABLED,
            ),
            0.0,
            "resolve_float_details",
            "resolve_float_details_async",
        ),
        (
            InMemoryFlag(
                "obj",
                {"obj": {"String": "string"}, "empty": {}},
                state=InMemoryFlag.State.DISABLED,
            ),
            {},
            "resolve_object_details",
            "resolve_object_details_async",
        ),
    ],
    ids=["boolean", "string", "integer", "float", "object"],
)
async def test_disabled_flag_returns_caller_default(
    flag, default_value, resolve_sync, resolve_async
):
    # Given
    provider = InMemoryProvider({"Key": flag})
    # When
    flag_sync = getattr(provider, resolve_sync)(
        flag_key="Key", default_value=default_value
    )
    flag_async = await getattr(provider, resolve_async)(
        flag_key="Key", default_value=default_value
    )
    # Then
    assert flag_sync == flag_async
    for result in [flag_sync, flag_async]:
        assert result.value == default_value
        assert result.reason == Reason.DISABLED
        assert result.error_code is None
        assert result.variant is None


@pytest.mark.asyncio
async def test_disabled_flag_does_not_call_context_evaluator():
    # Given
    context_evaluator = MagicMock(
        return_value=FlagResolutionDetails(
            value=True,
            reason=Reason.TARGETING_MATCH,
        )
    )
    provider = InMemoryProvider(
        {
            "Key": InMemoryFlag(
                "true",
                {"true": True, "false": False},
                state=InMemoryFlag.State.DISABLED,
                context_evaluator=context_evaluator,
            )
        }
    )
    # When
    flag_sync = provider.resolve_boolean_details(flag_key="Key", default_value=False)
    flag_async = await provider.resolve_boolean_details_async(
        flag_key="Key", default_value=False
    )
    # Then
    context_evaluator.assert_not_called()
    assert flag_sync == flag_async
    for result in [flag_sync, flag_async]:
        assert result.value is False
        assert result.reason == Reason.DISABLED
        assert result.error_code is None


@pytest.mark.asyncio
async def test_enabled_flag_still_resolves_its_default_variant():
    # Given
    provider = InMemoryProvider(
        {
            "Key": InMemoryFlag(
                "true",
                {"true": True, "false": False},
                state=InMemoryFlag.State.ENABLED,
            )
        }
    )
    # When
    flag_sync = provider.resolve_boolean_details(flag_key="Key", default_value=False)
    flag_async = await provider.resolve_boolean_details_async(
        flag_key="Key", default_value=False
    )
    # Then
    assert flag_sync == flag_async
    for result in [flag_sync, flag_async]:
        assert result.value is True
        assert result.reason == Reason.STATIC
        assert result.variant == "true"
