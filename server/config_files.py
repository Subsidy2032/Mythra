"""Reading the tracked files deployments tune (server/model_limits.toml, server/model_prices.toml): TOML checked with
a pydantic model, with errors that say where in the file the problem is. Each file's module raises its own error
class, so callers catch what they know.

    data = read_toml(path, LimitsConfigError)
    parsed = validate(_File, data, LimitsConfigError)
"""

import sys
import tomllib
from pathlib import Path

import pydantic


def read_toml(path: Path, error: type[Exception]) -> dict:
    """The file's contents, raising error if its text can't be read as TOML, naming the file once and what's wrong:
    where the reading stopped, when that's known."""
    try:
        # Without the mark some editors on Windows start a file with, which TOML has no place for.
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as problem:
        raise error(f"{path.name}: {problem}") from problem
    except UnicodeDecodeError as problem:
        line = problem.object.count(b"\n", 0, problem.start) + 1
        raise error(f"{path.name}: The text isn't UTF-8 (at line {line})") from problem
    except ValueError as problem:
        # Any other ValueError of tomllib's is Python refusing to read a whole number that long; it doesn't say where.
        most = sys.get_int_max_str_digits()
        raise error(f"{path.name}: A whole number has more than {most:,} digits, the most that's read") from problem
    except RecursionError as problem:
        raise error(f"{path.name}: Arrays, tables or a key's parts are nested too deep to read") from problem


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
