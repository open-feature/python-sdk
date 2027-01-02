import json
import logging
from collections.abc import Mapping
from dataclasses import fields, is_dataclass

from openfeature.evaluation_context import EvaluationContext
from openfeature.exception import ErrorCode, OpenFeatureError
from openfeature.flag_evaluation import FlagEvaluationDetails, FlagValueType
from openfeature.hook import Hook, HookContext, HookHints


def _json_default(obj: object) -> object:
    if isinstance(obj, Mapping):
        return dict(obj)
    if is_dataclass(obj) and not isinstance(obj, type):
        return {field.name: getattr(obj, field.name) for field in fields(obj)}
    return str(obj)


class LoggingHook(Hook):
    def __init__(
        self,
        include_evaluation_context: bool = False,
        logger: logging.Logger | None = None,
    ):
        self.logger = logger or logging.getLogger("openfeature")
        self.include_evaluation_context = include_evaluation_context

    def _build_args(self, hook_context: HookContext, stage: str) -> dict:
        args = {
            "domain": hook_context.client_metadata.domain
            if hook_context.client_metadata
            else None,
            "provider_name": hook_context.provider_metadata.name
            if hook_context.provider_metadata
            else None,
            "flag_key": hook_context.flag_key,
            "default_value": hook_context.default_value,
            "stage": stage,
        }
        if self.include_evaluation_context:
            args["evaluation_context"] = json.dumps(
                {
                    "targeting_key": hook_context.evaluation_context.targeting_key,
                    "attributes": hook_context.evaluation_context.attributes,
                },
                default=_json_default,
            )
        return args

    def before(
        self, hook_context: HookContext, hints: HookHints
    ) -> EvaluationContext | None:
        args = self._build_args(hook_context, "before")
        self.logger.debug("Flag evaluation %s", args)
        return None

    def after(
        self,
        hook_context: HookContext,
        details: FlagEvaluationDetails[FlagValueType],
        hints: HookHints,
    ) -> None:
        args = self._build_args(hook_context, "after")
        args["reason"] = details.reason
        args["variant"] = details.variant
        args["value"] = details.value
        self.logger.debug("Flag evaluation %s", args)

    def error(
        self, hook_context: HookContext, exception: Exception, hints: HookHints
    ) -> None:
        args = self._build_args(hook_context, "error")
        if isinstance(exception, OpenFeatureError):
            args["error_code"] = exception.error_code
            args["error_message"] = exception.error_message
        else:
            args["error_code"] = ErrorCode.GENERAL
            args["error_message"] = str(exception)
        self.logger.error("Flag evaluation %s", args)
