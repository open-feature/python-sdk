import copy
import dataclasses
import json
import pickle
from collections.abc import Mapping

import pytest

from openfeature.exception import ErrorCode
from openfeature.flag_evaluation import (
    FlagEvaluationDetails,
    FlagResolutionDetails,
    Reason,
)


def test_evaluation_details_reason_should_be_a_string():
    # Given
    flag_key = "my-flag"
    flag_value = 100
    variant = "1-hundred"
    flag_metadata = {}
    reason = Reason.DEFAULT
    error_code = ErrorCode.GENERAL
    error_message = "message"

    # When
    flag_details = FlagEvaluationDetails(
        flag_key,
        flag_value,
        variant,
        flag_metadata,
        reason,
        error_code,
        error_message,
    )

    # Then
    assert flag_key == flag_details.flag_key
    assert flag_value == flag_details.value
    assert variant == flag_details.variant
    assert error_code == flag_details.error_code
    assert error_message == flag_details.error_message
    assert reason == flag_details.reason


def test_evaluation_details_reason_should_be_a_string_when_set():
    # Given
    flag_key = "my-flag"
    flag_value = 100
    variant = "1-hundred"
    reason = Reason.DEFAULT
    error_code = ErrorCode.GENERAL
    error_message = "message"

    # When
    flag_details = FlagEvaluationDetails(
        flag_key,
        flag_value,
        variant,
        reason,
        error_code,
        error_message,
    )
    flag_details.reason = Reason.STATIC

    # Then
    assert Reason.STATIC == flag_details.reason  # noqa: SIM300


def test_reason_str():
    assert str(Reason.DEFAULT) == "DEFAULT"


def test_to_flag_evaluation_details_copies_flag_metadata():
    source_metadata = {"env": "prod"}
    resolution = FlagResolutionDetails(
        value=True,
        reason=Reason.STATIC,
        flag_metadata=source_metadata,
    )

    details = resolution.to_flag_evaluation_details("my-flag")
    assert isinstance(details.flag_metadata, Mapping)
    with pytest.raises(TypeError):
        details.flag_metadata["env"] = "mutated"  # type: ignore[index]

    source_metadata["env"] = "mutated-source"
    assert details.flag_metadata == {"env": "prod"}
    assert resolution.flag_metadata["env"] == "mutated-source"

    asdict_details = dataclasses.asdict(details)
    assert asdict_details["flag_metadata"] == {"env": "prod"}
    assert json.loads(json.dumps(asdict_details))["flag_metadata"] == {"env": "prod"}
    assert copy.deepcopy(details) == details
    assert pickle.loads(pickle.dumps(details)) == details  # noqa: S301


def test_to_flag_evaluation_details_handles_none_metadata():
    resolution = FlagResolutionDetails(
        value=True,
        reason=Reason.STATIC,
        flag_metadata=None,  # type: ignore[arg-type]
    )

    details = resolution.to_flag_evaluation_details("my-flag")
    assert details.flag_metadata == {}
    with pytest.raises(TypeError):
        details.flag_metadata["env"] = "mutated"  # type: ignore[index]
