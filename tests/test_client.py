import inspect
import threading
import time
import types
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, Mock

import pytest

from openfeature import _event_support, api
from openfeature import client as client_module
from openfeature.api import (
    add_hooks,
    clear_hooks,
    get_client,
    set_evaluation_context,
    set_provider,
    set_provider_and_wait,
    set_transaction_context,
)
from openfeature.client import OpenFeatureClient, _typecheck_flag_value
from openfeature.evaluation_context import EvaluationContext
from openfeature.event import EventDetails, ProviderEvent, ProviderEventDetails
from openfeature.exception import (
    ErrorCode,
    GeneralError,
    OpenFeatureError,
    ProviderFatalError,
)
from openfeature.flag_evaluation import FlagResolutionDetails, FlagType, Reason
from openfeature.hook import Hook
from openfeature.provider import FeatureProvider, ProviderStatus
from openfeature.provider._registry import provider_registry
from openfeature.provider.in_memory_provider import InMemoryFlag, InMemoryProvider
from openfeature.provider.no_op_provider import NoOpProvider
from openfeature.transaction_context import (
    ContextVarsTransactionContextPropagator,
    NoOpTransactionContextPropagator,
)


def wait_for_mock_call(mock: MagicMock, timeout: float = 1.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if mock.call_count:
            return

        time.sleep(0.01)


@pytest.mark.parametrize(
    "flag_type, default_value, get_method",
    (
        (bool, True, "get_boolean_value"),
        (bool, True, "get_boolean_value_async"),
        (str, "String", "get_string_value"),
        (str, "String", "get_string_value_async"),
        (int, 100, "get_integer_value"),
        (int, 100, "get_integer_value_async"),
        (float, 10.23, "get_float_value"),
        (float, 10.23, "get_float_value_async"),
        (
            dict,
            {
                "String": "string",
                "Number": 2,
                "Boolean": True,
            },
            "get_object_value",
        ),
        (
            dict,
            {
                "String": "string",
                "Number": 2,
                "Boolean": True,
            },
            "get_object_value_async",
        ),
        (
            list,
            ["string1", "string2"],
            "get_object_value",
        ),
        (
            list,
            ["string1", "string2"],
            "get_object_value_async",
        ),
    ),
)
@pytest.mark.asyncio
async def test_should_get_flag_value_based_on_method_type(
    flag_type, default_value, get_method, no_op_provider_client
):
    # Given
    # When
    method = getattr(no_op_provider_client, get_method)
    if inspect.iscoroutinefunction(method):
        flag = await method(flag_key="Key", default_value=default_value)
    else:
        flag = method(flag_key="Key", default_value=default_value)
    # Then
    assert flag is not None
    assert flag == default_value
    assert isinstance(flag, flag_type)


@pytest.mark.parametrize(
    "flag_type, default_value, get_method",
    (
        (bool, True, "get_boolean_details"),
        (bool, True, "get_boolean_details_async"),
        (str, "String", "get_string_details"),
        (str, "String", "get_string_details_async"),
        (int, 100, "get_integer_details"),
        (int, 100, "get_integer_details_async"),
        (float, 10.23, "get_float_details"),
        (float, 10.23, "get_float_details_async"),
        (
            dict,
            {
                "String": "string",
                "Number": 2,
                "Boolean": True,
            },
            "get_object_details",
        ),
        (
            dict,
            {
                "String": "string",
                "Number": 2,
                "Boolean": True,
            },
            "get_object_details_async",
        ),
        (
            list,
            ["string1", "string2"],
            "get_object_details",
        ),
        (
            list,
            ["string1", "string2"],
            "get_object_details_async",
        ),
    ),
)
@pytest.mark.asyncio
async def test_should_get_flag_detail_based_on_method_type(
    flag_type, default_value, get_method, no_op_provider_client
):
    # Given
    # When
    method = getattr(no_op_provider_client, get_method)
    if inspect.iscoroutinefunction(method):
        flag = await method(flag_key="Key", default_value=default_value)
    else:
        flag = method(flag_key="Key", default_value=default_value)
    # Then
    assert flag is not None
    assert flag.value == default_value
    assert isinstance(flag.value, flag_type)


@pytest.mark.asyncio
async def test_should_raise_exception_when_invalid_flag_type_provided(
    no_op_provider_client,
):
    # Given
    # When
    flag_sync = no_op_provider_client.evaluate_flag_details(
        flag_type=None, flag_key="Key", default_value=True
    )
    flag_async = await no_op_provider_client.evaluate_flag_details_async(
        flag_type=None, flag_key="Key", default_value=True
    )
    # Then
    for flag in [flag_sync, flag_async]:
        assert flag.value
        assert flag.error_message == "Unknown flag type"
        assert flag.error_code == ErrorCode.GENERAL
        assert flag.reason == Reason.ERROR


def test_should_pass_flag_metadata_from_resolution_to_evaluation_details():
    # Given
    provider = InMemoryProvider(
        {
            "Key": InMemoryFlag(
                "true",
                {"true": True, "false": False},
                flag_metadata={"foo": "bar"},
            )
        }
    )
    set_provider(provider, "my-client")

    client = OpenFeatureClient("my-client", None)

    # When
    details = client.get_boolean_details(flag_key="Key", default_value=False)

    # Then
    assert details is not None
    assert details.flag_metadata == {"foo": "bar"}


def test_should_handle_a_generic_exception_thrown_by_a_provider(no_op_provider_client):
    # Given
    exception_hook = MagicMock(spec=Hook)
    exception_hook.after.side_effect = Exception("Generic exception raised")
    no_op_provider_client.add_hooks([exception_hook])
    # When
    flag_details = no_op_provider_client.get_boolean_details(
        flag_key="Key", default_value=True
    )
    # Then
    assert flag_details is not None
    assert flag_details.value
    assert isinstance(flag_details.value, bool)
    assert flag_details.reason == Reason.ERROR
    assert flag_details.error_message == "Generic exception raised"


def test_should_handle_an_open_feature_exception_thrown_by_a_provider(
    no_op_provider_client,
):
    # Given
    exception_hook = MagicMock(spec=Hook)
    exception_hook.after.side_effect = OpenFeatureError(
        ErrorCode.GENERAL, "error_message"
    )
    no_op_provider_client.add_hooks([exception_hook])

    # When
    flag_details = no_op_provider_client.get_boolean_details(
        flag_key="Key", default_value=True
    )
    # Then
    assert flag_details is not None
    assert flag_details.value
    assert isinstance(flag_details.value, bool)
    assert flag_details.reason == Reason.ERROR
    assert flag_details.error_message == "error_message"


def test_should_return_client_metadata_with_domain():
    # Given
    client = OpenFeatureClient("my-client", None, NoOpProvider())
    # When
    metadata = client.get_metadata()
    # Then
    assert metadata is not None
    assert metadata.domain == "my-client"


def test_should_call_api_level_hooks(no_op_provider_client):
    # Given
    clear_hooks()
    api_hook = MagicMock(spec=Hook)
    add_hooks([api_hook])

    # When
    no_op_provider_client.get_boolean_details(flag_key="Key", default_value=True)

    # Then
    api_hook.before.assert_called_once()
    api_hook.after.assert_called_once()


# Requirement 1.7.1, Requirement 1.7.3
def test_should_define_a_provider_status_accessor(no_op_provider_client):
    # When
    status = no_op_provider_client.get_provider_status()
    # Then
    assert status is not None
    assert status == ProviderStatus.READY


# Requirement 1.7.4
def test_provider_should_return_error_status_if_failed():
    # Given
    provider = NoOpProvider()
    set_provider(provider)
    client = get_client()

    provider.emit_provider_error(ProviderEventDetails(error_code=ErrorCode.GENERAL))

    # When
    status = client.get_provider_status()

    # Then
    assert status == ProviderStatus.ERROR


# Requirement 1.7.6, Requirement 1.7.8
@pytest.mark.asyncio
async def test_should_shortcircuit_if_provider_is_not_ready(
    no_op_provider_client, monkeypatch
):
    monkeypatch.setattr(
        provider_registry,
        "get_provider_status",
        lambda provider: ProviderStatus.NOT_READY,
    )
    spy_hook = MagicMock(spec=Hook)
    no_op_provider_client.add_hooks([spy_hook])
    # When
    flag_details_sync = no_op_provider_client.get_boolean_details(
        flag_key="Key", default_value=True
    )
    spy_hook.error.assert_called_once()
    spy_hook.reset_mock()
    flag_details_async = await no_op_provider_client.get_boolean_details_async(
        flag_key="Key", default_value=True
    )
    # Then
    for flag_details in [flag_details_sync, flag_details_async]:
        assert flag_details is not None
        assert flag_details.value
        assert flag_details.reason == Reason.ERROR
        assert flag_details.error_code == ErrorCode.PROVIDER_NOT_READY
    spy_hook.error.assert_called_once()
    spy_hook.finally_after.assert_called_once()


# Requirement 1.7.5, Requirement 1.7.7
@pytest.mark.asyncio
async def test_should_shortcircuit_if_provider_is_in_irrecoverable_error_state(
    no_op_provider_client, monkeypatch
):
    monkeypatch.setattr(
        provider_registry,
        "get_provider_status",
        lambda provider: ProviderStatus.FATAL,
    )
    spy_hook = MagicMock(spec=Hook)
    no_op_provider_client.add_hooks([spy_hook])
    # When
    flag_details_sync = no_op_provider_client.get_boolean_details(
        flag_key="Key", default_value=True
    )
    spy_hook.error.assert_called_once()
    spy_hook.reset_mock()
    flag_details_async = await no_op_provider_client.get_boolean_details_async(
        flag_key="Key", default_value=True
    )
    # Then
    for flag_details in [flag_details_sync, flag_details_async]:
        assert flag_details is not None
        assert flag_details.value
        assert flag_details.reason == Reason.ERROR
        assert flag_details.error_code == ErrorCode.PROVIDER_FATAL
    spy_hook.error.assert_called_once()
    spy_hook.finally_after.assert_called_once()


# Requirement 1.7.9
def test_provider_should_return_not_ready_status_after_shutdown(monkeypatch):
    # Given
    provider = NoOpProvider()
    set_provider(provider)
    client = get_client()

    def _shutdown(self) -> None:
        self._status = ProviderStatus.NOT_READY

    monkeypatch.setattr(provider, "shutdown", types.MethodType(_shutdown, provider))

    # When
    provider_registry.shutdown()

    status = client.get_provider_status()

    # Then
    assert status == ProviderStatus.NOT_READY


@pytest.mark.asyncio
async def test_should_run_error_hooks_if_provider_returns_resolution_with_error_code():
    # Given
    spy_hook = MagicMock(spec=Hook)
    provider = MagicMock(spec=FeatureProvider)
    provider.get_provider_hooks.return_value = []
    mock_resolution = FlagResolutionDetails(
        value=True,
        reason=Reason.ERROR,
        error_code=ErrorCode.PROVIDER_FATAL,
        error_message="This is an error message",
    )
    provider.resolve_boolean_details.return_value = mock_resolution
    provider.resolve_boolean_details_async.return_value = mock_resolution
    set_provider(provider)
    client = get_client()
    client.add_hooks([spy_hook])
    # When
    flag_details_sync = client.get_boolean_details(flag_key="Key", default_value=True)
    spy_hook.error.assert_called_once()
    spy_hook.reset_mock()
    flag_details_async = await client.get_boolean_details_async(
        flag_key="Key", default_value=True
    )
    # Then
    for flag_details in [flag_details_sync, flag_details_async]:
        assert flag_details is not None
        assert flag_details.value
        assert flag_details.reason == Reason.ERROR
        assert flag_details.error_code == ErrorCode.PROVIDER_FATAL
    spy_hook.error.assert_called_once()


@pytest.mark.asyncio
async def test_should_return_default_value_if_provider_returns_resolution_with_error_code():
    # Given
    spy_hook = MagicMock(spec=Hook)
    provider = MagicMock(spec=FeatureProvider)
    provider.get_provider_hooks.return_value = []
    mock_resolution = FlagResolutionDetails(
        value=True,
        reason=Reason.ERROR,
        error_code=ErrorCode.PROVIDER_FATAL,
        error_message="This is an error message",
    )
    provider.resolve_boolean_details.return_value = mock_resolution
    provider.resolve_boolean_details_async.return_value = mock_resolution
    set_provider(provider)
    client = get_client()
    client.add_hooks([spy_hook])
    # When
    flag_details_sync = client.get_boolean_details(flag_key="Key", default_value=False)
    flag_details_async = await client.get_boolean_details_async(
        flag_key="Key", default_value=False
    )
    # Then
    for flag_details in [flag_details_sync, flag_details_async]:
        assert flag_details.value is False
        assert flag_details.reason == Reason.ERROR
        assert flag_details.error_code == ErrorCode.PROVIDER_FATAL
    assert spy_hook.error.call_count == 2
    assert spy_hook.finally_after.call_count == 2
    for call in spy_hook.finally_after.call_args_list:
        assert call.kwargs["details"].value is False


@pytest.mark.asyncio
async def test_client_type_mismatch_exceptions():
    # Given
    client = get_client()
    # When
    flag_details_sync = client.get_boolean_details(
        flag_key="Key", default_value="type mismatch"
    )
    flag_details_async = await client.get_boolean_details_async(
        flag_key="Key", default_value="type mismatch"
    )
    # Then
    for flag_details in [flag_details_sync, flag_details_async]:
        assert flag_details is not None
        assert flag_details.value
        assert flag_details.reason == Reason.ERROR
        assert flag_details.error_code == ErrorCode.TYPE_MISMATCH


@pytest.mark.asyncio
async def test_typecheck_flag_value_general_error():
    # Given
    flag_value = "A"
    flag_type = None
    # When
    err = _typecheck_flag_value(value=flag_value, flag_type=flag_type)
    # Then
    assert err.error_code == ErrorCode.GENERAL
    assert err.error_message == "Unknown flag type"


@pytest.mark.parametrize(
    "flag_type, flag_value, default_value",
    [
        ("integer", True, 1),
        ("integer", False, 0),
        ("float", True, 1.0),
        ("float", False, 0.0),
        ("boolean", 1, False),
        ("integer", "1", 0),
        ("float", 1, 0.0),
        ("string", True, "fallback"),
        ("object", True, {}),
    ],
)
@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
@pytest.mark.asyncio
async def test_client_returns_default_on_type_mismatch(
    flag_type, flag_value, default_value, is_async
):
    provider = InMemoryProvider(
        {"flag": InMemoryFlag("enabled", {"enabled": flag_value})}
    )
    api.set_provider_and_wait(provider)
    client = get_client()
    spy_hook = MagicMock(spec=Hook)
    client.add_hooks([spy_hook])
    suffix = "_async" if is_async else ""

    get_details = getattr(client, f"get_{flag_type}_details{suffix}")
    details = get_details("flag", default_value)
    if is_async:
        details = await details

    assert details.flag_key == "flag"
    assert details.value == default_value
    # Equality alone cannot distinguish True from 1 (or False from 0).
    assert type(details.value) is type(default_value)
    assert details.reason == Reason.ERROR
    assert details.error_code == ErrorCode.TYPE_MISMATCH
    expected_type = (dict, list) if flag_type == "object" else type(default_value)
    assert (
        details.error_message
        == f"Expected type {expected_type} but got {type(flag_value)}"
    )
    spy_hook.error.assert_called_once()
    assert (
        spy_hook.error.call_args.kwargs["exception"].error_code
        == ErrorCode.TYPE_MISMATCH
    )
    spy_hook.after.assert_not_called()
    spy_hook.finally_after.assert_called_once()
    assert spy_hook.finally_after.call_args.kwargs["details"].value == default_value
    assert type(spy_hook.finally_after.call_args.kwargs["details"].value) is type(
        default_value
    )

    get_value = getattr(client, f"get_{flag_type}_value{suffix}")
    value = get_value("flag", default_value)
    if is_async:
        value = await value
    assert value == default_value
    assert type(value) is type(default_value)


@pytest.mark.parametrize(
    "flag_type, flag_value, default_value",
    [
        ("boolean", True, False),
        ("boolean", False, True),
        ("integer", 0, -1),
        ("integer", 1, -1),
        ("integer", -1, 0),
        ("float", 0.0, -1.0),
        ("float", 1.5, -1.0),
        ("string", "enabled", "default"),
        ("object", {"enabled": True}, {}),
        ("object", [True, 1, "enabled"], []),
    ],
)
@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
@pytest.mark.asyncio
async def test_client_preserves_matching_flag_types(
    flag_type, flag_value, default_value, is_async
):
    provider = InMemoryProvider(
        {"flag": InMemoryFlag("enabled", {"enabled": flag_value})}
    )
    api.set_provider_and_wait(provider)
    client = get_client()
    suffix = "_async" if is_async else ""

    get_details = getattr(client, f"get_{flag_type}_details{suffix}")
    details = get_details("flag", default_value)
    if is_async:
        details = await details

    assert details.value == flag_value
    assert type(details.value) is type(flag_value)
    assert details.variant == "enabled"
    assert details.reason == Reason.STATIC
    assert details.error_code is None

    get_value = getattr(client, f"get_{flag_type}_value{suffix}")
    value = get_value("flag", default_value)
    if is_async:
        value = await value
    assert value == flag_value
    assert type(value) is type(flag_value)


def test_typecheck_flag_value_accepts_integer_subclasses():
    class IntegerValue(int):
        pass

    assert _typecheck_flag_value(IntegerValue(1), FlagType.INTEGER) is None


@pytest.mark.asyncio
async def test_typecheck_flag_value_type_mismatch_error():
    # Given
    flag_value = "A"
    flag_type = FlagType.BOOLEAN
    # When
    err = _typecheck_flag_value(value=flag_value, flag_type=flag_type)
    # Then
    assert err.error_code == ErrorCode.TYPE_MISMATCH
    assert err.error_message == "Expected type <class 'bool'> but got <class 'str'>"


def test_provider_events():
    # Given
    provider = NoOpProvider()
    set_provider(provider)

    other_provider = NoOpProvider()
    set_provider(other_provider, "my-domain")

    provider_details = ProviderEventDetails(message="message")
    details = EventDetails.from_provider_event_details(
        provider.get_metadata().name, provider_details
    )

    def emit_all_events(provider):
        provider.emit_provider_configuration_changed(provider_details)
        provider.emit_provider_error(provider_details)
        provider.emit_provider_stale(provider_details)

    spy = MagicMock()

    client = get_client()
    client.add_handler(ProviderEvent.PROVIDER_READY, spy.provider_ready)
    client.add_handler(
        ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, spy.provider_configuration_changed
    )
    client.add_handler(ProviderEvent.PROVIDER_ERROR, spy.provider_error)
    client.add_handler(ProviderEvent.PROVIDER_STALE, spy.provider_stale)

    # When
    emit_all_events(provider)
    emit_all_events(other_provider)

    # Then
    # NOTE: provider_ready is called immediately after adding the handler
    wait_for_mock_call(spy.provider_ready)
    wait_for_mock_call(spy.provider_configuration_changed)
    wait_for_mock_call(spy.provider_error)
    wait_for_mock_call(spy.provider_stale)
    spy.provider_ready.assert_called_once()
    spy.provider_configuration_changed.assert_called_once_with(details)
    spy.provider_error.assert_called_once_with(details)
    spy.provider_stale.assert_called_once_with(details)


def test_add_remove_event_handler():
    # Given
    provider = NoOpProvider()
    set_provider(provider)

    spy = MagicMock()

    client = get_client()
    client.add_handler(
        ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, spy.provider_configuration_changed
    )
    client.remove_handler(
        ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, spy.provider_configuration_changed
    )

    provider_details = ProviderEventDetails(message="message")

    # When
    provider.emit_provider_configuration_changed(provider_details)

    # Then
    spy.provider_configuration_changed.assert_not_called()


# Requirement 5.1.2, Requirement 5.1.3
def test_provider_event_late_binding():
    # Given
    provider = NoOpProvider()
    set_provider(provider, "my-domain")
    other_provider = NoOpProvider()

    spy = MagicMock()

    client = get_client("my-domain")
    client.add_handler(
        ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, spy.provider_configuration_changed
    )

    set_provider(other_provider, "my-domain")

    provider_details = ProviderEventDetails(message="message from provider")
    other_provider_details = ProviderEventDetails(message="message from other provider")

    details = EventDetails.from_provider_event_details(
        other_provider.get_metadata().name, other_provider_details
    )

    # When
    provider.emit_provider_configuration_changed(provider_details)
    other_provider.emit_provider_configuration_changed(other_provider_details)

    # Then
    wait_for_mock_call(spy.provider_configuration_changed)
    spy.provider_configuration_changed.assert_called_once_with(details)


def test_run_client_handlers_without_registered_handlers_is_noop():
    provider = NoOpProvider()
    set_provider(provider)
    client = get_client("client-without-handlers")
    details = EventDetails(provider_name=provider.get_metadata().name)

    assert client not in _event_support._client_handlers

    _event_support.run_client_handlers(
        client, ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, details
    )

    assert client not in _event_support._client_handlers


# Requirement 5.1.4, Requirement 5.1.5
def test_provider_event_handler_exception():
    # Given
    provider = NoOpProvider()
    set_provider(provider)

    spy = MagicMock()

    client = get_client()
    client.add_handler(ProviderEvent.PROVIDER_ERROR, spy.provider_error)

    # When
    provider.emit_provider_error(
        ProviderEventDetails(error_code=ErrorCode.GENERAL, message="some_error")
    )

    # Then
    wait_for_mock_call(spy.provider_error)
    spy.provider_error.assert_called_once_with(
        EventDetails(
            flags_changed=None,
            message="some_error",
            error_code=ErrorCode.GENERAL,
            metadata={},
            provider_name="No-op Provider",
        )
    )


def test_provider_event_handler_exception_does_not_stop_subsequent_handlers():
    # Given
    provider = NoOpProvider()
    set_provider(provider)

    raising_handler_called = threading.Event()
    recording_handler_called = threading.Event()

    raising_handler = MagicMock(side_effect=RuntimeError("handler failed"))
    recording_handler = MagicMock()

    def raising_handler_wrap(details):
        try:
            raising_handler(details)
        finally:
            raising_handler_called.set()

    def recording_handler_wrap(details):
        recording_handler(details)
        recording_handler_called.set()

    client = get_client()
    client.add_handler(ProviderEvent.PROVIDER_ERROR, raising_handler_wrap)
    client.add_handler(ProviderEvent.PROVIDER_ERROR, recording_handler_wrap)

    details = ProviderEventDetails(error_code=ErrorCode.GENERAL, message="some_error")
    expected_details = EventDetails.from_provider_event_details(
        provider.get_metadata().name, details
    )

    # When
    provider.emit_provider_error(details)

    # Then
    assert raising_handler_called.wait(timeout=1)
    assert recording_handler_called.wait(timeout=1)
    raising_handler.assert_called_once_with(expected_details)
    recording_handler.assert_called_once_with(expected_details)


def test_provider_event_handlers_do_not_block_emitter():
    # Given
    provider = NoOpProvider()
    set_provider(provider)

    handler_started = threading.Event()
    release_handler = threading.Event()
    handler_finished = threading.Event()

    def slow_handler(details):
        handler_started.set()
        release_handler.wait(timeout=1)
        handler_finished.set()

    client = get_client()
    client.add_handler(ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, slow_handler)

    # When
    start_time = time.perf_counter()
    provider.emit_provider_configuration_changed(ProviderEventDetails())
    elapsed = time.perf_counter() - start_time

    # Then
    assert handler_started.wait(timeout=1)
    # emit must return well before the handler's blocking wait (1s) would finish
    assert elapsed < 0.5
    release_handler.set()
    assert handler_finished.wait(timeout=1)


def test_client_handlers_thread_safety():
    provider = NoOpProvider()
    set_provider(provider)

    def add_handlers_task():
        def handler(*args, **kwargs):
            time.sleep(0.005)

        for _ in range(10):
            time.sleep(0.01)
            client = get_client(str(uuid.uuid4()))
            client.add_handler(ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, handler)

    def emit_events_task():
        for _ in range(10):
            time.sleep(0.01)
            provider.emit_provider_configuration_changed(ProviderEventDetails())

    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(add_handlers_task)
        f2 = executor.submit(emit_events_task)
        f1.result()
        f2.result()


def test_client_should_merge_contexts():
    api.clear_hooks()
    api.set_transaction_context_propagator(ContextVarsTransactionContextPropagator())

    provider = NoOpProvider()
    provider.resolve_boolean_details = MagicMock(wraps=provider.resolve_boolean_details)
    api.set_provider(provider)

    # Global evaluation context
    global_context = EvaluationContext(
        targeting_key="global", attributes={"global_attr": "global_value"}
    )
    api.set_evaluation_context(global_context)

    # Transaction context
    transaction_context = EvaluationContext(
        targeting_key="transaction",
        attributes={"transaction_attr": "transaction_value"},
    )
    api.set_transaction_context(transaction_context)

    # Client-specific context
    client_context = EvaluationContext(
        targeting_key="client", attributes={"client_attr": "client_value"}
    )
    client = OpenFeatureClient(domain=None, version=None, context=client_context)

    # Invocation-specific context
    invocation_context = EvaluationContext(
        targeting_key="invocation", attributes={"invocation_attr": "invocation_value"}
    )
    flag_input = "flag"
    flag_default = False
    client.get_boolean_details(flag_input, flag_default, invocation_context)

    # Retrieve the call arguments
    _, kwargs = provider.resolve_boolean_details.call_args
    flag_key, default_value, context = (
        kwargs["flag_key"],
        kwargs["default_value"],
        kwargs["evaluation_context"],
    )

    assert flag_key == flag_input
    assert default_value is flag_default
    assert context.targeting_key == "invocation"  # Last one in the merge chain
    assert context.attributes["global_attr"] == "global_value"
    assert context.attributes["transaction_attr"] == "transaction_value"
    assert context.attributes["client_attr"] == "client_value"
    assert context.attributes["invocation_attr"] == "invocation_value"


def test_client_should_track_event():
    spy_provider = MagicMock(spec=NoOpProvider)
    set_provider(spy_provider)
    client = get_client()
    client.track(tracking_event_name="test")
    spy_provider.track.assert_called_once()


def test_tracking_merges_evaluation_contexts():
    spy_provider = MagicMock(spec=NoOpProvider)
    api.set_provider(spy_provider)
    client = get_client()
    # the default NoOp propagator stores nothing; this test needs a real one
    api.set_transaction_context_propagator(ContextVarsTransactionContextPropagator())
    set_evaluation_context(EvaluationContext("id", attributes={"key": "eval_value"}))
    set_transaction_context(
        EvaluationContext("id", attributes={"transaction_attr": "transaction_value"})
    )
    client.track(
        tracking_event_name="test",
        evaluation_context=EvaluationContext("id", attributes={"key": "value"}),
    )
    spy_provider.track.assert_called_once_with(
        "test",
        EvaluationContext(
            "id", attributes={"transaction_attr": "transaction_value", "key": "value"}
        ),
        None,
    )


def test_should_noop_if_provider_does_not_support_tracking(monkeypatch):
    provider = NoOpProvider()
    set_provider(provider)
    client = get_client()
    client.track(tracking_event_name="test")


def test_assert_provider_status_uses_passed_provider_not_current_registry_state():
    fatal_provider = NoOpProvider()
    ready_provider = NoOpProvider()

    registry_mock = Mock()
    registry_mock.get_provider_status.side_effect = lambda p: (
        ProviderStatus.FATAL if p is fatal_provider else ProviderStatus.READY
    )
    registry_mock.get_provider.return_value = ready_provider

    original = client_module.provider_registry
    client_module.provider_registry = registry_mock
    try:
        c = OpenFeatureClient(domain=None, version=None)
        assert c.provider is ready_provider, (
            "test setup: self.provider should resolve via the patched registry"
        )

        err = c._assert_provider_status(fatal_provider)
        assert isinstance(err, ProviderFatalError), (
            "status check used self.provider (READY) instead of the captured "
            "fatal_provider — TOCTOU regression"
        )
        registry_mock.get_provider_status.assert_any_call(fatal_provider)
        assert c._assert_provider_status(ready_provider) is None
    finally:
        client_module.provider_registry = original


# hook context lifecycle: context accumulated by before hooks is visible
# to later hooks of every stage, through the real client (see #628)
@pytest.fixture(autouse=True)
def _reset_global_context():
    # earlier tests leak api-level evaluation and transaction context
    api.set_evaluation_context(EvaluationContext())
    api.set_transaction_context_propagator(NoOpTransactionContextPropagator())


class CapturingHook(Hook):
    def __init__(self, return_value=None, raise_in_before=False):
        self.before_context: EvaluationContext | None = None
        self.after_context: EvaluationContext | None = None
        self.error_context: EvaluationContext | None = None
        self.finally_context: EvaluationContext | None = None
        self._return_value = return_value
        self._raise_in_before = raise_in_before

    def before(self, hook_context, hints):
        self.before_context = hook_context.evaluation_context
        if self._raise_in_before:
            raise RuntimeError("before hook failure")
        return self._return_value

    def after(self, hook_context, details, hints):
        self.after_context = hook_context.evaluation_context

    def error(self, hook_context, exception, hints):
        self.error_context = hook_context.evaluation_context

    def finally_after(self, hook_context, details, hints):
        self.finally_context = hook_context.evaluation_context

    @property
    def received_context(self) -> EvaluationContext | None:
        return self.before_context


class ContextCapturingProvider(NoOpProvider):
    def __init__(self):
        self.received_context: EvaluationContext | None = None

    def resolve_boolean_details(self, flag_key, default_value, evaluation_context):
        self.received_context = evaluation_context
        return super().resolve_boolean_details(
            flag_key, default_value, evaluation_context
        )


class FailingProvider(NoOpProvider):
    def resolve_boolean_details(self, flag_key, default_value, evaluation_context):
        raise GeneralError("provider resolution failure")


@pytest.mark.asyncio
async def test_async_third_before_hook_receives_accumulated_context():
    # Given
    set_provider_and_wait(NoOpProvider())
    client = get_client()

    hook_a = CapturingHook(return_value=EvaluationContext(attributes={"from_a": "A"}))
    hook_b = CapturingHook(return_value=EvaluationContext(attributes={"from_b": "B"}))
    hook_c = CapturingHook(return_value=None)
    client.add_hooks([hook_a, hook_b, hook_c])

    # When
    await client.get_boolean_value_async(flag_key="test-flag", default_value=False)

    # Then
    assert hook_b.received_context.attributes.get("from_a") == "A", (
        "Hook B did not receive the evaluation context returned by Hook A (async path)"
    )
    assert hook_c.received_context.attributes.get("from_a") == "A", (
        "Hook C did not receive Hook A's context (async path)"
    )
    assert hook_c.received_context.attributes.get("from_b") == "B", (
        "Hook C did not receive Hook B's context (async path)"
    )


def test_lifecycle_hooks_receive_accumulated_context_on_success():
    # Given
    provider = ContextCapturingProvider()
    set_provider_and_wait(provider)
    client = get_client()

    hook_a = CapturingHook(return_value=EvaluationContext(attributes={"from_a": "A"}))
    hook_b = CapturingHook(return_value=EvaluationContext(attributes={"from_b": "B"}))
    client.add_hooks([hook_a, hook_b])

    # When
    client.get_boolean_value(
        flag_key="test-flag",
        default_value=False,
        evaluation_context=EvaluationContext(attributes={"initial": "present"}),
    )

    # Then
    expected = {"initial": "present", "from_a": "A", "from_b": "B"}
    assert provider.received_context is not None
    assert provider.received_context.attributes == expected
    for hook in (hook_a, hook_b):
        assert hook.after_context is not None
        assert hook.after_context.attributes == expected
        assert hook.finally_context is not None
        assert hook.finally_context.attributes == expected


def test_lifecycle_hooks_receive_accumulated_context_on_before_failure():
    # Given
    set_provider_and_wait(NoOpProvider())
    client = get_client()

    hook_a = CapturingHook(return_value=EvaluationContext(attributes={"from_a": "A"}))
    hook_b = CapturingHook(raise_in_before=True)
    hook_c = CapturingHook(return_value=None)
    client.add_hooks([hook_a, hook_b, hook_c])

    # When
    res = client.get_boolean_value(
        flag_key="test-flag",
        default_value=False,
        evaluation_context=EvaluationContext(attributes={"initial": "present"}),
    )

    # Then
    expected = {"initial": "present", "from_a": "A"}
    assert res is False
    assert hook_c.before_context is None
    for hook in (hook_a, hook_b, hook_c):
        assert hook.error_context is not None
        assert hook.error_context.attributes == expected
        assert hook.finally_context is not None
        assert hook.finally_context.attributes == expected


def test_lifecycle_hooks_receive_accumulated_context_on_provider_failure():
    # Given
    set_provider_and_wait(FailingProvider())
    client = get_client()

    hook_a = CapturingHook(return_value=EvaluationContext(attributes={"from_a": "A"}))
    hook_b = CapturingHook(return_value=EvaluationContext(attributes={"from_b": "B"}))
    client.add_hooks([hook_a, hook_b])

    # When
    details = client.get_boolean_details(
        flag_key="test-flag",
        default_value=False,
        evaluation_context=EvaluationContext(attributes={"initial": "present"}),
    )

    # Then
    expected = {"initial": "present", "from_a": "A", "from_b": "B"}
    assert details.reason == Reason.ERROR
    for hook in (hook_a, hook_b):
        assert hook.error_context is not None
        assert hook.error_context.attributes == expected
        assert hook.finally_context is not None
        assert hook.finally_context.attributes == expected
