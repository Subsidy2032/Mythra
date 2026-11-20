"""Reading the tracked files deployments tune (server/model_limits.toml, server/model_prices.toml): TOML checked with
a pydantic model, with errors that say where in the file the problem is. Each file's module raises its own error
class, so callers catch what they know.

    data = read_toml(path, LimitsConfigError)
    parsed = validate(_File, data, LimitsConfigError)
"""

import tomllib
from pathlib import Path

import pydantic


def read_toml(path: Path, error: type[Exception]) -> dict:
    """The file's contents, raising error (naming the file) if it isn't valid TOML."""
    try:
        return tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as problem:
        raise error(f"{path.name}: {problem}") from problem


def validate[T: pydantic.BaseModel](model: type[T], data: object, error: type[Exception], where: str = "") -> T:
    """data read as model, raising error with each problem as "where.field: message"."""
    try:
        return model.model_validate(data)
    except pydantic.ValidationError as problem:
        problems = "; ".join(
            f"{'.'.join(map(str, (where, *each['loc']) if where else each['loc']))}: {each['msg']}"
            for each in problem.errors()
        )
        raise error(problems) from problem
