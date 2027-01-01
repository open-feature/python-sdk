import logging
import threading
import time
from unittest.mock import Mock

import pytest

from openfeature.evaluation_context import EvaluationContext
from openfeature.event import ProviderEvent, ProviderEventDetails
from openfeature.exception import ErrorCode, GeneralError, ProviderFatalError
from openfeature.provider import Metadata, ProviderStatus
from openfeature.provider._registry import ProviderRegistry
from openfeature.provider.in_memory_provider import InMemoryProvider
from openfeature.provider.no_op_provider import NoOpProvider


def test_registry_serves_noop_as_default():
    registry = ProviderRegistry()

    assert isinstance(registry.get_default_provider(), NoOpProvider)
    assert isinstance(registry.get_provider("unknown domain"), NoOpProvider)


def test_setting_provider_requires_domain():
    registry = ProviderRegistry()

    with pytest.raises(GeneralError) as exc_info:
        registry.set_provider(None, NoOpProvider())  # type: ignore[reportArgumentType]

    assert exc_info.value.error_message == "No domain"


def test_setting_provider_requires_provider():
    registry = ProviderRegistry()

    with pytest.raises(GeneralError) as exc_info:
        registry.set_provider("domain", None)  # type: ignore[reportArgumentType]

    assert exc_info.value.error_message == "No provider"


def test_can_register_provider_to_multiple_domains():
    registry = ProviderRegistry()
    provider = NoOpProvider()

    registry.set_provider("domain1", provider)
    registry.set_provider("domain2", provider)

    assert registry.get_provider("domain1") is provider
    assert registry.get_provider("domain2") is provider


def test_registering_provider_replaces_previous_provider():
    """Test that registering a provider replaces the previous provider and calls shutdown on the old one."""

    registry = ProviderRegistry()
    provider1 = Mock()
    provider2 = Mock()

    registry.set_provider("domain", provider1)
    assert registry.get_provider("domain") is provider1

    registry.set_provider("domain", provider2)
    assert registry.get_provider("domain") is provider2

    provider1.shutdown.assert_called_once()
    provider2.shutdown.assert_not_called()


def test_registering_provider_for_first_time_initializes_it():
    """Test that registering a provider for the first time calls its initialize method."""

    registry = ProviderRegistry()
    provider = Mock()

    registry.set_provider("domain1", provider, wait_for_init=True)
    registry.set_provider("domain2", provider, wait_for_init=True)

    provider.initialize.assert_called_once()


def test_setting_default_provider_requires_provider():
    registry = ProviderRegistry()

    with pytest.raises(GeneralError) as exc_info:
        registry.set_default_provider(None)  # type: ignore[reportArgumentType]

    assert exc_info.value.error_message == "No provider"


def test_replacing_default_provider_shuts_down_old_one():
    """Test that replacing the default provider shuts down the old default provider."""

    registry = ProviderRegistry()
    default_provider1 = Mock()
    default_provider2 = Mock()

    registry.set_default_provider(default_provider1)
    assert registry.get_default_provider() is default_provider1

    registry.set_default_provider(default_provider2)
    assert registry.get_default_provider() is default_provider2

    default_provider1.shutdown.assert_called_once()
    default_provider2.shutdown.assert_not_called()


def test_setting_default_provider_initializes_it():
    registry = ProviderRegistry()
    provider = Mock()

    registry.set_default_provider(provider, wait_for_init=True)

    provider.initialize.assert_called_once()


def test_registering_provider_as_default_then_domain_only_initializes_once():
    """Test that registering the same provider as default and for a domain only initializes it once."""

    registry = ProviderRegistry()
    provider = Mock()

    registry.set_default_provider(provider, wait_for_init=True)
    registry.set_provider("domain", provider, wait_for_init=True)

    provider.initialize.assert_called_once()


def test_registering_provider_as_domain_then_default_only_initializes_once():
    """Test that registering the same provider as default and for a domain only initializes it once."""

    registry = ProviderRegistry()
    provider = Mock()

    registry.set_provider("domain", provider, wait_for_init=True)
    registry.set_default_provider(provider, wait_for_init=True)

    provider.initialize.assert_called_once()


def test_replacing_provider_used_as_default_does_not_shutdown():
    """Test that replacing a provider that is also the default does not shut it down twice."""

    registry = ProviderRegistry()
    provider1 = Mock()
    provider2 = Mock()

    registry.set_default_provider(provider1)
    registry.set_provider("domain", provider1)

    registry.set_provider("domain", provider2)

    provider1.shutdown.assert_not_called()
    provider2.shutdown.assert_not_called()


def test_replacing_default_provider_used_as_domain_does_not_shutdown():
    """Test that replacing a default provider that is also used for a domain does not shut it down twice."""

    registry = ProviderRegistry()
    provider1 = Mock()
    provider2 = Mock()

    registry.set_provider("domain", provider1)
    registry.set_default_provider(provider1)

    registry.set_default_provider(provider2)

    provider1.shutdown.assert_not_called()
    provider2.shutdown.assert_not_called()


def test_shutting_down_registry_shuts_down_providers_once():
    """Test that shutting down the registry shuts down each provider only once."""

    registry = ProviderRegistry()
    provider1 = Mock()
    provider2 = Mock()

    registry.set_default_provider(provider1)
    registry.set_provider("domain1", provider1)

    registry.set_provider("domain2a", provider2)
    registry.set_provider("domain2b", provider2)

    registry.shutdown()

    provider1.shutdown.assert_called_once()
    provider2.shutdown.assert_called_once()


def test_initializing_provider_sets_status_ready():
    """Test that initializing a provider sets its status to READY."""

    registry = ProviderRegistry()
    provider = Mock()

    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY

    registry.set_provider("domain", provider, wait_for_init=True)

    provider.initialize.assert_called_once()
    assert registry.get_provider_status(provider) == ProviderStatus.READY


def test_shutting_down_provider_sets_status_not_ready():
    """Test that shutting down a provider sets its status to NOT_READY."""

    registry = ProviderRegistry()
    provider = Mock()

    registry.set_provider("domain", provider, wait_for_init=True)
    assert registry.get_provider_status(provider) == ProviderStatus.READY

    registry.shutdown()
    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY


def test_clearing_registry_resets_providers_and_default():
    """Test that clearing the registry resets all providers and the default provider."""

    registry = ProviderRegistry()
    provider = Mock()

    registry.set_provider("domain", provider, wait_for_init=True)
    registry.set_default_provider(provider, wait_for_init=True)

    registry.clear_providers()

    default_provider = registry.get_default_provider()
    assert isinstance(default_provider, NoOpProvider)
    assert registry.get_provider("domain") is default_provider
    assert registry.get_provider_status(default_provider) == ProviderStatus.READY

    provider.initialize.assert_called_once()
    provider.shutdown.assert_called_once()


def test_set_provider_returns_before_initialization_completes():
    """Test that set_provider (non-blocking) returns before initialize finishes."""

    registry = ProviderRegistry()
    init_started = threading.Event()
    init_may_proceed = threading.Event()
    provider = Mock()

    def slow_initialize(ctx):
        init_started.set()
        init_may_proceed.wait()

    provider.initialize.side_effect = slow_initialize

    registry.set_provider("domain", provider)

    assert init_started.wait(timeout=2), "initialize was never called in background"
    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY

    init_may_proceed.set()  # unblock the background thread


def test_set_provider_and_wait_blocks_until_ready():
    """Test that set_provider with wait_for_init=True blocks until READY."""

    registry = ProviderRegistry()
    initialized = threading.Event()
    provider = Mock()

    def tracking_initialize(ctx):
        initialized.set()

    provider.initialize.side_effect = tracking_initialize

    registry.set_provider("domain", provider, wait_for_init=True)

    assert initialized.is_set()
    assert registry.get_provider_status(provider) == ProviderStatus.READY


def test_set_provider_and_wait_reraises_on_error():
    """Test that set_provider with wait_for_init=True re-raises initialization errors."""
    registry = ProviderRegistry()
    provider = Mock()
    provider.initialize.side_effect = ProviderFatalError()

    with pytest.raises(ProviderFatalError):
        registry.set_provider("domain", provider, wait_for_init=True)


def test_concurrent_set_provider_for_same_provider_initializes_once():
    """Concurrent set_provider calls for different domains using the same
    provider instance must only initialize the provider once."""

    registry = ProviderRegistry()
    init_count = 0
    start_gate = threading.Event()

    def slow_initialize(ctx):
        nonlocal init_count
        # widen the window in which two threads can both observe "not bound"
        start_gate.wait(timeout=2)
        init_count += 1

    provider = Mock()
    provider.initialize.side_effect = slow_initialize

    def call(domain):
        registry.set_provider(domain, provider, wait_for_init=True)

    t1 = threading.Thread(target=call, args=("d1",))
    t2 = threading.Thread(target=call, args=("d2",))
    t1.start()
    t2.start()
    start_gate.set()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert init_count == 1


def test_provider_replaced_during_async_init_does_not_set_ready_status():
    """If a provider is replaced while its async initialize is still running,
    the late PROVIDER_READY event must not resurrect its status."""

    registry = ProviderRegistry()
    init_started = threading.Event()
    init_may_proceed = threading.Event()

    slow_provider = Mock()

    def slow_initialize(ctx):
        init_started.set()
        init_may_proceed.wait(timeout=2)

    slow_provider.initialize.side_effect = slow_initialize

    registry.set_provider("domain", slow_provider)
    assert init_started.wait(timeout=2)

    # replace with a different provider before the slow init finishes
    replacement = Mock()
    registry.set_provider("domain", replacement, wait_for_init=True)

    # now let the slow init complete
    init_may_proceed.set()
    # give the background thread a moment to attempt its (stale) dispatch
    time.sleep(0.1)

    # stale event must not have set READY on the replaced provider
    assert registry.get_provider_status(slow_provider) == ProviderStatus.NOT_READY
    assert registry.get_provider_status(replacement) == ProviderStatus.READY


def test_set_provider_does_not_block_on_hanging_old_shutdown():
    """If the previously-registered provider's shutdown() hangs, a subsequent
    set_provider call must not be blocked by it."""

    registry = ProviderRegistry()

    hanging = Mock()
    hang = threading.Event()
    hanging.shutdown.side_effect = lambda: hang.wait(timeout=5)

    replacement = Mock()

    registry.set_provider("domain", hanging, wait_for_init=True)

    completed = threading.Event()

    def replace():
        registry.set_provider("domain", replacement, wait_for_init=True)
        completed.set()

    threading.Thread(target=replace, daemon=True).start()

    # the swap+init of replacement must complete even though `hanging.shutdown`
    # is still blocked.
    assert completed.wait(timeout=2), (
        "set_provider was blocked by old provider's hanging shutdown()"
    )

    # release the hung shutdown so the test can clean up
    hang.set()


def test_stale_shutdown_does_not_clobber_re_registered_provider():
    """If a provider is replaced and then re-registered while its previous
    (background) shutdown is still finishing, the stale shutdown must not
    pop its status or detach() the freshly-registered instance."""

    registry = ProviderRegistry()

    shutdown_started = threading.Event()
    shutdown_may_proceed = threading.Event()

    provider_a = Mock()

    def slow_shutdown():
        shutdown_started.set()
        shutdown_may_proceed.wait(timeout=5)

    provider_a.shutdown.side_effect = slow_shutdown

    provider_b = Mock()

    # step 1: register A
    registry.set_provider("domain", provider_a, wait_for_init=True)
    assert registry.get_provider_status(provider_a) == ProviderStatus.READY

    # step 2: replace A with B; spawns background shutdown of A which will
    # block inside provider_a.shutdown() until we signal it.
    registry.set_provider("domain", provider_b, wait_for_init=True)
    assert shutdown_started.wait(timeout=2), "A's shutdown thread never started"

    # step 3: re-register A while its previous shutdown is mid-flight
    registry.set_provider("domain", provider_a, wait_for_init=True)
    assert registry.get_provider_status(provider_a) == ProviderStatus.READY

    # step 4: let the stale shutdown of A complete
    shutdown_may_proceed.set()
    # give the background thread a moment to run pop/detach
    time.sleep(0.2)

    # after the stale shutdown completes, A should still be registered and
    # its status should still be READY. If the race triggers, status will
    # fall back to NOT_READY (default for missing entry) and detach was called.
    assert registry.get_provider("domain") is provider_a
    assert registry.get_provider_status(provider_a) == ProviderStatus.READY, (
        "stale shutdown of A clobbered the fresh registration's status"
    )
    provider_a.detach.assert_not_called()


class _SelfEmittingStubProvider(NoOpProvider):
    """Test stub where subclass defines initialize() and emits lifecycle events."""

    emits_lifecycle_events: bool = True

    def __init__(self, init_fn) -> None:
        self._init_fn = init_fn

    def get_metadata(self) -> Metadata:
        return Metadata(name="Self-Emitting Stub")

    def initialize(self, evaluation_context: EvaluationContext) -> None:
        self._init_fn(self, evaluation_context)


class _LegacyInitStubProvider(NoOpProvider):
    """Test stub simulating a pre-v0.9.0 provider relying on SDK synthetic events."""

    emits_lifecycle_events: bool = False

    def __init__(self, init_fn) -> None:
        self._init_fn = init_fn

    def get_metadata(self) -> Metadata:
        return Metadata(name="Legacy Init Stub")

    def initialize(self, evaluation_context: EvaluationContext) -> None:
        self._init_fn(self, evaluation_context)


class _NoInitAbstractStub(NoOpProvider):
    """AbstractProvider-derived stub with no custom initialize() (Condition 2.8.5)."""

    emits_lifecycle_events: bool = False


# Explicitly avoid overriding initialize() directly from AbstractProvider:
_NoInitAbstractStub.initialize = NoOpProvider.__mro__[1].initialize  # type: ignore[method-assign]


def test_self_emitting_provider_does_not_overwrite_error_with_synthetic_ready():
    """Provider emitting READY then ERROR inside initialize() must stay ERROR."""
    registry = ProviderRegistry()

    def init_ready_then_error(
        prov: _SelfEmittingStubProvider, _ctx: EvaluationContext
    ) -> None:
        prov.emit_provider_ready(ProviderEventDetails())
        prov.emit_provider_error(
            ProviderEventDetails(message="boom", error_code=ErrorCode.GENERAL)
        )

    provider = _SelfEmittingStubProvider(init_ready_then_error)
    registry.set_provider("domain", provider, wait_for_init=True)

    assert registry.get_provider_status(provider) == ProviderStatus.ERROR


def test_self_emitting_provider_without_emitting_ready_stays_not_ready():
    """Opted-in provider returning from initialize() without emitting READY stays NOT_READY."""
    registry = ProviderRegistry()
    provider = _SelfEmittingStubProvider(lambda _prov, _ctx: None)

    registry.set_provider("domain", provider, wait_for_init=True)

    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY


def test_self_emitting_provider_error_and_raise_skips_synthetic_error(caplog):
    """Opted-in provider raising after emit_provider_error propagates without synthetic duplicate."""
    registry = ProviderRegistry()
    dispatched: list[tuple[ProviderEvent, ProviderEventDetails]] = []
    original_dispatch = registry.dispatch_event

    def spy_dispatch(prov, event, details):
        dispatched.append((event, details))
        original_dispatch(prov, event, details)

    registry.dispatch_event = spy_dispatch  # type: ignore[method-assign]

    def fail_init(prov: _SelfEmittingStubProvider, _ctx: EvaluationContext) -> None:
        prov.emit_provider_error(
            ProviderEventDetails(
                message="fatal boom", error_code=ErrorCode.PROVIDER_FATAL
            )
        )
        raise ProviderFatalError("fatal boom")

    provider = _SelfEmittingStubProvider(fail_init)
    with (
        caplog.at_level(logging.WARNING, logger="openfeature"),
        pytest.raises(ProviderFatalError),
    ):
        registry.set_provider("domain", provider, wait_for_init=True)

    assert len(dispatched) == 1
    assert dispatched[0][0] == ProviderEvent.PROVIDER_ERROR
    assert dispatched[0][1].error_code == ErrorCode.PROVIDER_FATAL
    assert registry.get_provider_status(provider) == ProviderStatus.FATAL
    assert "deprecated" not in caplog.text


def test_stale_self_emitting_provider_replaced_during_init_drops_ready():
    """If an opted-in provider is replaced while initializing, late READY must not stick."""
    registry = ProviderRegistry()
    init_started = threading.Event()
    init_may_proceed = threading.Event()

    def slow_init(prov: _SelfEmittingStubProvider, _ctx: EvaluationContext) -> None:
        init_started.set()
        init_may_proceed.wait(timeout=2)
        prov.emit_provider_ready(ProviderEventDetails())

    slow = _SelfEmittingStubProvider(slow_init)
    replacement = NoOpProvider()

    registry.set_provider("domain", slow)
    assert init_started.wait(timeout=2)

    registry.set_provider("domain", replacement, wait_for_init=True)
    init_may_proceed.set()
    time.sleep(0.1)

    assert registry.get_provider_status(slow) == ProviderStatus.NOT_READY
    assert registry.get_provider_status(replacement) == ProviderStatus.READY


def test_legacy_provider_emits_deprecation_warning_and_synthesizes_ready(caplog):
    """Legacy provider without emits_lifecycle_events=True logs deprecation warning and still works."""
    registry = ProviderRegistry()
    provider = _LegacyInitStubProvider(lambda _prov, _ctx: None)

    with caplog.at_level(logging.WARNING, logger="openfeature"):
        registry.set_provider("domain", provider, wait_for_init=True)

    assert registry.get_provider_status(provider) == ProviderStatus.READY
    assert "deprecated" in caplog.text


def test_provider_without_initialize_method_condition_2_8_5_no_warning(caplog):
    """Condition 2.8.5: providers without custom initialize() start READY with no deprecation warning."""
    registry = ProviderRegistry()
    provider = _NoInitAbstractStub()

    with caplog.at_level(logging.WARNING, logger="openfeature"):
        registry.set_provider("domain", provider, wait_for_init=True)

    assert registry.get_provider_status(provider) == ProviderStatus.READY
    assert "deprecated" not in caplog.text


def test_first_party_providers_opt_in_and_emit_no_deprecation_warning(caplog):
    """NoOpProvider and InMemoryProvider opt in to lifecycle event ownership."""
    registry = ProviderRegistry()
    noop = NoOpProvider()
    mem = InMemoryProvider({})

    assert noop.emits_lifecycle_events is True
    assert mem.emits_lifecycle_events is True

    with caplog.at_level(logging.WARNING, logger="openfeature"):
        registry.set_provider("noop", noop, wait_for_init=True)
        registry.set_provider("mem", mem, wait_for_init=True)

    assert registry.get_provider_status(noop) == ProviderStatus.READY
    assert registry.get_provider_status(mem) == ProviderStatus.READY
    assert "deprecated" not in caplog.text


def test_subclass_overriding_initialize_without_opt_in_preserves_legacy_events(caplog):
    """Subclasses of InMemoryProvider/NoOpProvider overriding initialize() must not silently inherit opt-in."""

    class _NoOpSubclass(NoOpProvider):
        def initialize(self, evaluation_context: EvaluationContext) -> None:
            pass

    class _InMemorySubclass(InMemoryProvider):
        def initialize(self, evaluation_context: EvaluationContext) -> None:
            pass

    class _InMemoryInheritInitSubclass(InMemoryProvider):
        pass

    registry = ProviderRegistry()
    noop_sub = _NoOpSubclass()
    mem_sub = _InMemorySubclass({})
    mem_inherited = _InMemoryInheritInitSubclass({})

    with caplog.at_level(logging.WARNING, logger="openfeature"):
        registry.set_provider("noop_sub", noop_sub, wait_for_init=True)
        registry.set_provider("mem_sub", mem_sub, wait_for_init=True)

    assert registry.get_provider_status(noop_sub) == ProviderStatus.READY
    assert registry.get_provider_status(mem_sub) == ProviderStatus.READY
    assert caplog.text.count("deprecated") == 2

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="openfeature"):
        registry.set_provider("mem_inherited", mem_inherited, wait_for_init=True)

    assert registry.get_provider_status(mem_inherited) == ProviderStatus.READY
    assert "deprecated" not in caplog.text


def test_self_emitting_provider_async_init_failure_logs_error(caplog):
    """Opted-in provider raising in background initialize() logs error instead of failing silently."""
    registry = ProviderRegistry()
    failed = threading.Event()

    def failing_init(_prov: _SelfEmittingStubProvider, _ctx: EvaluationContext) -> None:
        failed.set()
        raise RuntimeError("async init boom")

    provider = _SelfEmittingStubProvider(failing_init)

    with caplog.at_level(logging.ERROR, logger="openfeature"):
        registry.set_provider("domain", provider, wait_for_init=False)
        assert failed.wait(timeout=2)
        deadline = time.monotonic() + 2
        while (
            time.monotonic() < deadline
            and "failed during initialize()" not in caplog.text
        ):
            time.sleep(0.01)

    assert "failed during initialize()" in caplog.text
    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY


def test_explicit_class_opt_in_preserved_with_instance_bound_initialize():
    """Explicit emits_lifecycle_events = True on the concrete class stays honored if initialize is wrapped."""
    registry = ProviderRegistry()
    provider = _SelfEmittingStubProvider(
        lambda prov, _ctx: prov.emit_provider_error(
            ProviderEventDetails(message="fatal", error_code=ErrorCode.PROVIDER_FATAL)
        )
    )
    original_init = provider.initialize
    provider.initialize = lambda ctx: original_init(ctx)  # type: ignore[method-assign]

    registry.set_provider("domain", provider, wait_for_init=True)

    assert registry.get_provider_status(provider) == ProviderStatus.FATAL


def test_late_synthetic_ready_ignored_after_standalone_shutdown():
    """Standalone shutdown() must prevent late legacy async init from restoring READY."""
    registry = ProviderRegistry()
    init_started = threading.Event()
    init_may_proceed = threading.Event()
    dispatched: list[ProviderEvent] = []
    original_dispatch = registry.dispatch_event

    def spy_dispatch(prov, event, details):
        dispatched.append(event)
        original_dispatch(prov, event, details)

    registry.dispatch_event = spy_dispatch  # type: ignore[method-assign]

    provider = _LegacyInitStubProvider(
        lambda _prov, _ctx: (init_started.set(), init_may_proceed.wait(timeout=2))
    )
    registry.set_provider("domain", provider)
    assert init_started.wait(timeout=2)

    registry.shutdown()
    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY

    init_may_proceed.set()
    time.sleep(0.1)

    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY
    assert dispatched == []

    # Direct dispatch_event calls on a shut-down provider are also ignored.
    original_dispatch(provider, ProviderEvent.PROVIDER_READY, ProviderEventDetails())
    assert registry.get_provider_status(provider) == ProviderStatus.NOT_READY


def test_wait_for_init_reraises_even_if_shutdown_called_before_error():
    """Synchronous wait_for_init=True must still propagate init exceptions after shutdown()."""
    registry = ProviderRegistry()

    def shutdown_then_fail(
        _prov: _LegacyInitStubProvider, _ctx: EvaluationContext
    ) -> None:
        registry.shutdown()
        raise ProviderFatalError("boom after shutdown")

    provider = _LegacyInitStubProvider(shutdown_then_fail)
    with pytest.raises(ProviderFatalError, match="boom after shutdown"):
        registry.set_provider("domain", provider, wait_for_init=True)


def test_replaced_provider_not_retained_in_shut_down_set():
    """Replacing an unused provider must not retain it in _shut_down_providers."""
    registry = ProviderRegistry()
    old = _LegacyInitStubProvider(lambda _prov, _ctx: None)
    new = NoOpProvider()

    registry.set_provider("domain", old, wait_for_init=True)
    registry.set_provider("domain", new, wait_for_init=True)
    time.sleep(0.1)

    assert old not in registry._shut_down_providers
