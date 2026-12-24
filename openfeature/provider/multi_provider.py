from __future__ import annotations

import asyncio
import typing
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from openfeature.evaluation_context import EvaluationContext
from openfeature.event import ProviderEvent, ProviderEventDetails
from openfeature.exception import ErrorCode, OpenFeatureError
from openfeature.flag_evaluation import FlagResolutionDetails, Reason
from openfeature.provider import AbstractProvider, FeatureProvider, Metadata
from openfeature.track import TrackingEventDetails

if typing.TYPE_CHECKING:
    from openfeature.flag_evaluation import FlagValueType
    from openfeature.hook import Hook

__all__ = [
    "EvaluationStrategy",
    "FirstMatchStrategy",
    "MultiProvider",
    "MultiProviderMetadata",
    "NamedProvider",
]


@dataclass
class MultiProviderMetadata(Metadata):
    name: str = "Multi-Provider"


@dataclass(frozen=True)
class NamedProvider:
    """A provider paired with the name used to identify it in errors."""

    name: str
    provider: FeatureProvider


@dataclass(frozen=True)
class ProviderResolution:
    provider_name: str
    details: FlagResolutionDetails[typing.Any] | None = None
    error: Exception | None = None


class EvaluationStrategy(typing.Protocol):
    """Decides which provider result a MultiProvider returns.

    Implementations receive every provider's outcome (in provider order)
    plus the caller's default value, and return the final resolution.
    """

    def evaluate(
        self,
        resolutions: Sequence[ProviderResolution],
        default_value: typing.Any,
    ) -> FlagResolutionDetails[typing.Any]: ...


class FirstMatchStrategy:
    """Return the first successful resolution, in provider order.

    A provider that reports ``FLAG_NOT_FOUND`` is skipped so a later
    provider can still resolve the flag. Any other error is remembered
    and evaluation continues; if no provider succeeds, the default value
    is returned with an aggregated error describing each failure.
    """

    def evaluate(
        self,
        resolutions: Sequence[ProviderResolution],
        default_value: typing.Any,
    ) -> FlagResolutionDetails[typing.Any]:
        errors: list[str] = []
        first_error_code: ErrorCode | None = None
        for resolution in resolutions:
            if resolution.error is not None:
                code = (
                    resolution.error.error_code
                    if isinstance(resolution.error, OpenFeatureError)
                    else ErrorCode.GENERAL
                )
                if first_error_code is None and code != ErrorCode.FLAG_NOT_FOUND:
                    first_error_code = code
                errors.append(f"{resolution.provider_name}: {resolution.error}")
                continue
            details = resolution.details
            if details is None:  # pragma: no cover - defensive
                continue
            if details.error_code is None:
                return details
            if (
                first_error_code is None
                and details.error_code != ErrorCode.FLAG_NOT_FOUND
            ):
                first_error_code = details.error_code
            errors.append(
                f"{resolution.provider_name}: "
                f"{details.error_message or details.error_code}"
            )

        if not resolutions:
            return FlagResolutionDetails(
                value=default_value,
                reason=Reason.DEFAULT,
                error_code=ErrorCode.FLAG_NOT_FOUND,
                error_message="MultiProvider has no providers configured",
            )
        return FlagResolutionDetails(
            value=default_value,
            reason=Reason.ERROR,
            error_code=first_error_code or ErrorCode.FLAG_NOT_FOUND,
            error_message="; ".join(errors),
        )


V = typing.TypeVar("V")


class MultiProvider(AbstractProvider):
    """Combine several providers behind a single provider interface.

    Providers are consulted in order using the configured
    :class:`EvaluationStrategy` (first match by default), as described in
    Appendix A of the OpenFeature specification. Lifecycle calls
    (``initialize``/``shutdown``/``track``) fan out to every provider, and
    provider events from children are forwarded to the attached handler.

    Providers may be passed as plain provider instances (named after
    their metadata, de-duplicated with a numeric suffix) or as
    :class:`NamedProvider` pairs to control the names.
    """

    def __init__(
        self,
        providers: Sequence[FeatureProvider | NamedProvider],
        strategy: EvaluationStrategy | None = None,
    ) -> None:
        self._providers: list[NamedProvider] = []
        used_names: set[str] = set()
        for entry in providers:
            if isinstance(entry, NamedProvider):
                name, provider = entry.name, entry.provider
            else:
                provider = entry
                name = provider.get_metadata().name
            unique_name = name
            suffix = 2
            while unique_name in used_names:
                unique_name = f"{name}-{suffix}"
                suffix += 1
            used_names.add(unique_name)
            self._providers.append(NamedProvider(unique_name, provider))
        self._strategy = strategy or FirstMatchStrategy()

    @property
    def providers(self) -> list[NamedProvider]:
        return list(self._providers)

    def get_metadata(self) -> Metadata:
        return MultiProviderMetadata()

    def get_provider_hooks(self) -> list[Hook]:
        hooks: list[Hook] = []
        for named in self._providers:
            hooks.extend(named.provider.get_provider_hooks())
        return hooks

    def attach(
        self,
        on_emit: Callable[[FeatureProvider, ProviderEvent, ProviderEventDetails], None],
    ) -> None:
        super().attach(on_emit)
        for named in self._providers:
            named.provider.attach(
                lambda _provider, event, details: self.emit(event, details)
            )

    def detach(self) -> None:
        for named in self._providers:
            named.provider.detach()
        super().detach()

    def initialize(self, evaluation_context: EvaluationContext) -> None:
        for named in self._providers:
            named.provider.initialize(evaluation_context)

    def shutdown(self) -> None:
        for named in self._providers:
            named.provider.shutdown()

    def track(
        self,
        tracking_event_name: str,
        evaluation_context: EvaluationContext | None = None,
        tracking_event_details: TrackingEventDetails | None = None,
    ) -> None:
        for named in self._providers:
            named.provider.track(
                tracking_event_name, evaluation_context, tracking_event_details
            )

    # -- resolution -----------------------------------------------------

    def _resolve(
        self,
        method: str,
        flag_key: str,
        default_value: V,
        evaluation_context: EvaluationContext | None,
    ) -> FlagResolutionDetails[V]:
        resolutions: list[ProviderResolution] = []
        for named in self._providers:
            try:
                details = getattr(named.provider, method)(
                    flag_key, default_value, evaluation_context
                )
                resolutions.append(ProviderResolution(named.name, details))
            except Exception as error:  # noqa: PERF203 - provider errors are aggregated, not raised
                resolutions.append(ProviderResolution(named.name, error=error))
        return self._strategy.evaluate(resolutions, default_value)

    async def _resolve_async(
        self,
        method: str,
        flag_key: str,
        default_value: V,
        evaluation_context: EvaluationContext | None,
    ) -> FlagResolutionDetails[V]:
        async def call(named: NamedProvider) -> ProviderResolution:
            try:
                details = await getattr(named.provider, method)(
                    flag_key, default_value, evaluation_context
                )
                return ProviderResolution(named.name, details)
            except Exception as error:
                return ProviderResolution(named.name, error=error)

        resolutions = await asyncio.gather(*(call(named) for named in self._providers))
        return self._strategy.evaluate(list(resolutions), default_value)

    def resolve_boolean_details(
        self,
        flag_key: str,
        default_value: bool,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[bool]:
        return self._resolve(
            "resolve_boolean_details", flag_key, default_value, evaluation_context
        )

    async def resolve_boolean_details_async(
        self,
        flag_key: str,
        default_value: bool,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[bool]:
        return await self._resolve_async(
            "resolve_boolean_details_async",
            flag_key,
            default_value,
            evaluation_context,
        )

    def resolve_string_details(
        self,
        flag_key: str,
        default_value: str,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[str]:
        return self._resolve(
            "resolve_string_details", flag_key, default_value, evaluation_context
        )

    async def resolve_string_details_async(
        self,
        flag_key: str,
        default_value: str,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[str]:
        return await self._resolve_async(
            "resolve_string_details_async",
            flag_key,
            default_value,
            evaluation_context,
        )

    def resolve_integer_details(
        self,
        flag_key: str,
        default_value: int,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[int]:
        return self._resolve(
            "resolve_integer_details", flag_key, default_value, evaluation_context
        )

    async def resolve_integer_details_async(
        self,
        flag_key: str,
        default_value: int,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[int]:
        return await self._resolve_async(
            "resolve_integer_details_async",
            flag_key,
            default_value,
            evaluation_context,
        )

    def resolve_float_details(
        self,
        flag_key: str,
        default_value: float,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[float]:
        return self._resolve(
            "resolve_float_details", flag_key, default_value, evaluation_context
        )

    async def resolve_float_details_async(
        self,
        flag_key: str,
        default_value: float,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[float]:
        return await self._resolve_async(
            "resolve_float_details_async",
            flag_key,
            default_value,
            evaluation_context,
        )

    def resolve_object_details(
        self,
        flag_key: str,
        default_value: Sequence[FlagValueType] | Mapping[str, FlagValueType],
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[Sequence[FlagValueType] | Mapping[str, FlagValueType]]:
        return self._resolve(
            "resolve_object_details", flag_key, default_value, evaluation_context
        )

    async def resolve_object_details_async(
        self,
        flag_key: str,
        default_value: Sequence[FlagValueType] | Mapping[str, FlagValueType],
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[Sequence[FlagValueType] | Mapping[str, FlagValueType]]:
        return await self._resolve_async(
            "resolve_object_details_async",
            flag_key,
            default_value,
            evaluation_context,
        )
