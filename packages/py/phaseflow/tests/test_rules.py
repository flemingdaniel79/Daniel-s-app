import subprocess

import pytest
from phaseflow.rules import (
    RuleExecutionError,
    RuleValidationError,
    execute_rule,
    validate_source,
)

VALID_RULE = """def evaluate(context):
    amount = context["data"]["amount"]
    if amount < 100:
        return {"allowed": True, "reason": "auto", "patch": {"reviewed": True}, "next_phase": "approved"}
    return {"allowed": False, "reason": "manual", "patch": {}, "next_phase": None}
"""


def test_allows_a_transition_and_patches_data() -> None:
    result = execute_rule(VALID_RULE, {"data": {"amount": 50}})
    assert result.allowed is True
    assert result.reason == "auto"
    assert result.patch == {"reviewed": True}
    assert result.next_phase == "approved"


def test_denies_a_transition() -> None:
    result = execute_rule(VALID_RULE, {"data": {"amount": 150}})
    assert result.allowed is False
    assert result.reason == "manual"
    assert result.patch == {}


def test_supports_pure_helpers_and_docstrings() -> None:
    source = """def evaluate(context):
    "Evaluate a name."
    name = lower(context["name"])
    total = sum(range(4))
    return {"allowed": name == get(context, "expected") and total == 6, "reason": "checked"}
"""
    assert execute_rule(source, {"name": "ADA", "expected": "ada"}).allowed is True


@pytest.mark.parametrize(
    "source",
    [
        "def evaluate(context):\n    return {\n",
        "value = 1\n",
        "def other(context):\n    return {}\n",
        "def evaluate(context):\n    return {}\ndef extra():\n    return {}\n",
        'import os\ndef evaluate(context):\n    return {"allowed": True}\n',
        'def evaluate(context):\n    return {"allowed": context.__class__}\n',
        "def evaluate(context):\n    while True:\n        pass\n",
        "def evaluate(context):\n    for value in context:\n        pass\n",
        'def evaluate(context):\n    fn = lambda: True\n    return {"allowed": fn()}\n',
        'def evaluate(context):\n    return {"allowed": open("/etc/passwd")}\n',
        'def evaluate(context):\n    return {"allowed": len(obj=context)}\n',
        'def evaluate(context):\n    return {"allowed": sum(range(context["n"]))}\n',
        'def evaluate(context):\n    return {"allowed": sum(range(10001))}\n',
        'def evaluate(context):\n    return {"allowed": 2 ** 8}\n',
        'def evaluate(context):\n    value = {**context}\n    return {"allowed": True}\n',
        'def evaluate(context):\n    _secret = 1\n    return {"allowed": True}\n',
        'def evaluate(context):\n    left, right = (1, 2)\n    return {"allowed": True}\n',
        'def evaluate(context):\n    print(context)\n    return {"allowed": True}\n',
    ],
)
def test_rejects_unsafe_or_unsupported_python(source: str) -> None:
    with pytest.raises(RuleValidationError):
        validate_source(source)


def test_rejects_non_json_context() -> None:
    with pytest.raises(RuleValidationError, match="finite JSON"):
        execute_rule(VALID_RULE, {"data": {1, 2}})


def test_rejects_an_invalid_result_contract() -> None:
    source = 'def evaluate(context):\n    return {"reason": "missing allowed"}\n'
    with pytest.raises(RuleExecutionError, match="expected types"):
        execute_rule(source, {})


def test_rejects_extra_result_fields() -> None:
    source = 'def evaluate(context):\n    return {"allowed": True, "admin": True}\n'
    with pytest.raises(RuleExecutionError, match="expected types"):
        execute_rule(source, {})


def test_reports_rule_exceptions_without_executing_them_in_the_parent() -> None:
    source = 'def evaluate(context):\n    return {"allowed": missing_name}\n'
    with pytest.raises(RuleExecutionError, match="NameError"):
        execute_rule(source, {})


def test_enforces_the_process_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def time_out(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="python", timeout=0.1)

    monkeypatch.setattr(subprocess, "run", time_out)
    with pytest.raises(RuleExecutionError, match="exceeded"):
        execute_rule(VALID_RULE, {"data": {"amount": 1}}, timeout_seconds=0.1)


def test_rejects_oversized_source() -> None:
    with pytest.raises(RuleValidationError, match="bytes"):
        validate_source(" " * 16_385)
