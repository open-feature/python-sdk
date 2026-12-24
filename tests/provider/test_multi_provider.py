import pytest

from openfeature.evaluation_context import EvaluationContext
from openfeature.event import ProviderEvent, ProviderEventDetails
from openfeature.exception import ErrorCode
from openfeature.provider.in_memory_provider import InMemoryFlag, InMemoryProvider
from openfeature.provider.multi_provider import MultiProvider, NamedProvider
from openfeature.provider.no_op_provider import NoOpProvider


def in_memory(**flags):
    return InMemoryProvider(
        {
            key: InMemoryFlag(
                default_variant="on", variants={"on": value, "off": value}
            )
            for key, value in flags.items()
        }
    )


def test_first_provider_that_has_the_flag_wins():
    provider = MultiProvider(
        [in_memory(other=True), in_memory(feature=True), in_memory(feature=False)]
    )
    details = provider.resolve_boolean_details("feature", False)
    assert details.value is True
    assert details.error_code is None


def test_all_value_types_resolve():
    provider = MultiProvider([in_memory(s="hello", i=3, f=1.5, o={"a": 1})])
    assert provider.resolve_string_details("s", "").value == "hello"
    assert provider.resolve_integer_details("i", 0).value == 3
    assert provider.resolve_float_details("f", 0.0).value == 1.5
    assert provider.resolve_object_details("o", {}).value == {"a": 1}


def test_missing_flag_everywhere_returns_default_with_error():
    provider = MultiProvider([in_memory(a=True), in_memory(b=True)])
    details = provider.resolve_boolean_details("missing", True)
    assert details.value is True
    assert details.error_code == ErrorCode.FLAG_NOT_FOUND
    assert "missing" in (details.error_message or "")


def test_no_providers_returns_default():
    details = MultiProvider([]).resolve_string_details("x", "fallback")
    assert details.value == "fallback"
    assert details.error_code == ErrorCode.FLAG_NOT_FOUND


def test_provider_exception_does_not_block_later_providers():
    class ExplodingProvider(NoOpProvider):
        def resolve_boolean_details(self, flag_key, default_value, ctx=None):
            raise RuntimeError("boom")

    provider = MultiProvider(
        [
            NamedProvider("exploding", ExplodingProvider()),
            in_memory(feature=True),
        ]
    )
    assert provider.resolve_boolean_details("feature", False).value is True


def test_duplicate_provider_names_are_made_unique():
    provider = MultiProvider([in_memory(), in_memory(), in_memory()])
    names = [named.name for named in provider.providers]
    assert len(set(names)) == 3
    assert provider.get_metadata().name == "Multi-Provider"


def test_lifecycle_and_tracking_fan_out():
    calls = []

    class RecordingProvider(NoOpProvider):
        def __init__(self, label):
            self.label = label

        def initialize(self, evaluation_context):
            calls.append((self.label, "initialize"))

        def shutdown(self):
            calls.append((self.label, "shutdown"))

        def track(self, name, ctx=None, details=None):
            calls.append((self.label, "track", name))

    provider = MultiProvider([RecordingProvider("a"), RecordingProvider("b")])
    provider.initialize(EvaluationContext())
    provider.track("checkout")
    provider.shutdown()
    assert calls == [
        ("a", "initialize"),
        ("b", "initialize"),
        ("a", "track", "checkout"),
        ("b", "track", "checkout"),
        ("a", "shutdown"),
        ("b", "shutdown"),
    ]


def test_child_events_are_forwarded():
    child = in_memory(feature=True)
    provider = MultiProvider([child])
    events = []
    provider.attach(lambda _p, event, details: events.append((event, details)))
    child.emit_provider_configuration_changed(
        ProviderEventDetails(flags_changed=["feature"])
    )
    assert events[0][0] == ProviderEvent.PROVIDER_CONFIGURATION_CHANGED
    assert events[0][1].flags_changed == ["feature"]
    provider.detach()


@pytest.mark.asyncio
async def test_async_resolution():
    provider = MultiProvider([in_memory(other=1), in_memory(count=7)])
    details = await provider.resolve_integer_details_async("count", 0)
    assert details.value == 7
    missing = await provider.resolve_boolean_details_async("nope", True)
    assert missing.value is True
    assert missing.error_code == ErrorCode.FLAG_NOT_FOUND
