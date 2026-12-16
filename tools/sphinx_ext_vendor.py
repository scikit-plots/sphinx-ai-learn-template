#!/usr/bin/env python3
# tools/sphinx_ext_vendor.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
Vendor a dependency-closed, hash-locked subset of the scikit-plots Sphinx stack.

The scikit-plots Sphinx extensions live in one package tree,
``scikitplot/_externals/_sphinx_ext``. A documentation site rarely needs all of
it: ``_sphinx_ai_learn`` needs four siblings, not the 13 MB AI-assistant tier.
This tool copies exactly the members a site needs into ``vendor/_sphinx_ext``
and records what it copied in a lock file, so the site builds with nothing
but Sphinx and a theme installed.

Subcommands
-----------
``scan``
    Static import graph of an upstream stack (no upstream code is executed).
``plan``
    The closure the configuration selects, as files and requirements.
``sync``
    Make the vendored tree equal to the plan, then write the lock.
``check``
    Verify the vendored tree against the lock (CI drift gate).
``fetch``
    Sparse-checkout the upstream stack at a ref into a local cache.

Notes
-----
**User notes.** The vendored tree is owned by this tool: never edit files under
``vendor/_sphinx_ext`` by hand, because ``check`` will fail on any byte that
differs from the lock. Change *what* is vendored in ``[tool.sphinx-ext-vendor]``
of ``pyproject.toml`` and run ``sync``. Typical commands::

    python tools/sphinx_ext_vendor.py check
    python tools/sphinx_ext_vendor.py sync --source ../scikit-plots
    python tools/sphinx_ext_vendor.py sync              # fetches the locked commit
    python tools/sphinx_ext_vendor.py sync --upgrade    # re-resolves `ref` (e.g. main)

**Developer notes.** The closure is computed deductively from the AST:

- relative imports (``from .._search_variant import x``) and absolute imports
  of a hard-coded ``_sphinx_ext`` root resolve to *units* (child packages or
  top-level modules of the stack);
- ``setup_extension(...)`` / ``import_module(...)`` calls whose argument is a
  string literal, or ``<name> + "._member"``, resolve to units or to external
  Sphinx extensions such as ``sphinx_design``;
- an edge nested under ``if``/``else`` or ``try``/``except ImportError`` is
  *conditional*. Every conditional edge must be declared in ``optional``
  (vendor it) or ``exclude-conditional`` (acknowledge it is absent); an
  undeclared one fails ``plan``. This turns a new optional dependency upstream
  into an explicit decision instead of a silent runtime ``ImportError``.

Over-inclusion is the only possible static error (a ``name + "._x"`` that is
not really the stack root still names an existing unit), and it is safe. The
empirical check is the docs build and the conformance tests.

Determinism: output is a pure function of (source bytes, configuration). The
lock holds no timestamps; files are written only when their bytes change, with
a temporary file plus :func:`os.replace`, and modes are normalised to 0o644.
Re-running ``sync`` with unchanged inputs writes nothing.

Examples
--------
>>> sorted(DEFAULT_EXCLUDED_DIRS)[:2]
['.mypy_cache', '.pytest_cache']
>>> _tree_digest({"a.py": "sha256:" + "0" * 64}).startswith("sha256:")
True
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath

__all__ = [
    "LOCK_SCHEMA",
    "TOOL_VERSION",
    "Config",
    "Edge",
    "External",
    "Plan",
    "ScanResult",
    "VendorError",
    "build_lock",
    "check_tree",
    "fetch_upstream",
    "load_config",
    "main",
    "plan_closure",
    "scan_stack",
    "sync_tree",
]

#: Version of this tool; bump when lock semantics or the scan grammar change.
TOOL_VERSION = "1.0.0"
#: Schema identifier written into, and required from, every lock file.
LOCK_SCHEMA = "sphinx-ext-vendor.lock.v1"
#: Name of the stack package directory, and of its standalone import root.
STACK_PACKAGE = "_sphinx_ext"
#: Unit name of the stack's own ``__init__.py`` (always vendored).
ROOT_UNIT = "__init__"

#: Directory names never vendored (``tests`` is opt-in via include-tests).
DEFAULT_EXCLUDED_DIRS = frozenset(
    {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules"}
)
#: File names never vendored. ``conftest.py`` at the stack root imports the
#: outer ``scikitplot.logging`` package, which a standalone copy does not have.
DEFAULT_EXCLUDED_FILES = frozenset({"meson.build", ".DS_Store", "Thumbs.db"})
#: File suffixes never vendored (byte-code is a cache, not source).
DEFAULT_EXCLUDED_SUFFIXES = frozenset({".pyc", ".pyo"})
#: Upper bounds that fail closed instead of copying something unexpected.
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
#: A full 40-hex commit id, the only immutable git reference.
_SHA_RE = re.compile(r"[0-9a-f]{40}")
#: Identifier shape accepted for unit names in configuration.
_UNIT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: Guards that are never true at run time; their imports are ignored.
_TYPE_CHECKING_GUARDS = frozenset({"TYPE_CHECKING", "typing.TYPE_CHECKING"})
#: Exceptions whose handlers make an import optional.
_IMPORT_ERRORS = frozenset({"ImportError", "ModuleNotFoundError"})

#: Exit codes shared by every subcommand.
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DRIFT = 2


class VendorError(Exception):
    """A configuration, source or tree problem with an actionable message."""


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Edge:
    """
    One dependency of a stack unit on another stack unit.

    Parameters
    ----------
    source : str
        Unit that contains the import (``"_sphinx_ai_learn"``).
    target : str
        Unit that is imported (``"_search_variant"``).
    file : str
        POSIX path of the importing file, relative to the stack root.
    line : int
        1-based line number of the import.
    kind : {"import", "setup_extension", "import_module"}
        Syntactic form of the dependency.
    guard : str or None
        ``None`` when unconditional; otherwise the enclosing conditions,
        rendered with :func:`ast.unparse` and joined with ``" and "``.
    """

    source: str
    target: str
    file: str
    line: int
    kind: str
    guard: str | None = None

    @property
    def conditional(self) -> bool:
        """Return whether the edge only exists under a run-time condition."""
        return self.guard is not None


@dataclasses.dataclass(frozen=True)
class External:
    """
    One dependency of a stack unit on code outside the stack.

    Parameters
    ----------
    source : str
        Unit that contains the import.
    name : str
        Top-level import name (``"sphinx_design"``, ``"yaml"``).
    file : str
        POSIX path of the importing file, relative to the stack root.
    line : int
        1-based line number.
    kind : {"import", "setup_extension", "import_module"}
        Syntactic form; ``setup_extension`` marks a Sphinx extension.
    guard : str or None
        Enclosing run-time condition, as for :class:`Edge`.
    lazy : bool
        Whether the import sits inside a function body.
    """

    source: str
    name: str
    file: str
    line: int
    kind: str
    guard: str | None = None
    lazy: bool = False


@dataclasses.dataclass(frozen=True)
class Notice:
    """
    A finding that is neither an edge nor an external dependency.

    Parameters
    ----------
    source : str
        Unit that contains the construct.
    file : str
        POSIX path relative to the stack root.
    line : int
        1-based line number.
    code : str
        Stable machine-readable code (``"escapes-stack"``, ``"hardcoded-root"``,
        ``"dynamic-target"``, ``"outer-package"``).
    detail : str
        Human-readable explanation.
    """

    source: str
    file: str
    line: int
    code: str
    detail: str


@dataclasses.dataclass(frozen=True)
class Unit:
    """
    A vendorable part of the stack: the root, a top-level module or a package.

    Parameters
    ----------
    name : str
        ``"__init__"`` for the root, a module stem, or a package name.
    kind : {"root", "module", "package"}
        What the unit is on disk.
    files : tuple of str
        Every vendorable file of the unit (POSIX, relative to the stack root),
        sorted. Test files are included only when the scan includes tests.
    """

    name: str
    kind: str
    files: tuple[str, ...]


@dataclasses.dataclass
class ScanResult:
    """
    Static import graph of one upstream stack.

    Parameters
    ----------
    root : pathlib.Path
        The scanned ``_sphinx_ext`` directory.
    units : dict of str to Unit
        Every unit found, by name.
    edges : list of Edge
        Unit-to-unit dependencies (self-edges removed).
    externals : list of External
        Dependencies outside the stack and the standard library.
    notices : list of Notice
        Constructs that need attention but are not dependencies.
    """

    root: Path
    units: dict[str, Unit]
    edges: list[Edge]
    externals: list[External]
    notices: list[Notice]


@dataclasses.dataclass(frozen=True)
class Config:
    """
    Validated ``[tool.sphinx-ext-vendor]`` configuration.

    Parameters
    ----------
    project_root : pathlib.Path
        Directory that holds the configuration file.
    upstream : str
        Git URL of the upstream repository (``https://`` or a local path).
    ref : str
        Requested git reference: a 40-hex commit, a tag or a branch.
    subdir : str
        POSIX path of the stack inside the upstream repository.
    dest : pathlib.Path
        Absolute path of the vendored ``_sphinx_ext`` directory.
    lock : pathlib.Path
        Absolute path of the lock file.
    entry : tuple of str
        Units the site uses directly; their closure is vendored.
    optional : tuple of str
        Conditional units to vendor as well.
    exclude_conditional : tuple of str
        Conditional units acknowledged as absent.
    include_tests : bool
        Whether ``tests`` directories of vendored units are copied.
    cache : pathlib.Path
        Directory for ``fetch`` checkouts.
    """

    project_root: Path
    upstream: str
    ref: str
    subdir: str
    dest: Path
    lock: Path
    entry: tuple[str, ...]
    optional: tuple[str, ...]
    exclude_conditional: tuple[str, ...]
    include_tests: bool
    cache: Path

    def profile(self) -> dict[str, object]:
        """
        Return the part of the configuration that determines the closure.

        Returns
        -------
        dict
            JSON-serialisable, order-normalised profile recorded in the lock.
        """
        return {
            "entry": sorted(self.entry),
            "exclude_conditional": sorted(self.exclude_conditional),
            "include_tests": self.include_tests,
            "optional": sorted(self.optional),
            "subdir": self.subdir,
        }


@dataclasses.dataclass
class Plan:
    """
    The vendoring decision for one configuration and one source.

    Parameters
    ----------
    units : list of str
        Vendored units, sorted.
    files : dict of str to bytes
        Vendored files (POSIX path relative to the stack root) and contents.
    excluded_conditional : list of Edge
        Conditional edges whose target is acknowledged as absent.
    externals : list of External
        External dependencies of the vendored units.
    notices : list of Notice
        Notices raised inside the vendored units.
    """

    units: list[str]
    files: dict[str, bytes]
    excluded_conditional: list[Edge]
    externals: list[External]
    notices: list[Notice]


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def _load_toml(path: Path) -> dict:
    """
    Parse a TOML file with the standard library, or ``tomli`` on Python 3.10.

    Parameters
    ----------
    path : pathlib.Path
        File to parse.

    Returns
    -------
    dict
        Parsed document.

    Raises
    ------
    VendorError
        If no TOML parser is available or the file is invalid.
    """
    try:
        import tomllib  # noqa: PLC0415 -- Python >= 3.11
    except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.10
        try:
            import tomli as tomllib  # noqa: PLC0415
        except ModuleNotFoundError as exc:
            raise VendorError(
                "Python < 3.11 needs the 'tomli' package to read pyproject.toml: "
                "pip install 'tomli>=1.1'"
            ) from exc
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise VendorError(f"cannot read {path}: {exc}") from exc


def _str_list(table: Mapping, key: str, default: Sequence[str]) -> tuple[str, ...]:
    """Return a validated tuple of unit names from a config table."""
    value = table.get(key, list(default))
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise VendorError(f"[tool.sphinx-ext-vendor] {key} must be a list of strings")
    bad = [v for v in value if not _UNIT_RE.fullmatch(v)]
    if bad:
        raise VendorError(f"[tool.sphinx-ext-vendor] {key} has invalid unit names: {bad}")
    if len(set(value)) != len(value):
        raise VendorError(f"[tool.sphinx-ext-vendor] {key} has duplicate entries")
    return tuple(value)


def _safe_relative(value: str, key: str) -> str:
    """Validate a POSIX relative path from configuration and return it."""
    if not isinstance(value, str) or not value.strip():
        raise VendorError(f"[tool.sphinx-ext-vendor] {key} must be a non-empty string")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value:
        raise VendorError(
            f"[tool.sphinx-ext-vendor] {key} must be a relative POSIX path inside "
            f"the project, got {value!r}"
        )
    return str(path)


def load_config(pyproject: Path) -> Config:
    """
    Load and validate the vendoring configuration from ``pyproject.toml``.

    Parameters
    ----------
    pyproject : pathlib.Path
        Path of the ``pyproject.toml`` that holds ``[tool.sphinx-ext-vendor]``.

    Returns
    -------
    Config
        The validated configuration with absolute paths.

    Raises
    ------
    VendorError
        If the table is missing, has unknown keys, or has invalid values.

    Notes
    -----
    Unknown keys fail instead of being ignored, so a typo such as
    ``exclude_conditional`` (underscore) cannot silently drop a decision.
    """
    data = _load_toml(pyproject)
    table = data.get("tool", {}).get("sphinx-ext-vendor")
    if not isinstance(table, dict):
        raise VendorError(f"{pyproject} has no [tool.sphinx-ext-vendor] table")
    known = {
        "upstream",
        "ref",
        "subdir",
        "dest",
        "lock",
        "entry",
        "optional",
        "exclude-conditional",
        "include-tests",
        "cache",
    }
    unknown = sorted(set(table) - known)
    if unknown:
        raise VendorError(f"[tool.sphinx-ext-vendor] has unknown keys: {unknown}")
    root = pyproject.resolve().parent
    upstream = table.get("upstream", "https://github.com/scikit-plots/scikit-plots.git")
    ref = table.get("ref", "main")
    if not isinstance(upstream, str) or not upstream.strip():
        raise VendorError("[tool.sphinx-ext-vendor] upstream must be a non-empty string")
    if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._/@-]{1,200}", ref):
        raise VendorError("[tool.sphinx-ext-vendor] ref must be a git ref name or commit")
    include_tests = table.get("include-tests", False)
    if not isinstance(include_tests, bool):
        raise VendorError("[tool.sphinx-ext-vendor] include-tests must be true or false")
    entry = _str_list(table, "entry", ())
    if not entry:
        raise VendorError("[tool.sphinx-ext-vendor] entry must name at least one unit")
    optional = _str_list(table, "optional", ())
    excluded = _str_list(table, "exclude-conditional", ())
    overlap = sorted(set(optional) & set(excluded))
    if overlap:
        raise VendorError(
            f"[tool.sphinx-ext-vendor] units are both optional and excluded: {overlap}"
        )
    dest = root / _safe_relative(table.get("dest", "vendor/_sphinx_ext"), "dest")
    if dest.name != STACK_PACKAGE:
        raise VendorError(
            f"[tool.sphinx-ext-vendor] dest must end with '{STACK_PACKAGE}' so the "
            "vendored package imports under its standalone root name"
        )
    return Config(
        project_root=root,
        upstream=upstream.strip(),
        ref=ref,
        subdir=_safe_relative(table.get("subdir", "scikitplot/_externals/_sphinx_ext"), "subdir"),
        dest=dest,
        lock=root / _safe_relative(table.get("lock", "sphinx-ext.lock.json"), "lock"),
        entry=entry,
        optional=optional,
        exclude_conditional=excluded,
        include_tests=include_tests,
        cache=root / _safe_relative(table.get("cache", ".cache/sphinx-ext-vendor"), "cache"),
    )


# ---------------------------------------------------------------------------
# Static scan
# ---------------------------------------------------------------------------


def _is_excluded(name: str, *, is_dir: bool, include_tests: bool) -> bool:
    """Return whether a directory or file name is outside the vendored set."""
    if is_dir:
        return name in DEFAULT_EXCLUDED_DIRS or (name == "tests" and not include_tests)
    return name in DEFAULT_EXCLUDED_FILES or Path(name).suffix in DEFAULT_EXCLUDED_SUFFIXES


def _walk_files(directory: Path, root: Path, *, include_tests: bool) -> Iterator[str]:
    """
    Yield vendorable regular files below ``directory`` as POSIX paths.

    Raises
    ------
    VendorError
        On a symbolic link or a non-regular file: neither is vendored silently.
    """
    for current, dirnames, filenames in os.walk(directory, followlinks=False):
        here = Path(current)
        kept = []
        for name in sorted(dirnames):
            path = here / name
            if path.is_symlink():
                raise VendorError(f"symbolic link in upstream stack: {path}")
            if not _is_excluded(name, is_dir=True, include_tests=include_tests):
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = here / name
            if _is_excluded(name, is_dir=False, include_tests=include_tests):
                continue
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                raise VendorError(f"not a regular file in upstream stack: {path}")
            yield path.relative_to(root).as_posix()


def discover_units(root: Path, *, include_tests: bool = False) -> dict[str, Unit]:
    """
    Find the root, top-level modules and child packages of a stack.

    Parameters
    ----------
    root : pathlib.Path
        The ``_sphinx_ext`` directory (it must contain ``__init__.py``).
    include_tests : bool, default=False
        Include ``tests`` directories inside packages.

    Returns
    -------
    dict of str to Unit
        Units by name; ``"__init__"`` is the root unit.

    Raises
    ------
    VendorError
        If ``root`` is not a package directory or contains a symbolic link.
    """
    if not (root / "__init__.py").is_file():
        raise VendorError(f"{root} is not a Python package (no __init__.py)")
    units = {ROOT_UNIT: Unit(ROOT_UNIT, "root", ("__init__.py",))}
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink():
            raise VendorError(f"symbolic link in upstream stack: {entry}")
        if entry.is_file() and entry.suffix == ".py":
            if entry.name in {"__init__.py", "conftest.py"}:
                continue
            units[entry.stem] = Unit(entry.stem, "module", (entry.name,))
        elif entry.is_dir() and (entry / "__init__.py").is_file():
            if _is_excluded(entry.name, is_dir=True, include_tests=False):
                continue
            files = tuple(sorted(_walk_files(entry, root, include_tests=include_tests)))
            units[entry.name] = Unit(entry.name, "package", files)
    return units


def _guard_text(test: ast.expr, negate: bool) -> str:
    """Render one ``if`` condition, negated for the ``else`` branch."""
    text = ast.unparse(test)
    return f"not ({text})" if negate else text


def _handler_names(handler: ast.ExceptHandler) -> set[str]:
    """Return the exception names an ``except`` clause catches."""
    if handler.type is None:
        return {"BaseException"}
    nodes = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return {ast.unparse(node).rsplit(".", 1)[-1] for node in nodes}


class _Visitor(ast.NodeVisitor):
    """Collect imports, guards and laziness for one module of the stack."""

    def __init__(
        self,
        *,
        unit: str,
        rel: str,
        package: tuple[str, ...],
        units: Mapping[str, Unit],
        local_names: frozenset[str] = frozenset(),
    ):
        self.unit = unit
        self.rel = rel
        self.package = package
        self.units = units
        # Top-level names a unit can import absolutely because one of its own
        # directories is put on ``sys.path`` (e.g. a bundled web application).
        self.local_names = local_names
        self.guards: list[str] = []
        self.depth = 0  # function nesting depth
        self.skip = 0  # inside ``if TYPE_CHECKING``
        self.edges: list[Edge] = []
        self.externals: list[External] = []
        self.notices: list[Notice] = []

    # -- structure ---------------------------------------------------------
    def _guard(self) -> str | None:
        return " and ".join(self.guards) if self.guards else None

    def visit_If(self, node: ast.If) -> None:
        text = ast.unparse(node.test)
        if text in _TYPE_CHECKING_GUARDS:
            self.skip += 1
            for child in node.body:
                self.visit(child)
            self.skip -= 1
            for child in node.orelse:
                self.visit(child)
            return
        self.guards.append(_guard_text(node.test, negate=False))
        for child in node.body:
            self.visit(child)
        self.guards.pop()
        if node.orelse:
            self.guards.append(_guard_text(node.test, negate=True))
            for child in node.orelse:
                self.visit(child)
            self.guards.pop()
        self.visit(node.test)

    def visit_Try(self, node: ast.Try) -> None:
        optional = any(_handler_names(h) & _IMPORT_ERRORS for h in node.handlers)
        if optional:
            self.guards.append("try/except ImportError")
        for child in node.body:
            self.visit(child)
        if optional:
            self.guards.pop()
        for child in [*node.handlers, *node.orelse, *node.finalbody]:
            self.visit(child)

    visit_TryStar = visit_Try

    def _function(self, node: ast.AST) -> None:
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function
    visit_Lambda = _function

    # -- recording ---------------------------------------------------------
    def _record_unit(self, target: str, line: int, kind: str) -> None:
        if target != self.unit:
            self.edges.append(Edge(self.unit, target, self.rel, line, kind, self._guard()))

    def _record_external(self, name: str, line: int, kind: str) -> None:
        if name in sys.stdlib_module_names or name == "__future__":
            return
        if name in self.local_names:
            self._notice(
                line, "unit-local-import", f"absolute import of {name!r} found inside this unit"
            )
            return
        self.externals.append(
            External(self.unit, name, self.rel, line, kind, self._guard(), self.depth > 0)
        )

    def _notice(self, line: int, code: str, detail: str) -> None:
        self.notices.append(Notice(self.unit, self.rel, line, code, detail))

    def _resolve_absolute(self, dotted: str, line: int, kind: str) -> None:
        parts = dotted.split(".")
        if parts[0] == STACK_PACKAGE and len(parts) > 1:
            self._notice(line, "hardcoded-root", f"absolute import of {dotted!r}")
            if parts[1] in self.units:
                self._record_unit(parts[1], line, kind)
            return
        if parts[0] == "scikitplot":
            self._notice(line, "outer-package", f"import of {dotted!r} outside the stack")
            return
        self._record_external(parts[0], line, kind)

    # -- imports -----------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        if not self.skip:
            for alias in node.names:
                self._resolve_absolute(alias.name, node.lineno, "import")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if self.skip:
            return
        if node.level == 0:
            self._resolve_absolute(node.module or "", node.lineno, "import")
            return
        up = node.level - 1
        if up > len(self.package):
            self._notice(
                node.lineno,
                "escapes-stack",
                f"relative import of level {node.level} leaves the stack root",
            )
            return
        base = list(self.package[: len(self.package) - up])
        target = base + (node.module.split(".") if node.module else [])
        if target:
            if target[0] in self.units:
                self._record_unit(target[0], node.lineno, "import")
            else:
                self._notice(node.lineno, "unknown-unit", f"no stack unit {target[0]!r}")
            return
        # ``from .. import name`` at the stack root: each name may be a unit.
        for alias in node.names:
            if alias.name in self.units:
                self._record_unit(alias.name, node.lineno, "import")
            else:
                self._record_unit(ROOT_UNIT, node.lineno, "import")

    # -- dynamic loading ---------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        if not self.skip and name in {"setup_extension", "import_module"} and node.args:
            self._dynamic(node.args[0], node.lineno, name)
        self.generic_visit(node)

    def _dynamic(self, arg: ast.expr, line: int, kind: str) -> None:
        literal = _string_literal(arg)
        if literal is not None:
            if literal.startswith("."):
                return  # package-relative; stays inside its own unit
            self._resolve_absolute(literal, line, kind)
            return
        if (
            isinstance(arg, ast.BinOp)
            and isinstance(arg.op, ast.Add)
            and (suffix := _string_literal(arg.right)) is not None
            and suffix.startswith(".")
        ):
            member = suffix[1:].split(".", 1)[0]
            if member in self.units:
                self._record_unit(member, line, kind)
                return
        if kind == "setup_extension" and isinstance(arg, ast.Name):
            return  # a ``def setup_extension(self, name)`` forwarding helper
        self._notice(line, "dynamic-target", f"unresolved {kind}({ast.unparse(arg)})")


def _string_literal(node: ast.expr) -> str | None:
    """Return the value of a string constant or a ``+`` chain of them."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _string_literal(node.left), _string_literal(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _module_package(rel: str) -> tuple[str, ...]:
    """Return the package path, relative to the stack root, of a module."""
    parts = PurePosixPath(rel).parts
    return tuple(parts[:-1])


def _unit_local_names(unit: Unit) -> frozenset[str]:
    """
    Return module and directory names that exist below a package unit.

    Parameters
    ----------
    unit : Unit
        A scanned unit.

    Returns
    -------
    frozenset of str
        For a package, the stems of its ``.py`` files and the names of its
        sub-directories (excluding the unit's own name); empty otherwise.

    Notes
    -----
    An absolute ``import _utils`` inside a unit that contains ``_utils/`` is
    a ``sys.path``-based import of the unit's own code (a bundled service),
    not a third-party requirement. Reporting it as one would be wrong.
    """
    if unit.kind != "package":
        return frozenset()
    names: set[str] = set()
    for rel in unit.files:
        parts = PurePosixPath(rel).parts[1:]  # drop the unit directory itself
        names.update(parts[:-1])
        if parts and parts[-1].endswith(".py"):
            names.add(parts[-1][:-3])
    names.discard("__init__")
    return frozenset(names)


def scan_stack(root: Path, *, include_tests: bool = False) -> ScanResult:
    """
    Build the static import graph of a stack without executing it.

    Parameters
    ----------
    root : pathlib.Path
        The upstream ``_sphinx_ext`` directory.
    include_tests : bool, default=False
        Also scan test modules (their imports may need more units).

    Returns
    -------
    ScanResult
        Units, edges, external dependencies and notices.

    Raises
    ------
    VendorError
        If a module cannot be read or parsed.
    """
    root = root.resolve()
    units = discover_units(root, include_tests=include_tests)
    edges: list[Edge] = []
    externals: list[External] = []
    notices: list[Notice] = []
    for unit in units.values():
        local_names = _unit_local_names(unit)
        for rel in unit.files:
            if not rel.endswith(".py"):
                continue
            path = root / rel
            try:
                tree = ast.parse(path.read_bytes(), filename=str(path))
            except (OSError, SyntaxError, ValueError) as exc:
                raise VendorError(f"cannot parse {path}: {exc}") from exc
            visitor = _Visitor(
                unit=unit.name,
                rel=rel,
                package=_module_package(rel),
                units=units,
                local_names=local_names,
            )
            visitor.visit(tree)
            edges.extend(visitor.edges)
            externals.extend(visitor.externals)
            notices.extend(visitor.notices)
    return ScanResult(root, units, edges, externals, notices)


# ---------------------------------------------------------------------------
# Closure planning
# ---------------------------------------------------------------------------


def plan_closure(scan: ScanResult, config: Config) -> Plan:
    """
    Compute the vendored closure for a configuration.

    Parameters
    ----------
    scan : ScanResult
        Static graph of the source stack (scanned with ``config.include_tests``).
    config : Config
        Entry, optional and excluded units.

    Returns
    -------
    Plan
        Units, file contents and the dependency report.

    Raises
    ------
    VendorError
        If a configured unit does not exist, a conditional edge is undeclared,
        an unconditional edge targets an excluded unit, or size limits are hit.
    """
    missing = sorted(name for name in (*config.entry, *config.optional) if name not in scan.units)
    if missing:
        raise VendorError(
            f"configured units do not exist upstream: {missing}; "
            f"available: {sorted(set(scan.units) - {ROOT_UNIT})}"
        )
    # An exclusion naming an absent unit is harmless (and normal when the source
    # is itself a vendored subset); a typo cannot hide a real conditional edge,
    # because that edge would then be undeclared and fail below.
    stale = [
        Notice("config", "pyproject.toml", 0, "absent-exclusion", f"{name!r} is not in this source")
        for name in sorted(config.exclude_conditional)
        if name not in scan.units
    ]
    selected, excluded_edges = _traverse(scan, config)
    files = _read_files(scan, selected)
    externals = sorted(
        (x for x in scan.externals if x.source in selected),
        key=lambda x: (x.name, x.file, x.line),
    )
    notices = stale + sorted(
        (n for n in scan.notices if n.source in selected),
        key=lambda n: (n.file, n.line, n.code),
    )
    excluded_edges.sort(key=lambda e: (e.target, e.file, e.line))
    return Plan(sorted(selected), files, excluded_edges, externals, notices)


def _traverse(scan: ScanResult, config: Config) -> tuple[set[str], list[Edge]]:
    """
    Walk unit edges from the entry and optional units.

    Parameters
    ----------
    scan : ScanResult
        Static graph of the source stack.
    config : Config
        Entry, optional and excluded units.

    Returns
    -------
    tuple of (set of str, list of Edge)
        Selected units, and conditional edges whose target is excluded.

    Raises
    ------
    VendorError
        On an unconditional edge to an excluded unit, or on a conditional edge
        whose target is neither declared nor vendored for another reason.
    """
    by_source: dict[str, list[Edge]] = {}
    for edge in scan.edges:
        by_source.setdefault(edge.source, []).append(edge)
    selected = {ROOT_UNIT, *config.entry, *config.optional}
    queue = sorted(selected)
    excluded_edges: list[Edge] = []
    undeclared: list[Edge] = []
    while queue:
        for edge in by_source.get(queue.pop(), ()):
            if edge.target in selected:
                continue
            if edge.conditional and edge.target in config.exclude_conditional:
                excluded_edges.append(edge)
            elif edge.conditional and edge.target not in config.optional:
                undeclared.append(edge)
            elif not edge.conditional and edge.target in config.exclude_conditional:
                raise VendorError(
                    f"{edge.file}:{edge.line} needs {edge.target!r} unconditionally, "
                    "but it is listed in exclude-conditional; remove it from that list"
                )
            else:
                selected.add(edge.target)
                queue.append(edge.target)
    # A conditional edge is satisfied when its target is vendored anyway.
    undeclared = [e for e in undeclared if e.target not in selected]
    if undeclared:
        lines = "\n".join(
            f"  {e.file}:{e.line}: {e.source} -> {e.target} when {e.guard}" for e in undeclared
        )
        raise VendorError(
            "undeclared conditional dependencies; add each target to `optional` "
            "(vendor it) or `exclude-conditional` (accept its absence):\n" + lines
        )
    return selected, excluded_edges


def _read_files(scan: ScanResult, selected: Iterable[str]) -> dict[str, bytes]:
    """
    Read every file of the selected units within the size limits.

    Raises
    ------
    VendorError
        If one file exceeds :data:`MAX_FILE_BYTES` or the total exceeds
        :data:`MAX_TOTAL_BYTES`.
    """
    files: dict[str, bytes] = {}
    total = 0
    for name in sorted(selected):
        for rel in scan.units[name].files:
            path = scan.root / rel
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                raise VendorError(f"{rel} is {size} bytes; the per-file limit is {MAX_FILE_BYTES}")
            files[rel] = path.read_bytes()
            total += len(files[rel])
    if total > MAX_TOTAL_BYTES:
        raise VendorError(f"closure is {total} bytes; the limit is {MAX_TOTAL_BYTES}")
    return files


# ---------------------------------------------------------------------------
# Lock
# ---------------------------------------------------------------------------


def _sha256(data: bytes) -> str:
    """Return the ``sha256:<hex>`` digest of ``data``."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _tree_digest(files: Mapping[str, str]) -> str:
    """
    Return one digest for a ``{path: digest}`` mapping, independent of order.

    Parameters
    ----------
    files : mapping of str to str
        File digests by POSIX path.

    Returns
    -------
    str
        ``sha256:<hex>`` over ``path NUL digest LF`` lines in sorted order.
    """
    lines = "".join(f"{path}\0{files[path]}\n" for path in sorted(files))
    return _sha256(lines.encode("utf-8"))


def _requirements(plan: Plan) -> dict[str, object]:
    """
    Summarise external dependencies of the vendored units.

    Parameters
    ----------
    plan : Plan
        The computed closure.

    Returns
    -------
    dict
        ``imports`` (unconditional import names), ``conditional_imports``,
        ``sphinx_extensions`` (loaded with ``setup_extension``) and
        ``import_sites`` (name -> sorted ``file`` list, so an over-approximation
        such as an import used only by an unused module is visible).

    Notes
    -----
    The report is at *unit* granularity: a whole package is vendored, so an
    import in one of its modules is listed even if the site never imports that
    module. The docs build in a clean environment is the empirical check.
    """
    unconditional = sorted({x.name for x in plan.externals if x.guard is None})
    conditional = sorted(
        {x.name for x in plan.externals if x.guard is not None} - set(unconditional)
    )
    extensions = sorted({x.name for x in plan.externals if x.kind == "setup_extension"})
    sites: dict[str, set[str]] = {}
    for item in plan.externals:
        sites.setdefault(item.name, set()).add(item.file)
    return {
        "conditional_imports": conditional,
        "import_sites": {name: sorted(files) for name, files in sorted(sites.items())},
        "imports": unconditional,
        "sphinx_extensions": extensions,
    }


def build_lock(plan: Plan, config: Config, source: Mapping[str, object]) -> dict[str, object]:
    """
    Build the lock document for a plan.

    Parameters
    ----------
    plan : Plan
        The computed closure.
    config : Config
        Configuration whose profile is recorded.
    source : mapping
        Provenance: ``repository``, ``ref``, ``commit`` (40-hex or ``None``)
        and ``subdir``.

    Returns
    -------
    dict
        JSON-serialisable lock; contains no timestamps.
    """
    digests = {rel: _sha256(data) for rel, data in sorted(plan.files.items())}
    return {
        "closure": {
            "excluded_conditional": [
                {"file": e.file, "from": e.source, "guard": e.guard, "line": e.line, "to": e.target}
                for e in plan.excluded_conditional
            ],
            "notices": [
                {"code": n.code, "detail": n.detail, "file": n.file, "line": n.line}
                for n in plan.notices
            ],
            "units": plan.units,
        },
        "files": digests,
        "profile": config.profile(),
        "requirements": _requirements(plan),
        "schema": LOCK_SCHEMA,
        "source": dict(source),
        "tool_version": TOOL_VERSION,
        "tree_digest": _tree_digest(digests),
    }


def dump_json(document: object) -> bytes:
    """
    Serialise JSON deterministically.

    Parameters
    ----------
    document : object
        JSON-serialisable value.

    Returns
    -------
    bytes
        UTF-8, sorted keys, two-space indent, trailing newline.
    """
    return (json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def read_lock(path: Path) -> dict | None:
    """
    Read a lock file, or return ``None`` if it does not exist.

    Raises
    ------
    VendorError
        If the file exists but is not a lock of the supported schema.
    """
    if not path.exists():
        return None
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VendorError(f"cannot read lock {path}: {exc}") from exc
    if not isinstance(lock, dict) or lock.get("schema") != LOCK_SCHEMA:
        raise VendorError(f"{path} is not a {LOCK_SCHEMA} lock")
    files = lock.get("files")
    if not isinstance(files, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in files.items()
    ):
        raise VendorError(f"{path} has an invalid 'files' table")
    return lock


# ---------------------------------------------------------------------------
# Tree synchronisation and verification
# ---------------------------------------------------------------------------


def _safe_target(dest: Path, rel: str) -> Path:
    """Return ``dest / rel`` after proving it stays inside ``dest``."""
    path = PurePosixPath(rel)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise VendorError(f"unsafe path in plan or lock: {rel!r}")
    return dest.joinpath(*path.parts)


def _present_files(dest: Path) -> dict[str, Path]:
    """Return regular files under ``dest`` (byte-code caches ignored)."""
    found: dict[str, Path] = {}
    if not dest.exists():
        return found
    for current, dirnames, filenames in os.walk(dest, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        here = Path(current)
        for name in sorted(filenames):
            if Path(name).suffix in DEFAULT_EXCLUDED_SUFFIXES:
                continue
            path = here / name
            found[path.relative_to(dest).as_posix()] = path
    return found


def check_tree(dest: Path, lock: Mapping[str, object]) -> list[str]:
    """
    Compare a vendored tree with its lock.

    Parameters
    ----------
    dest : pathlib.Path
        The vendored ``_sphinx_ext`` directory.
    lock : mapping
        A lock produced by :func:`build_lock`.

    Returns
    -------
    list of str
        One line per problem; empty when the tree matches byte for byte.
        ``__pycache__`` directories and ``*.pyc`` files are ignored.
    """
    expected: Mapping[str, str] = lock["files"]  # type: ignore[assignment]
    problems = []
    if _tree_digest(expected) != lock.get("tree_digest"):
        problems.append("lock: tree_digest does not match its files table (edited lock?)")
    present = _present_files(dest)
    for rel in sorted(set(expected) - set(present)):
        problems.append(f"missing: {rel}")
    for rel in sorted(set(present) - set(expected)):
        problems.append(f"unowned: {rel} (not in the lock)")
    for rel in sorted(set(present) & set(expected)):
        path = present[rel]
        if path.is_symlink():
            problems.append(f"symlink: {rel}")
            continue
        if _sha256(path.read_bytes()) != expected[rel]:
            problems.append(f"modified: {rel}")
    return problems


def _write_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a temporary file and ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _prune_empty_dirs(dest: Path) -> None:
    """Remove empty directories below ``dest`` (deepest first)."""
    if not dest.exists():
        return
    for current, _dirnames, _filenames in os.walk(dest, topdown=False):
        here = Path(current)
        if here == dest:
            continue
        if not any(here.iterdir()):
            here.rmdir()


def sync_tree(
    dest: Path,
    files: Mapping[str, bytes],
    previous: Mapping[str, object] | None,
    *,
    prune_unowned: bool = False,
    dry_run: bool = False,
) -> dict[str, list[str]]:
    """
    Make ``dest`` hold exactly ``files``, writing only what changed.

    Parameters
    ----------
    dest : pathlib.Path
        The vendored ``_sphinx_ext`` directory.
    files : mapping of str to bytes
        Desired contents by POSIX path.
    previous : mapping or None
        The lock currently on disk; its files are owned and may be removed.
    prune_unowned : bool, default=False
        Also delete files that no lock owns. Without it they fail the sync.
    dry_run : bool, default=False
        Report changes without touching the disk.

    Returns
    -------
    dict
        ``{"written": [...], "removed": [...], "unchanged": [...]}``.

    Raises
    ------
    VendorError
        If ``dest`` holds files no lock owns and ``prune_unowned`` is false,
        or if a planned path is unsafe.
    """
    owned = set((previous or {}).get("files", {}) or {})
    present = _present_files(dest)
    unowned = sorted(set(present) - owned - set(files))
    if unowned and not prune_unowned:
        listing = "\n".join("  " + rel for rel in unowned[:20])
        raise VendorError(
            f"{dest} holds files that no lock owns (hand edits?):\n{listing}\n"
            "Move them out of the vendored tree, or rerun with --prune-unowned."
        )
    report: dict[str, list[str]] = {"written": [], "removed": [], "unchanged": []}
    for rel in sorted(files):
        target = _safe_target(dest, rel)
        current = present.get(rel)
        if current is not None and not current.is_symlink() and current.read_bytes() == files[rel]:
            if not dry_run and stat.S_IMODE(current.stat().st_mode) != 0o644:
                os.chmod(current, 0o644)
            report["unchanged"].append(rel)
            continue
        report["written"].append(rel)
        if not dry_run:
            if current is not None and current.is_symlink():
                current.unlink()
            _write_atomic(target, files[rel])
    for rel in sorted(set(present) - set(files)):
        report["removed"].append(rel)
        if not dry_run:
            present[rel].unlink()
    if not dry_run:
        for cache in sorted(dest.rglob("__pycache__")) if dest.exists() else ():
            if not any(
                (cache.parent / (Path(pyc.name).stem.split(".")[0] + ".py")).exists()
                for pyc in cache.iterdir()
            ):
                shutil.rmtree(cache)
        _prune_empty_dirs(dest)
    return report


# ---------------------------------------------------------------------------
# Upstream source
# ---------------------------------------------------------------------------


def _git(args: Sequence[str], *, cwd: Path | None = None, timeout: int = 600) -> str:
    """
    Run ``git`` without a shell and return its standard output.

    Raises
    ------
    VendorError
        If git is missing, times out, or exits non-zero.
    """
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
    try:
        proc = subprocess.run(  # noqa: S603 -- fixed program, list arguments, no shell
            # git is resolved on PATH on purpose: the user's git, with its config.
            ["git", *args],  # noqa: S607
            cwd=cwd,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise VendorError("git is required for this operation but was not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise VendorError(f"git {' '.join(args[:2])} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise VendorError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def source_provenance(stack: Path, subdir: str, *, upstream: str, ref: str) -> dict[str, object]:
    """
    Describe where a stack directory came from.

    Parameters
    ----------
    stack : pathlib.Path
        The ``_sphinx_ext`` directory used as source.
    subdir : str
        Configured path of the stack inside its repository.
    upstream, ref : str
        Configured repository and requested reference.

    Returns
    -------
    dict
        ``repository``, ``ref``, ``subdir``, ``commit`` (``None`` when the
        stack is not inside a git checkout) and ``dirty``.
    """
    commit = None
    dirty = False
    try:
        top = Path(_git(["rev-parse", "--show-toplevel"], cwd=stack, timeout=60))
        commit = _git(["rev-parse", "HEAD"], cwd=top, timeout=60)
        rel = stack.resolve().relative_to(top.resolve()).as_posix()
        dirty = bool(_git(["status", "--porcelain", "--", rel], cwd=top, timeout=120))
    except (VendorError, ValueError):
        commit = None
    return {"commit": commit, "dirty": dirty, "ref": ref, "repository": upstream, "subdir": subdir}


def fetch_upstream(config: Config, ref: str) -> tuple[Path, str]:
    """
    Sparse-checkout the configured stack at ``ref`` into the cache.

    Parameters
    ----------
    config : Config
        Supplies ``upstream``, ``subdir`` and ``cache``.
    ref : str
        Commit, tag or branch to fetch.

    Returns
    -------
    tuple of (pathlib.Path, str)
        The stack directory inside the checkout, and the resolved commit.

    Raises
    ------
    VendorError
        If git fails, or the checkout does not contain ``subdir``.

    Notes
    -----
    A checkout for a full commit id is reused when it is clean and at that
    commit, so repeated runs do not touch the network. Branches and tags are
    always re-resolved.
    """
    config.cache.mkdir(parents=True, exist_ok=True)
    key = ref if _SHA_RE.fullmatch(ref) else "ref-" + hashlib.sha256(ref.encode()).hexdigest()[:16]
    checkout = config.cache / key
    if _SHA_RE.fullmatch(ref) and (checkout / ".git").is_dir():
        try:
            head = _git(["rev-parse", "HEAD"], cwd=checkout, timeout=60)
            if head == ref and not _git(["status", "--porcelain"], cwd=checkout, timeout=120):
                return checkout / config.subdir, head
        except VendorError:
            pass
    if checkout.exists():
        shutil.rmtree(checkout)
    checkout.mkdir(parents=True)
    _git(["init", "-q"], cwd=checkout)
    _git(["remote", "add", "origin", config.upstream], cwd=checkout)
    _git(["sparse-checkout", "set", "--no-cone", f"/{config.subdir}/"], cwd=checkout)
    _git(["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", ref], cwd=checkout)
    _git(["checkout", "-q", "FETCH_HEAD"], cwd=checkout)
    commit = _git(["rev-parse", "HEAD"], cwd=checkout, timeout=60)
    stack = checkout / config.subdir
    if not (stack / "__init__.py").is_file():
        raise VendorError(f"{config.upstream}@{ref} has no package at {config.subdir}")
    return stack, commit


def resolve_source_dir(path: Path, subdir: str) -> Path:
    """
    Accept a stack directory, or a repository root that contains ``subdir``.

    Raises
    ------
    VendorError
        If neither interpretation names a package directory.
    """
    path = path.expanduser().resolve()
    if path.name == STACK_PACKAGE and (path / "__init__.py").is_file():
        return path
    candidate = path / subdir
    if (candidate / "__init__.py").is_file():
        return candidate
    raise VendorError(
        f"{path} is neither a {STACK_PACKAGE} package nor a repository containing {subdir}"
    )


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def _print_plan(plan: Plan) -> None:
    """Print a human-readable plan summary."""
    size = sum(len(v) for v in plan.files.values())
    print(f"units ({len(plan.units)}): {', '.join(plan.units)}")
    print(f"files: {len(plan.files)} ({size / 1024:.0f} KiB)")
    reqs = _requirements(plan)
    sites: dict[str, list[str]] = reqs["import_sites"]  # type: ignore[assignment]
    imports: list[str] = reqs["imports"]  # type: ignore[assignment]
    print("python imports (unit granularity; see import sites):")
    for name in imports:
        shown = ", ".join(sites[name][:3]) + (" ..." if len(sites[name]) > 3 else "")
        print(f"  {name:<16} {shown}")
    if reqs["conditional_imports"]:
        print(f"conditional imports: {', '.join(reqs['conditional_imports'])}")  # type: ignore[arg-type]
    print(f"sphinx extensions: {', '.join(reqs['sphinx_extensions']) or '-'}")  # type: ignore[arg-type]
    for edge in plan.excluded_conditional:
        print(f"absent by design: {edge.target} ({edge.file}:{edge.line} when {edge.guard})")
    for notice in plan.notices:
        print(f"notice [{notice.code}] {notice.file}:{notice.line}: {notice.detail}")


def _resolve_source(
    args: argparse.Namespace, config: Config, lock: Mapping | None
) -> tuple[Path, dict]:
    """Pick the source stack for ``plan``/``sync`` and describe its provenance."""
    if args.source:
        stack = resolve_source_dir(Path(args.source), config.subdir)
        provenance = source_provenance(
            stack, config.subdir, upstream=config.upstream, ref=config.ref
        )
        if provenance["commit"] is None and not args.allow_unpinned:
            raise VendorError(
                f"{stack} is not inside a git checkout, so the vendored commit cannot be "
                "recorded; use a checkout or pass --allow-unpinned"
            )
        if provenance["dirty"] and not args.allow_dirty:
            raise VendorError(
                f"{stack} has uncommitted changes; commit them or pass --allow-dirty "
                "(the lock would not be reproducible)"
            )
        return stack, provenance
    locked = (lock or {}).get("source", {}) if lock else {}
    reuse = (
        not args.upgrade
        and isinstance(locked, dict)
        and locked.get("ref") == config.ref
        and locked.get("repository") == config.upstream
        and isinstance(locked.get("commit"), str)
        and _SHA_RE.fullmatch(locked["commit"])
    )
    ref = locked["commit"] if reuse else config.ref
    stack, commit = fetch_upstream(config, ref)
    return stack, {
        "commit": commit,
        "dirty": False,
        "ref": config.ref,
        "repository": config.upstream,
        "subdir": config.subdir,
    }


def _cmd_scan(args: argparse.Namespace) -> int:
    scan = scan_stack(
        resolve_source_dir(Path(args.source), args.subdir), include_tests=args.include_tests
    )
    if args.json:
        document = {
            "edges": [dataclasses.asdict(e) for e in scan.edges],
            "externals": [dataclasses.asdict(x) for x in scan.externals],
            "notices": [dataclasses.asdict(n) for n in scan.notices],
            "units": {k: dataclasses.asdict(v) for k, v in sorted(scan.units.items())},
        }
        sys.stdout.write(dump_json(document).decode("utf-8"))
        return EXIT_OK
    for name, unit in sorted(scan.units.items()):
        deps = sorted({e.target for e in scan.edges if e.source == name and not e.conditional})
        cond = sorted(
            {f"{e.target} [{e.guard}]" for e in scan.edges if e.source == name and e.conditional}
        )
        ext = sorted({x.name for x in scan.externals if x.source == name})
        print(f"{name} ({unit.kind}, {len(unit.files)} files)")
        print(f"  needs: {', '.join(deps) or '-'}")
        if cond:
            print(f"  conditional: {', '.join(cond)}")
        print(f"  external: {', '.join(ext) or '-'}")
    return EXIT_OK


def _cmd_plan(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    lock = read_lock(config.lock)
    stack, provenance = _resolve_source(args, config, lock)
    plan = plan_closure(scan_stack(stack, include_tests=config.include_tests), config)
    if args.json:
        sys.stdout.write(dump_json(build_lock(plan, config, provenance)).decode("utf-8"))
    else:
        print(f"source: {provenance['repository']} @ {provenance['commit'] or 'unpinned'}")
        _print_plan(plan)
    return EXIT_OK


def _cmd_sync(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    lock = read_lock(config.lock)
    stack, provenance = _resolve_source(args, config, lock)
    plan = plan_closure(scan_stack(stack, include_tests=config.include_tests), config)
    new_lock = build_lock(plan, config, provenance)
    report = sync_tree(
        config.dest, plan.files, lock, prune_unowned=args.prune_unowned, dry_run=args.dry_run
    )
    lock_bytes = dump_json(new_lock)
    lock_changed = not config.lock.exists() or config.lock.read_bytes() != lock_bytes
    if lock_changed and not args.dry_run:
        _write_atomic(config.lock, lock_bytes)
    verb = "would write" if args.dry_run else "wrote"
    print(
        f"{verb} {len(report['written'])}, removed {len(report['removed'])}, "
        f"unchanged {len(report['unchanged'])} file(s); "
        f"lock {'updated' if lock_changed else 'unchanged'} "
        f"({provenance['commit'] or 'unpinned'})"
    )
    if args.verbose:
        _print_plan(plan)
    return EXIT_OK


def _cmd_check(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    lock = read_lock(config.lock)
    if lock is None:
        print(f"no lock at {config.lock}; run `sync` first", file=sys.stderr)
        return EXIT_DRIFT
    problems = []
    if lock.get("profile") != config.profile():
        problems.append(
            "config: [tool.sphinx-ext-vendor] differs from the locked profile; run `sync`"
        )
    source = lock.get("source") or {}
    if source.get("ref") != config.ref or source.get("repository") != config.upstream:
        problems.append("config: upstream/ref differ from the lock; run `sync`")
    if source.get("dirty"):
        problems.append("lock: vendored from a dirty checkout; re-sync from a clean commit")
    problems.extend(check_tree(config.dest, lock))
    if problems:
        print(f"{len(problems)} problem(s) in {config.dest}:", file=sys.stderr)
        for line in problems:
            print("  " + line, file=sys.stderr)
        return EXIT_DRIFT
    print(
        f"ok: {len(lock['files'])} files match {config.lock.name} "
        f"({source.get('commit') or 'unpinned'}, {lock['tree_digest'][:19]}...)"
    )
    return EXIT_OK


def _cmd_fetch(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    stack, commit = fetch_upstream(config, args.ref or config.ref)
    print(f"{stack}\t{commit}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    """
    Build the command-line parser.

    Returns
    -------
    argparse.ArgumentParser
        Parser with the ``scan``, ``plan``, ``sync``, ``check`` and ``fetch``
        subcommands.
    """
    parser = argparse.ArgumentParser(
        prog="sphinx_ext_vendor",
        description="Vendor a dependency-closed subset of the scikit-plots Sphinx stack.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {TOOL_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_config(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--config",
            default="pyproject.toml",
            help="pyproject.toml with [tool.sphinx-ext-vendor]",
        )

    def add_source(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--source", help="local _sphinx_ext directory or scikit-plots checkout (default: fetch)"
        )
        p.add_argument(
            "--upgrade",
            action="store_true",
            help="re-resolve `ref` instead of reusing the locked commit",
        )
        p.add_argument(
            "--allow-unpinned",
            action="store_true",
            help="accept a --source outside any git checkout",
        )
        p.add_argument(
            "--allow-dirty", action="store_true", help="accept a --source with uncommitted changes"
        )

    p_scan = sub.add_parser("scan", help="print the static import graph of a stack")
    p_scan.add_argument(
        "--source", required=True, help="_sphinx_ext directory or scikit-plots checkout"
    )
    p_scan.add_argument("--subdir", default="scikitplot/_externals/_sphinx_ext")
    p_scan.add_argument("--include-tests", action="store_true")
    p_scan.add_argument("--json", action="store_true")
    p_scan.set_defaults(func=_cmd_scan)

    p_plan = sub.add_parser("plan", help="show what sync would vendor")
    add_config(p_plan)
    add_source(p_plan)
    p_plan.add_argument("--json", action="store_true", help="print the would-be lock")
    p_plan.set_defaults(func=_cmd_plan)

    p_sync = sub.add_parser("sync", help="update the vendored tree and lock")
    add_config(p_sync)
    add_source(p_sync)
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--prune-unowned", action="store_true", help="delete files no lock owns")
    p_sync.add_argument("-v", "--verbose", action="store_true")
    p_sync.set_defaults(func=_cmd_sync)

    p_check = sub.add_parser("check", help="verify the vendored tree against the lock")
    add_config(p_check)
    p_check.set_defaults(func=_cmd_check)

    p_fetch = sub.add_parser("fetch", help="sparse-checkout the upstream stack into the cache")
    add_config(p_fetch)
    p_fetch.add_argument("--ref", help="override the configured ref")
    p_fetch.set_defaults(func=_cmd_fetch)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    """
    Run the command line.

    Parameters
    ----------
    argv : iterable of str, optional
        Arguments without the program name; ``sys.argv[1:]`` when ``None``.

    Returns
    -------
    int
        ``0`` on success, ``1`` on an error, ``2`` when ``check`` finds drift.
    """
    args = build_parser().parse_args(None if argv is None else list(argv))
    try:
        return args.func(args)
    except VendorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
