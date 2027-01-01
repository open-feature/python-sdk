from __future__ import annotations

import atexit
import threading
import typing
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from logging import getLogger

from openfeature.event import (
    EventDetails,
    EventHandler,
    ProviderEvent,
    ProviderEventDetails,
)
from openfeature.provider import FeatureProvider, ProviderStatus

if typing.TYPE_CHECKING:
    from openfeature.client import OpenFeatureClient


logger = getLogger("openfeature")
_event_executor = ThreadPoolExecutor(thread_name_prefix="openfeature-event-handler")
atexit.register(_event_executor.shutdown, wait=True)

_dispatch_lock = threading.RLock()

_global_lock = threading.RLock()
_global_handlers: dict[ProviderEvent, list[EventHandler]] = defaultdict(list)

_client_lock = threading.RLock()
_client_handlers: dict[OpenFeatureClient, dict[ProviderEvent, list[EventHandler]]] = (
    defaultdict(lambda: defaultdict(list))
)


def run_client_handlers(
    client: OpenFeatureClient, event: ProviderEvent, details: EventDetails
) -> None:
    with _client_lock:
        handlers_by_event = _client_handlers.get(client)
        if handlers_by_event is None:
            return

        handlers = tuple(handlers_by_event.get(event, ()))

    for handler in handlers:
        _submit_handler(handler, details)


def run_global_handlers(event: ProviderEvent, details: EventDetails) -> None:
    with _global_lock:
        handlers = tuple(_global_handlers.get(event, ()))

    for handler in handlers:
        _submit_handler(handler, details)


def add_client_handler(
    client: OpenFeatureClient, event: ProviderEvent, handler: EventHandler
) -> None:
    with _dispatch_lock:
        with _client_lock:
            handlers = _client_handlers[client][event]
            handlers.append(handler)
        immediate_provider = _get_immediate_provider(client, event)

    if immediate_provider is not None:
        _submit_handler(
            handler,
            EventDetails(provider_name=immediate_provider.get_metadata().name),
        )


def remove_client_handler(
    client: OpenFeatureClient, event: ProviderEvent, handler: EventHandler
) -> None:
    with _client_lock:
        handlers = _client_handlers[client][event]
        handlers.remove(handler)


def add_global_handler(event: ProviderEvent, handler: EventHandler) -> None:
    from openfeature.api import get_client  # noqa: PLC0415

    with _dispatch_lock:
        with _global_lock:
            _global_handlers[event].append(handler)
        immediate_provider = _get_immediate_provider(get_client(), event)

    if immediate_provider is not None:
        _submit_handler(
            handler,
            EventDetails(provider_name=immediate_provider.get_metadata().name),
        )


def remove_global_handler(event: ProviderEvent, handler: EventHandler) -> None:
    with _global_lock:
        _global_handlers[event].remove(handler)


def run_handlers_for_provider(
    provider: FeatureProvider,
    event: ProviderEvent,
    provider_details: ProviderEventDetails,
    before_snapshot: Callable[[], None] | None = None,
) -> None:
    with _dispatch_lock:
        if before_snapshot is not None:
            before_snapshot()
        with _global_lock:
            global_handlers = tuple(_global_handlers.get(event, ()))
        with _client_lock:
            clients = tuple(
                client for client in _client_handlers if client.provider == provider
            )
            client_handler_batches = tuple(
                tuple(_client_handlers[client].get(event, ())) for client in clients
            )

    if not global_handlers and not any(client_handler_batches):
        return

    details = EventDetails.from_provider_event_details(
        provider.get_metadata().name, provider_details
    )
    for handler in global_handlers:
        _submit_handler(handler, details)
    for handlers in client_handler_batches:
        for handler in handlers:
            _submit_handler(handler, details)


def _get_immediate_provider(
    client: OpenFeatureClient, event: ProviderEvent
) -> FeatureProvider | None:
    from openfeature.provider._registry import provider_registry  # noqa: PLC0415

    status_to_event = {
        ProviderStatus.READY: ProviderEvent.PROVIDER_READY,
        ProviderStatus.ERROR: ProviderEvent.PROVIDER_ERROR,
        ProviderStatus.FATAL: ProviderEvent.PROVIDER_ERROR,
        ProviderStatus.STALE: ProviderEvent.PROVIDER_STALE,
    }
    # Snapshot provider once so status and metadata come from the same instance.
    provider = client.provider
    status = provider_registry.get_provider_status(provider)
    if event == status_to_event.get(status):
        return provider
    return None


def _submit_handler(handler: EventHandler, details: EventDetails) -> None:
    _event_executor.submit(_run_handler, handler, details)


def _run_handler(handler: EventHandler, details: EventDetails) -> None:
    try:
        handler(details)
    except Exception:
        logger.exception("Unhandled exception in OpenFeature event handler")


def clear() -> None:
    with _global_lock, _client_lock:
        _global_handlers.clear()
        _client_handlers.clear()
