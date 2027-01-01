from openfeature.evaluation_context import EvaluationContext
from openfeature.flag_evaluation import FlagResolutionDetails, Reason
from openfeature.provider.in_memory_provider import InMemoryFlag


def context_func(flag: InMemoryFlag, evaluation_context: EvaluationContext):
    expects = {"fn": "Sulisław", "ln": "Świętopełk", "age": 29, "customer": False}

    if expects != evaluation_context.attributes:
        return FlagResolutionDetails(
            value=flag.variants[flag.default_variant],
            reason=Reason.DEFAULT,
            variant=flag.default_variant,
        )

    return FlagResolutionDetails(
        value=flag.variants["internal"],
        reason=Reason.TARGETING_MATCH,
        variant="internal",
    )


def targeted_zero_evaluator(flag: InMemoryFlag, evaluation_context: EvaluationContext):
    if evaluation_context.attributes.get("email") == "ballmer@macrosoft.com":
        return FlagResolutionDetails(
            value=flag.variants["zero"],
            reason=Reason.TARGETING_MATCH,
            variant="zero",
            flag_metadata=flag.flag_metadata,
        )

    return FlagResolutionDetails(
        value=flag.variants[flag.default_variant],
        reason=Reason.DEFAULT,
        variant=flag.default_variant,
        flag_metadata=flag.flag_metadata,
    )


def complex_targeting_evaluator(
    flag: InMemoryFlag, evaluation_context: EvaluationContext
):
    attrs = evaluation_context.attributes
    email = attrs.get("email")
    customer = attrs.get("customer")
    age = attrs.get("age")
    if (
        email == "ballmer@macrosoft.com"
        and customer is False
        and isinstance(age, int | float)
        and not isinstance(age, bool)
        and age > 10
    ):
        return FlagResolutionDetails(
            value=flag.variants["internal"],
            reason=Reason.TARGETING_MATCH,
            variant="internal",
            flag_metadata=flag.flag_metadata,
        )

    return FlagResolutionDetails(
        value=flag.variants[flag.default_variant],
        reason=Reason.DEFAULT,
        variant=flag.default_variant,
        flag_metadata=flag.flag_metadata,
    )


OBJECT_TEMPLATE = {
    "showImages": True,
    "title": "Check out these pics!",
    "imagesPerPage": 100,
}


IN_MEMORY_FLAGS = {
    "boolean-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="on",
        variants={"on": True, "off": False},
        context_evaluator=None,
    ),
    "string-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="greeting",
        variants={"greeting": "hi", "parting": "bye"},
        context_evaluator=None,
    ),
    "integer-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="ten",
        variants={"one": 1, "ten": 10},
        context_evaluator=None,
    ),
    "float-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="half",
        variants={"tenth": 0.1, "half": 0.5},
        context_evaluator=None,
    ),
    "object-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="template",
        variants={
            "empty": {},
            "template": OBJECT_TEMPLATE,
        },
        context_evaluator=None,
    ),
    "boolean-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": False, "non-zero": True},
    ),
    "string-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": "", "non-zero": "str"},
    ),
    "integer-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": 0, "non-zero": 1},
    ),
    "float-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": 0.0, "non-zero": 1.0},
    ),
    "object-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": {}, "non-zero": OBJECT_TEMPLATE},
    ),
    "boolean-targeted-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": False, "non-zero": True},
        context_evaluator=targeted_zero_evaluator,
    ),
    "string-targeted-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": "", "non-zero": "str"},
        context_evaluator=targeted_zero_evaluator,
    ),
    "integer-targeted-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": 0, "non-zero": 1},
        context_evaluator=targeted_zero_evaluator,
    ),
    "float-targeted-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": 0.0, "non-zero": 1.0},
        context_evaluator=targeted_zero_evaluator,
    ),
    "object-targeted-zero-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="zero",
        variants={"zero": {}, "non-zero": OBJECT_TEMPLATE},
        context_evaluator=targeted_zero_evaluator,
    ),
    "complex-targeted": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="external",
        variants={"internal": "INTERNAL", "external": "EXTERNAL"},
        context_evaluator=complex_targeting_evaluator,
    ),
    "boolean-disabled-flag": InMemoryFlag(
        state=InMemoryFlag.State.DISABLED,
        default_variant="on",
        variants={"on": True, "off": False},
    ),
    "string-disabled-flag": InMemoryFlag(
        state=InMemoryFlag.State.DISABLED,
        default_variant="greeting",
        variants={"greeting": "hi", "parting": "bye"},
    ),
    "integer-disabled-flag": InMemoryFlag(
        state=InMemoryFlag.State.DISABLED,
        default_variant="ten",
        variants={"one": 1, "ten": 10},
    ),
    "float-disabled-flag": InMemoryFlag(
        state=InMemoryFlag.State.DISABLED,
        default_variant="half",
        variants={"tenth": 0.1, "half": 0.5},
    ),
    "object-disabled-flag": InMemoryFlag(
        state=InMemoryFlag.State.DISABLED,
        default_variant="template",
        variants={"empty": {}, "template": OBJECT_TEMPLATE},
    ),
    "context-aware": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        variants={"internal": "INTERNAL", "external": "EXTERNAL"},
        default_variant="external",
        context_evaluator=context_func,
    ),
    "wrong-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        variants={"one": "uno", "two": "dos"},
        default_variant="one",
    ),
    "metadata-flag": InMemoryFlag(
        state=InMemoryFlag.State.ENABLED,
        default_variant="on",
        variants={"on": True, "off": False},
        context_evaluator=None,
        flag_metadata={
            "string": "1.0.2",
            "integer": 2,
            "float": 0.1,
            "boolean": True,
        },
    ),
}
