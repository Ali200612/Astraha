"""Static anti-laziness guard enforcing Zero-Stub Policy (AGENTS.md Rule 17)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"

FORBIDDEN_MARKERS = re.compile(
    r"\b(TODO|FIXME)\b|باقي الكود كما هو|rest of logic here",
    re.IGNORECASE,
)


def _is_abstract_or_protocol(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True if a function is decorated with @abstractmethod."""
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "abstractmethod":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == "abstractmethod":
            return True
    return False


def _scan_stubs(source: str, filename: str) -> list[str]:
    """Scan source for TODO/FIXME, lazy pass, Ellipsis, NotImplementedError, bare except."""
    violations: list[str] = []

    for match in FORBIDDEN_MARKERS.finditer(source):
        lineno = source.count("\n", 0, match.start()) + 1
        violations.append(f"{filename}:{lineno}: forbidden marker '{match.group(0)}'")

    tree = ast.parse(source, filename=filename)

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            violations.append(f"{filename}:{node.lineno}: bare 'except:' is forbidden")

        elif isinstance(node, ast.Raise) and node.exc is not None:
            exc = node.exc
            if isinstance(exc, ast.Name) and exc.id == "NotImplementedError":
                violations.append(
                    f"{filename}:{node.lineno}: 'raise NotImplementedError' forbidden"
                )
            elif (
                isinstance(exc, ast.Call)
                and isinstance(exc.func, ast.Name)
                and exc.func.id == "NotImplementedError"
            ):
                violations.append(
                    f"{filename}:{node.lineno}: 'raise NotImplementedError()' forbidden"
                )

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_abstract_or_protocol(node):
                continue
            body = node.body
            if (
                len(body) == 1
                and isinstance(body[0], ast.Pass)
            ):
                violations.append(
                    f"{filename}:{body[0].lineno}: lazy 'pass' body in function '{node.name}'"
                )
            elif (
                len(body) == 2
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
                and isinstance(body[1], ast.Pass)
            ):
                violations.append(
                    f"{filename}:{body[1].lineno}: lazy 'pass' body in function '{node.name}'"
                )
            elif (
                len(body) == 1
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and body[0].value.value is Ellipsis
            ):
                violations.append(
                    f"{filename}:{body[0].lineno}: Ellipsis '...' stub in function '{node.name}'"
                )

    return violations


def test_app_has_no_stubs_or_bare_except() -> None:
    """Every Python file under app/ must be free of stubs, TODOs, and bare excepts."""
    assert APP_DIR.is_dir(), f"Missing app directory: {APP_DIR}"
    py_files = sorted(APP_DIR.rglob("*.py"))
    assert py_files, "Expected at least one Python file in app/"

    all_violations: list[str] = []
    for path in py_files:
        source = path.read_text(encoding="utf-8-sig")
        rel = str(path.relative_to(APP_DIR.parent))
        all_violations.extend(_scan_stubs(source, rel))

    assert not all_violations, "Stub violations found:\n" + "\n".join(all_violations)


def test_stub_scanner_catches_violations() -> None:
    """Verify scanner detects TODO, lazy pass, Ellipsis, NotImplementedError, bare except."""
    sample = (
        "# TODO: implement this\n"
        "def f():\n"
        "    pass\n"
        "def g():\n"
        "    ...\n"
        "def h():\n"
        "    raise NotImplementedError('later')\n"
        "try:\n"
        "    x = 1\n"
        "except:\n"
        "    x = 2\n"
    )
    found = _scan_stubs(sample, "sample.py")
    assert len(found) >= 5, f"Expected stub scanner to catch all violations, got: {found}"
