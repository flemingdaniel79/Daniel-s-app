import ast
import json
import math
import subprocess
import sys
import tempfile
from typing import Any

from pydantic import ValidationError

from .schemas import RuleResult

MAX_SOURCE_BYTES = 16_384
MAX_PAYLOAD_BYTES = 65_536
MAX_AST_NODES = 500
MAX_RANGE = 10_000
DEFAULT_TIMEOUT_SECONDS = 2.0

_ALLOWED_FUNCTIONS = frozenset(
    {
        "abs",
        "all",
        "any",
        "bool",
        "float",
        "get",
        "int",
        "len",
        "lower",
        "max",
        "min",
        "range",
        "round",
        "sorted",
        "str",
        "sum",
        "upper",
    }
)

_ALLOWED_NODES = (
    ast.Return,
    ast.Assign,
    ast.If,
    ast.Expr,
    ast.Name,
    ast.Load,
    ast.Store,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Subscript,
    ast.Call,
    ast.IfExp,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.UnaryOp,
    ast.UAdd,
    ast.USub,
    ast.Not,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
)

_BOOTSTRAP = r"""
import builtins
import json
import resource
import sys

payload = json.loads(sys.stdin.buffer.read())
seconds = max(1, min(5, int(payload["cpu_seconds"])))
resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
resource.setrlimit(resource.RLIMIT_AS, (67108864, 67108864))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def get(value, key, default=None):
    try:
        return value[key]
    except (KeyError, IndexError, TypeError):
        return default


def lower(value):
    return str(value).lower()


def upper(value):
    return str(value).upper()


names = (
    "abs", "all", "any", "bool", "float", "int", "len", "max", "min",
    "range", "round", "sorted", "str", "sum",
)
safe_builtins = {name: getattr(builtins, name) for name in names}
safe_builtins.update({"get": get, "lower": lower, "upper": upper})
namespace = {"__builtins__": safe_builtins}

try:
    exec(compile(payload["source"], "<phaseflow-rule>", "exec"), namespace)
    result = namespace["evaluate"](payload["context"])
    output = json.dumps(result, allow_nan=False, separators=(",", ":"))
    sys.stdout.write(output)
except BaseException as error:
    sys.stdout.write(json.dumps({"__phaseflow_error__": type(error).__name__}))
    sys.exit(3)
"""


class RuleValidationError(ValueError):
    pass


class RuleExecutionError(RuntimeError):
    pass


def _validate_range(call: ast.Call) -> None:
    if not 1 <= len(call.args) <= 3:
        raise RuleValidationError(
            "range expects one to three constant integer arguments"
        )
    values: list[int] = []
    for argument in call.args:
        if (
            not isinstance(argument, ast.Constant)
            or isinstance(argument.value, bool)
            or not isinstance(argument.value, int)
        ):
            raise RuleValidationError("range arguments must be constant integers")
        if abs(argument.value) > MAX_RANGE:
            raise RuleValidationError(
                f"range arguments must be between -{MAX_RANGE} and {MAX_RANGE}"
            )
        values.append(argument.value)
    if len(values) == 3 and values[2] == 0:
        raise RuleValidationError("range step cannot be zero")


def _validate_node(node: ast.AST) -> None:
    if not isinstance(node, _ALLOWED_NODES):
        raise RuleValidationError(f"{type(node).__name__} is not allowed")
    if isinstance(node, ast.Name) and node.id.startswith("_"):
        raise RuleValidationError("Private names are not allowed")
    if isinstance(node, ast.Constant):
        if node.value is not None and not isinstance(
            node.value, str | int | float | bool
        ):
            raise RuleValidationError(
                "Only string, number, boolean, and null constants are allowed"
            )
        if isinstance(node.value, float) and not math.isfinite(node.value):
            raise RuleValidationError("Non-finite numbers are not allowed")
    if isinstance(node, ast.Assign) and (
        not node.targets
        or any(not isinstance(target, ast.Name) for target in node.targets)
    ):
        raise RuleValidationError("Assignments must target a single variable name")
    if isinstance(node, ast.Return) and node.value is None:
        raise RuleValidationError("return requires a result")
    if isinstance(node, ast.Expr) and not (
        isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    ):
        raise RuleValidationError("Only docstring expression statements are allowed")
    if isinstance(node, ast.Dict) and any(key is None for key in node.keys):
        raise RuleValidationError("Dictionary unpacking is not allowed")
    if isinstance(node, ast.Call):
        if (
            not isinstance(node.func, ast.Name)
            or node.func.id not in _ALLOWED_FUNCTIONS
        ):
            raise RuleValidationError("Only approved pure functions can be called")
        if node.keywords:
            raise RuleValidationError("Keyword arguments are not allowed")
        if node.func.id == "range":
            _validate_range(node)
    for child in ast.iter_child_nodes(node):
        _validate_node(child)


def validate_source(source: str) -> None:
    if not source or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise RuleValidationError(
            f"Rule source must be between 1 and {MAX_SOURCE_BYTES} bytes"
        )
    try:
        tree = ast.parse(source, mode="exec")
    except SyntaxError as error:
        raise RuleValidationError(f"Invalid Python syntax: {error.msg}") from error
    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise RuleValidationError(
            f"Rule cannot contain more than {MAX_AST_NODES} syntax nodes"
        )
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise RuleValidationError(
            "Rule must contain exactly one evaluate(context) function"
        )
    function = tree.body[0]
    arguments = function.args
    if (
        function.name != "evaluate"
        or function.decorator_list
        or function.returns is not None
        or len(arguments.args) != 1
        or arguments.args[0].arg != "context"
        or arguments.args[0].annotation is not None
        or arguments.vararg is not None
        or arguments.kwarg is not None
        or arguments.kwonlyargs
        or arguments.posonlyargs
        or arguments.defaults
        or arguments.kw_defaults
    ):
        raise RuleValidationError(
            "Rule must define exactly evaluate(context) without annotations or extra arguments"
        )
    for statement in function.body:
        _validate_node(statement)


def execute_rule(
    source: str,
    context: dict[str, Any],
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> RuleResult:
    validate_source(source)
    if not 0.1 <= timeout_seconds <= 5:
        raise ValueError("timeout_seconds must be between 0.1 and 5")
    try:
        payload = json.dumps(
            {
                "source": source,
                "context": context,
                "cpu_seconds": max(1, min(5, int(timeout_seconds))),
            },
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise RuleValidationError(
            "Context must contain only finite JSON values"
        ) from error
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise RuleValidationError(f"Rule input cannot exceed {MAX_PAYLOAD_BYTES} bytes")
    try:
        with tempfile.TemporaryDirectory(prefix="phaseflow-rule-") as directory:
            completed = subprocess.run(
                [sys.executable, "-I", "-S", "-c", _BOOTSTRAP],
                input=payload,
                capture_output=True,
                timeout=timeout_seconds,
                check=False,
                cwd=directory,
                env={},
                start_new_session=True,
            )
    except subprocess.TimeoutExpired as error:
        raise RuleExecutionError(
            f"Rule exceeded its {timeout_seconds:g} second limit"
        ) from error
    except OSError as error:
        raise RuleExecutionError("Rule process could not be started") from error
    if len(completed.stdout) > MAX_PAYLOAD_BYTES:
        raise RuleExecutionError("Rule result is too large")
    if completed.returncode != 0:
        error_type = "execution error"
        try:
            error_payload = json.loads(completed.stdout)
            if isinstance(error_payload, dict) and isinstance(
                error_payload.get("__phaseflow_error__"), str
            ):
                error_type = error_payload["__phaseflow_error__"]
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
        raise RuleExecutionError(f"Rule execution failed: {error_type}")
    try:
        raw_result = json.loads(completed.stdout)
        return RuleResult.model_validate(raw_result)
    except (json.JSONDecodeError, UnicodeDecodeError, ValidationError) as error:
        raise RuleExecutionError(
            "Rule must return an object with allowed, reason, patch, and next_phase fields of the expected types"
        ) from error
