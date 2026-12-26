"""Static AST safety guard enforcing the Zero-Delete Mandate (AGENTS.md Rules 1, 15, 31)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"

FORBIDDEN_QUALIFIED_CALLS = {
    ("os", "remove"),
    ("os", "unlink"),
    ("os", "rmdir"),
    ("os", "system"),
    ("shutil", "rmtree"),
}

FORBIDDEN_BARE_CALLS = {
    "eval",
    "exec",
    "remove",
    "unlink",
    "rmdir",
    "rmtree",
}

FORBIDDEN_ATTR_CALLS = {
    "unlink",
    "rmdir",
}

FORBIDDEN_FROM_IMPORTS: dict[str, set[str]] = {
    "os": {"remove", "unlink", "rmdir", "system"},
    "shutil": {"rmtree"},
}

FORBIDDEN_TEXT_PATTERNS = [
    (re.compile(r"/mir\b", re.IGNORECASE), "robocopy /MIR is forbidden"),
    (re.compile(r"/purge\b", re.IGNORECASE), "robocopy /PURGE is forbidden"),
    (re.compile(r"/mov\b", re.IGNORECASE), "robocopy /MOV is forbidden"),
    (re.compile(r"\bremove-item\b", re.IGNORECASE), "PowerShell Remove-Item is forbidden"),
    (re.compile(r"shell\s*=\s*true", re.IGNORECASE), "subprocess shell=True is forbidden"),
]


def _scan_source(source: str, filename: str) -> list[str]:
    """Scan Python source code for forbidden delete/exec calls, imports, and flags."""
    violations: list[str] = []
    tree = ast.parse(source, filename=filename)

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in FORBIDDEN_FROM_IMPORTS:
            blocked = FORBIDDEN_FROM_IMPORTS[node.module]
            for alias in node.names:
                if alias.name in blocked:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden import 'from {node.module} "
                        f"import {alias.name}'"
                    )

        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_BARE_CALLS:
                violations.append(
                    f"{filename}:{node.lineno}: forbidden call '{func.id}()'"
                )
            elif isinstance(func, ast.Attribute):
                if (
                    isinstance(func.value, ast.Name)
                    and (func.value.id, func.attr) in FORBIDDEN_QUALIFIED_CALLS
                ):
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden call '{func.value.id}.{func.attr}()'"
                    )
                elif func.attr in FORBIDDEN_ATTR_CALLS:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden method call '.{func.attr}()'"
                    )

    for pattern, reason in FORBIDDEN_TEXT_PATTERNS:
        for match in pattern.finditer(source):
            lineno = source.count("\n", 0, match.start()) + 1
            violations.append(f"{filename}:{lineno}: {reason} ('{match.group(0)}')")

    return violations


def test_app_has_no_forbidden_delete_or_exec_patterns() -> None:
    """Every Python file under app/ must pass static safety scanning."""
    assert APP_DIR.is_dir(), f"Missing app directory: {APP_DIR}"
    py_files = sorted(APP_DIR.rglob("*.py"))
    assert py_files, "Expected at least one Python file in app/"

    all_violations: list[str] = []
    for path in py_files:
        source = path.read_text(encoding="utf-8-sig")
        rel = str(path.relative_to(APP_DIR.parent))
        all_violations.extend(_scan_source(source, rel))

    assert not all_violations, "Safety violations found:\n" + "\n".join(all_violations)


def test_scanner_catches_forbidden_patterns() -> None:
    """Verify the scanner detects forbidden imports, calls, and case-insensitive flags."""
    sample = (
        "from os import remove\n"
        "from shutil import rmtree\n"
        "import os\n"
        "os.system('robocopy /MIR a b')\n"
        "p.unlink()\n"
        "eval('1+1')\n"
        "cmd = 'Remove-Item foo'\n"
        "args = {'shell=True'}\n"
    )
    found = _scan_source(sample, "sample.py")
    assert len(found) >= 8, f"Expected scanner to catch all violations, got: {found}"
