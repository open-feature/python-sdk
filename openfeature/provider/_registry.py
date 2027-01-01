import logging
import threading

from openfeature._event_support import run_handlers_for_provider
from openfeature.evaluation_context import EvaluationContext, get_evaluation_context
from openfeature.event import (
    ProviderEvent,
    ProviderEventDetails,
)
from openfeature.exception import ErrorCode, GeneralError, OpenFeatureError
from openfeature.provider import AbstractProvider, FeatureProvider, ProviderStatus
from openfeature.provider.no_op_provider import NoOpProvider

logger = logging.getLogger("openfeature")


def _emits_lifecycle_events(provider: FeatureProvider) -> bool:
    # Identity check prevents Mock/MagicMock attributes from falsely opting in.
    if getattr(provider, "emits_lifecycle_events", False) is not True:
        return False

    try:
        inst_vars = vars(provider)
    except TypeError:
        inst_vars = {}

    if "emits_lifecycle_events" in inst_vars:
        return inst_vars["emits_lifecycle_events"] is True

    cls = type(provider)
    if "emits_lifecycle_events" in cls.__dict__:
        return True
    if "initialize" in inst_vars:
        return False

    mro = cls.__mro__
    init_idx = next(
        (idx for idx, base in enumerate(mro) if "initialize" in base.__dict__),
        len(mro),
    )
    emits_idx = next(
        (
            idx
            for idx, base in enumerate(mro)
            if "emits_lifecycle_events" in base.__dict__
        ),
        len(mro),
    )
    return emits_idx <= init_idx


def _has_initialize(provider: FeatureProvider) -> bool:
    init = getattr(provider, "initialize", None)
    if init is None or not callable(init):
        return False
    return not (
        isinstance(provider, AbstractProvider)
        and "initialize" not in vars(provider)
        and getattr(type(provider), "initialize", None) is AbstractProvider.initialize
    )


class ProviderRegistry:
    _default_provider: FeatureProvider
    _providers: dict[str, FeatureProvider]
    _provider_status: dict[FeatureProvider, ProviderStatus]
    _shut_down_providers: set[FeatureProvider]
    _lock: threading.RLock

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._default_provider = NoOpProvider()
        self._providers = {}
        self._provider_status = {
            self._default_provider: ProviderStatus.READY,
        }
        self._shut_down_providers = set()
        self._default_provider.attach(self.dispatch_event)

    def set_provider(
        self, domain: str, provider: FeatureProvider, wait_for_init: bool = False
    ) -> None:
        if provider is None:
            raise GeneralError(error_message="No provider")
        if domain is None:
            raise GeneralError(error_message="No domain")

        old_provider: FeatureProvider | None = None
        needs_init = False
        with self._lock:
            old_provider = self._providers.get(domain)
            self._providers[domain] = provider
            was_shut_down = provider in self._shut_down_providers
            self._shut_down_providers.discard(provider)
            already_bound = provider is self._default_provider or any(
                p is provider for d, p in self._providers.items() if d != domain
            )
            if not already_bound or was_shut_down:
                needs_init = True
                self._provider_status[provider] = ProviderStatus.NOT_READY

        if needs_init:
            self._initialize_provider(provider, wait_for_init=wait_for_init)

        # old-provider shutdown is always async so a hanging shutdown() cannot
        # block set_provider.
        if old_provider is not None and old_provider is not provider:
            self._shutdown_if_unused(old_provider)

    def get_provider(self, domain: str | None) -> FeatureProvider:
        if domain is None:
            return self._default_provider
        return self._providers.get(domain, self._default_provider)

    def set_default_provider(
        self, provider: FeatureProvider, wait_for_init: bool = False
    ) -> None:
        if provider is None:
            raise GeneralError(error_message="No provider")

        old_provider: FeatureProvider | None = None
        needs_init = False
        with self._lock:
            old_provider = self._default_provider
            self._default_provider = provider
            was_shut_down = provider in self._shut_down_providers
            self._shut_down_providers.discard(provider)
            if (
                provider is not old_provider
                and provider not in self._providers.values()
            ) or was_shut_down:
                needs_init = True
                self._provider_status[provider] = ProviderStatus.NOT_READY

        if needs_init:
            self._initialize_provider(provider, wait_for_init=wait_for_init)

        if old_provider is not None and old_provider is not provider:
            self._shutdown_if_unused(old_provider)

    def get_default_provider(self) -> FeatureProvider:
        return self._default_provider

    def clear_providers(self) -> None:
        self.shutdown()
        with self._lock:
            self._providers.clear()
            self._shut_down_providers.clear()
            self._default_provider = NoOpProvider()
            self._provider_status = {
                self._default_provider: ProviderStatus.READY,
            }
            self._default_provider.attach(self.dispatch_event)

    def shutdown(self) -> None:
        with self._lock:
            providers = {self._default_provider, *self._providers.values()}

        for provider in providers:
            self._shutdown_provider(provider)

    def _get_evaluation_context(self) -> EvaluationContext:
        return get_evaluation_context()

    def _is_registered_locked(self, provider: FeatureProvider) -> bool:
        if provider in self._shut_down_providers:
            return False
        return (
            provider is self._default_provider or provider in self._providers.values()
        )

    def _initialize_provider(
        self, provider: FeatureProvider, wait_for_init: bool
    ) -> None:
        provider.attach(self.dispatch_event)
        if not _has_initialize(provider):
            # Condition 2.8.5: nothing async to initialize; dispatch READY on its behalf.
            self.dispatch_event(
                provider, ProviderEvent.PROVIDER_READY, ProviderEventDetails()
            )
            return
        owns_events = _emits_lifecycle_events(provider)
        if not owns_events:
            logger.warning(
                "Provider %s relies on deprecated SDK-synthesized lifecycle events; "
                "set emits_lifecycle_events = True and emit PROVIDER_READY/"
                "PROVIDER_ERROR during initialize() instead.",
                type(provider).__name__,
            )
        if wait_for_init:
            self._run_initialize(
                provider, raise_on_error=True, emits_events=owns_events
            )
            return

        thread = threading.Thread(
            target=self._run_initialize,
            args=(provider,),
            kwargs={"raise_on_error": False, "emits_events": owns_events},
            daemon=True,
        )
        thread.start()

    def _run_initialize(
        self,
        provider: FeatureProvider,
        raise_on_error: bool = False,
        emits_events: bool = False,
    ) -> None:
        try:
            provider.initialize(self._get_evaluation_context())
            if emits_events:
                return
            # stale init: provider was replaced/shut down during initialize(); drop event.
            # Check active registration, not _provider_status, since replaced providers
            # remain in _provider_status until async shutdown pops them.
            with self._lock:
                if not self._is_registered_locked(provider):
                    return
            self.dispatch_event(
                provider, ProviderEvent.PROVIDER_READY, ProviderEventDetails()
            )
        except Exception as err:
            if not emits_events:
                with self._lock:
                    is_registered = self._is_registered_locked(provider)
                if is_registered:
                    error_code = (
                        err.error_code
                        if isinstance(err, OpenFeatureError)
                        else ErrorCode.GENERAL
                    )
                    self.dispatch_event(
                        provider,
                        ProviderEvent.PROVIDER_ERROR,
                        ProviderEventDetails(
                            message=f"Provider initialization failed: {err}",
                            error_code=error_code,
                        ),
                    )
            elif not raise_on_error:
                logger.error(
                    "Provider %s failed during initialize()",
                    type(provider).__name__,
                    exc_info=err,
                )
            if raise_on_error:
                raise

    def _shutdown_if_unused(self, provider: FeatureProvider) -> None:
        # only shut down if no longer referenced. shutdown runs on a daemon
        # thread so a hanging shutdown() cannot block the caller.
        with self._lock:
            if provider is self._default_provider:
                return
            if provider in self._providers.values():
                return

        thread = threading.Thread(
            target=self._shutdown_provider,
            args=(provider,),
            kwargs={"abort_if_re_registered": True},
            daemon=True,
        )
        thread.start()

    def _shutdown_provider(
        self, provider: FeatureProvider, abort_if_re_registered: bool = False
    ) -> None:
        try:
            if hasattr(provider, "shutdown"):
                provider.shutdown()
            with self._lock:
                is_bound = (
                    provider is self._default_provider
                    or provider in self._providers.values()
                )
                # if provider is being re-registered, leave its status and event wiring intact
                if abort_if_re_registered and is_bound:
                    return
                self._provider_status.pop(provider, None)
                if is_bound:
                    self._shut_down_providers.add(provider)
                provider.detach()
        except Exception as err:
            self.dispatch_event(
                provider,
                ProviderEvent.PROVIDER_ERROR,
                ProviderEventDetails(
                    message=f"Provider shutdown failed: {err}",
                    error_code=ErrorCode.PROVIDER_FATAL,
                ),
            )
            provider.detach()

    def get_provider_status(self, provider: FeatureProvider) -> ProviderStatus:
        return self._provider_status.get(provider, ProviderStatus.NOT_READY)

    def dispatch_event(
        self,
        provider: FeatureProvider,
        event: ProviderEvent,
        details: ProviderEventDetails,
    ) -> None:
        with self._lock:
            if not self._is_registered_locked(provider):
                return
            self._update_provider_status(provider, event, details)
        run_handlers_for_provider(provider, event, details)

    def _update_provider_status(
        self,
        provider: FeatureProvider,
        event: ProviderEvent,
        details: ProviderEventDetails,
    ) -> None:
        with self._lock:
            if event == ProviderEvent.PROVIDER_READY:
                self._provider_status[provider] = ProviderStatus.READY
            elif event == ProviderEvent.PROVIDER_STALE:
                self._provider_status[provider] = ProviderStatus.STALE
            elif event == ProviderEvent.PROVIDER_ERROR:
                status = (
                    ProviderStatus.FATAL
                    if details.error_code == ErrorCode.PROVIDER_FATAL
                    else ProviderStatus.ERROR
                )
                self._provider_status[provider] = status


provider_registry = ProviderRegistry()
