from __future__ import annotations

import threading
import typing
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from openfeature.exception import GeneralError

__all__ = [
    "EvaluationContext",
    "clear_evaluation_context",
    "get_evaluation_context",
    "set_evaluation_context",
]

# https://openfeature.dev/specification/sections/evaluation-context#requirement-312
EvaluationContextAttribute: typing.TypeAlias = (
    bool
    | int
    | float
    | str
    | datetime
    | Sequence["EvaluationContextAttribute"]
    | Mapping[str, "EvaluationContextAttribute"]
)


@dataclass
class EvaluationContext:
    targeting_key: str | None = None
    attributes: Mapping[str, EvaluationContextAttribute] = field(default_factory=dict)

    def merge(self, ctx2: EvaluationContext) -> EvaluationContext:
        if not (self and ctx2):
            return self or ctx2

        attributes = {**self.attributes, **ctx2.attributes}
        targeting_key = ctx2.targeting_key or self.targeting_key

        return EvaluationContext(targeting_key=targeting_key, attributes=attributes)


def get_evaluation_context() -> EvaluationContext:
    with _evaluation_context_lock:
        return _evaluation_context


def set_evaluation_context(evaluation_context: EvaluationContext) -> None:
    global _evaluation_context
    if evaluation_context is None:
        raise GeneralError(error_message="No api level evaluation context")
    with _evaluation_context_lock:
        _evaluation_context = evaluation_context


def clear_evaluation_context() -> None:
    set_evaluation_context(EvaluationContext())


# need to be at the bottom, because of the definition order
_evaluation_context = EvaluationContext()
_evaluation_context_lock = threading.RLock()
