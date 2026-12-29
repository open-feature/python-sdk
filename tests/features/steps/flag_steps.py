import json

from behave import given, when


def _parse_fallback(flag_type: str, raw_value: str):
    kind = flag_type.lower()
    if kind == "boolean":
        return raw_value.lower() == "true"
    if kind == "integer":
        return int(raw_value)
    if kind == "float":
        return float(raw_value)
    if kind == "object":
        return json.loads(raw_value.replace('\\"', '"'))
    return raw_value


@given(
    'a {flag_type}-flag with key "{flag_key}" and a fallback value "{default_value}"'
)
def step_impl_flag(context, flag_type: str, flag_key: str, default_value: str):
    context.flag = (flag_type, flag_key, _parse_fallback(flag_type, default_value))


@when("the flag was evaluated with details")
def step_impl_evaluation(context):
    client = context.client
    flag_type, key, default_value = context.flag
    eval_ctx = getattr(context, "eval_context", None)
    eval_opts = getattr(context, "eval_options", None)
    kind = flag_type.lower()
    if kind == "string":
        context.evaluation = client.get_string_details(
            key, default_value, eval_ctx, eval_opts
        )
    elif kind == "boolean":
        context.evaluation = client.get_boolean_details(
            key, default_value, eval_ctx, eval_opts
        )
    elif kind == "object":
        context.evaluation = client.get_object_details(
            key, default_value, eval_ctx, eval_opts
        )
    elif kind == "float":
        context.evaluation = client.get_float_details(
            key, default_value, eval_ctx, eval_opts
        )
    elif kind == "integer":
        context.evaluation = client.get_integer_details(
            key, default_value, eval_ctx, eval_opts
        )
    else:
        raise ValueError(f"Unsupported flag type: {flag_type}")
