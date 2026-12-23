"""Architecture guardrail: core packages must remain framework-independent."""

import ast
from pathlib import Path

FORBIDDEN_ROOT_PREFIXES: tuple[str, ...] = (
    "langgraph",
    "langchain",
    "mcp",
)

CORE_PACKAGES: tuple[str, ...] = (
    "core",
    "memory",
    "governance",
    "guardrails",
    "consolidation",
    "storage",
    "providers",
    "api",
)

MEMGUARD_SRC = Path(__file__).resolve().parents[2] / "src" / "memguard"


def _is_forbidden_module(module_name: str) -> bool:
    root = module_name.split(".", maxsplit=1)[0]
    return any(
        root == prefix or root.startswith(f"{prefix}_") for prefix in FORBIDDEN_ROOT_PREFIXES
    )


def find_forbidden_imports(source: str) -> list[str]:
    """Return any forbidden framework imports found in Python source text."""
    tree = ast.parse(source)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_forbidden_module(alias.name):
                    violations.append(f"line {node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if _is_forbidden_module(node.module):
                violations.append(f"line {node.lineno}: from {node.module} import ...")
    return violations


def test_core_packages_have_no_forbidden_framework_imports() -> None:
    """Core MemGuard modules must never import langgraph, langchain*, or mcp."""
    assert MEMGUARD_SRC.is_dir(), f"Expected source dir at {MEMGUARD_SRC}"
    violations: dict[str, list[str]] = {}

    for pkg in CORE_PACKAGES:
        pkg_dir = MEMGUARD_SRC / pkg
        if not pkg_dir.exists():
            continue
        for py_file in sorted(pkg_dir.rglob("*.py")):
            found = find_forbidden_imports(py_file.read_text(encoding="utf-8"))
            if found:
                rel = py_file.relative_to(MEMGUARD_SRC).as_posix()
                violations[rel] = found

    assert not violations, f"Forbidden framework imports found in core packages: {violations}"


def test_import_boundary_checker_catches_violations() -> None:
    """Sanity check ensuring the AST detector actually catches forbidden imports."""
    sample = "\n".join(
        [
            "import langgraph",
            "import langchain_openai",
            "from mcp.server import Server",
            "from fastapi import FastAPI",
        ]
    )
    found = find_forbidden_imports(sample)
    assert len(found) == 3
    assert any("langgraph" in item for item in found)
    assert any("langchain_openai" in item for item in found)
    assert any("mcp.server" in item for item in found)
