#!/usr/bin/env python3
# tools/learn_content.py
#
# SPDX-License-Identifier: BSD-3-Clause
r"""
Author, validate and publish canonical AI Learn JSON from the command line.

Every write goes through the extension's own publication pipeline
(``_sphinx_ai_learn._publication.publication_plan``), the same code the
browser studio and the upstream GitHub publication workflow use. This tool adds
no second folder convention and never writes RST: RST is derived during the
Sphinx build.

Subcommands
-----------
``validate``     Load and validate the whole content tree; print statistics.
``materialize``  Derive RST from JSON now (the build does this too); ``--check``
                 proves determinism in a clean temporary copy.
``clean``        Delete generated RST only (identified by the extension's marker).
``new``          Create a Topic, Source or Open Problem record.
``cite``         Attach a Source citation to a section of a record.
``apply``        Apply a reviewed publication file (``learn.publication.v2``
                 or a browser hand-off ``learn.publication-request.v1``).
                 ``--request-id`` first proves the file is exactly the request
                 that ID names (its SHA-256), as the publication workflow does.
``root``         Print the content root relative to the repository (for scripts
                 and the publication workflow's path guards).
``drift``        Say what changed in the catalog since a draft's revision (records
                 and sections added, changed, deleted), from git history.

Notes
-----
**User notes.** Commands are idempotent where the operation allows it: ``new``
with an existing ID that already has the same kind and title is a no-op, and
``cite`` with an existing citation is a no-op. ``apply`` is revision-bound like
upstream publication: a file prepared against another tree revision is refused,
never merged blindly. Use ``--dry-run`` to see the JSON diff first.

**Developer notes.** The extension code is imported from the stack selected in
``site.toml`` / ``SPHINX_EXT_SOURCE`` (vendored by default), so the tool and the
docs build always run the same compiler.

Examples
--------
Typical session::

    python tools/learn_content.py validate
    python tools/learn_content.py new topic --title "Cross-validation" \
        --summary "Estimate generalization by rotating held-out folds." \
        --domain machine-learning
    python tools/learn_content.py materialize --check
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "docs" / "_ext"))

import learn_site  # noqa: E402  -- template helper, path set above

EXIT_OK = 0
EXIT_ERROR = 1

#: A publication request ID: the SHA-256 of the request's exact bytes.
REQUEST_ID = re.compile(r"[0-9a-f]{64}")
#: Largest request the GitHub workflow input accepts (with envelope room).
MAX_REQUEST_BYTES = 60_000


class ContentError(Exception):
    """A content operation failed with an actionable message."""


class Upstream:
    """
    Lazily imported extension modules from the configured stack.

    Parameters
    ----------
    site : learn_site.SiteConfig
        The validated site configuration (selects the stack and content root).
    """

    def __init__(self, site: learn_site.SiteConfig):
        self.stack = learn_site.resolve_stack(REPO, site.stack_source)
        base = self.stack.module("_sphinx_ai_learn")
        self.materialize = importlib.import_module(base + "._materialize")
        self.publication = importlib.import_module(base + "._publication")
        self.request = importlib.import_module(base + "._publication_request_cli")
        self.drift = importlib.import_module(base + "._publication_drift_cli")
        self.schema = importlib.import_module(base + "._schema")
        self.error = self.schema.LearnValidationError


def _content_root(site: learn_site.SiteConfig, override: str | None) -> Path:
    """Return the canonical content directory (``docs/<content_root>``)."""
    root = Path(override).resolve() if override else REPO / "docs" / site.content_root
    if not root.is_dir():
        raise ContentError(f"content root {root} does not exist")
    return root


def _safe_json_target(root: Path, rel: str) -> Path:
    """
    Resolve a planned path and prove it is a JSON file inside the root.

    Raises
    ------
    ContentError
        For an absolute path, ``..``, a non-JSON suffix or a symlink escape.
    """
    path = PurePosixPath(rel)
    if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
        raise ContentError(f"unsafe planned path {rel!r}")
    target = root.joinpath(*path.parts)
    resolved_parent = target.parent.resolve() if target.parent.exists() else target.parent
    if root.resolve() not in (resolved_parent, *resolved_parent.parents):
        raise ContentError(f"planned path escapes the content root: {rel!r}")
    return target


def _write_atomic(path: Path, data: bytes) -> None:
    """Write bytes through a temporary sibling and :func:`os.replace`."""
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


def apply_plan(root: Path, plan: Mapping, *, dry_run: bool) -> dict[str, list[str]]:
    """
    Apply a publication plan's JSON diff to the content root.

    Parameters
    ----------
    root : pathlib.Path
        Canonical content directory.
    plan : mapping
        Result of ``publication_plan``: ``files`` (path -> bytes) and
        ``deleted`` (paths).
    dry_run : bool
        Only report.

    Returns
    -------
    dict
        ``{"written": [...], "deleted": [...]}``, POSIX paths.

    Raises
    ------
    ContentError
        If any path is unsafe; nothing is written in that case.
    """
    files = {rel: _safe_json_target(root, rel) for rel in sorted(plan["files"])}
    deleted = {rel: _safe_json_target(root, rel) for rel in sorted(plan["deleted"])}
    if not dry_run:
        for rel, target in files.items():
            _write_atomic(target, plan["files"][rel])
        for target in deleted.values():
            target.unlink(missing_ok=True)
    return {"written": list(files), "deleted": list(deleted)}


def _report(result: Mapping[str, list[str]], *, dry_run: bool, revision: str | None) -> None:
    """Print a short summary of an applied (or planned) diff."""
    verb = "would write" if dry_run else "wrote"
    print(f"{verb} {len(result['written'])} and deleted {len(result['deleted'])} JSON file(s)")
    for rel in result["written"][:12]:
        print(f"  + {rel}")
    if len(result["written"]) > 12:
        print(f"  ... {len(result['written']) - 12} more")
    for rel in result["deleted"]:
        print(f"  - {rel}")
    if revision:
        print(f"revision: {revision}")


def _now() -> str:
    """Return the current UTC second in the canonical timestamp format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_validate(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Validate the tree and print counts by kind."""
    tree = up.materialize.load_content_tree(root)
    kinds: dict[str, int] = {}
    for subject in tree.catalog["subjects"]:
        kinds[subject["kind"]] = kinds.get(subject["kind"], 0) + 1
    summary = {
        "revision": tree.catalog["revision"],
        "json_files": len(tree.source_digests),
        "subjects": dict(sorted(kinds.items())),
        "topic_prompts": len(tree.prompts),
        "skills": len(tree.skills),
    }
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(f"ok: {summary['json_files']} canonical JSON files, revision {summary['revision']}")
        print("subjects: " + ", ".join(f"{k}={v}" for k, v in summary["subjects"].items()))
        print(f"topic prompts: {summary['topic_prompts']}, skills: {summary['skills']}")
    return EXIT_OK


def cmd_materialize(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Materialize RST, or prove determinism in a clean copy with ``--check``."""
    if not args.check:
        tree, changed = up.materialize.materialize(root)
        count = len(tree.source_digests)
        print(f"materialized {count} JSON files; {len(changed)} RST file(s) changed")
        return EXIT_OK
    with tempfile.TemporaryDirectory(prefix="learn-clean-room-") as tmp:
        clean = Path(tmp) / root.name
        for source in sorted(root.rglob("*.json")):
            target = clean / source.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        first_tree, first = up.materialize.materialize(clean)
        _, second = up.materialize.materialize(clean)
        rendered = up.materialize.render_materialized(up.materialize.load_content_tree(clean))
        mismatched = sorted(
            str(rel) for rel, raw in rendered.items() if (clean / rel).read_bytes() != raw
        )
    if second or mismatched:
        print(
            f"error: not deterministic: second run changed {len(second)} file(s); "
            f"{len(mismatched)} file(s) differ from a fresh render",
            file=sys.stderr,
        )
        return EXIT_ERROR
    print(
        f"ok: clean-room materialization of {len(first_tree.source_digests)} JSON files "
        f"produced {len(first)} RST files; a second run changed nothing"
    )
    return EXIT_OK


def cmd_clean(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """
    Delete extension-owned RST below the content root; never JSON or hand-written RST.

    A file is owned when the extension's ``GENERATED_MARKER`` line appears in
    its first 12 lines, the same rule the materializer uses before pruning.
    """
    marker = up.materialize.GENERATED_MARKER
    owned = []
    for path in sorted(root.rglob("*.rst")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open(encoding="utf-8", errors="replace") as stream:
            head = [line.rstrip("\n") for _, line in zip(range(12), stream, strict=False)]
        if marker in head:
            owned.append(path)
    if not args.dry_run:
        for path in owned:
            path.unlink()
    verb = "would remove" if args.dry_run else "removed"
    print(f"{verb} {len(owned)} generated RST file(s) under {root.name}/")
    return EXIT_OK


def _publish(up: Upstream, root: Path, operations: list[dict], *, dry_run: bool) -> int:
    """Plan one revision-bound publication of ``operations`` and apply it."""
    tree = up.materialize.load_content_tree(root)
    publication = {
        "contract": up.publication.PUBLICATION_CONTRACT,
        "base_revision": tree.catalog["revision"],
        "operations": operations,
    }
    plan = up.publication.publication_plan(root, publication)
    result = apply_plan(root, plan, dry_run=dry_run)
    _report(result, dry_run=dry_run, revision=plan["revision"])
    return EXIT_OK


def _parse_sections(values: Iterable[str]) -> list[dict[str, str]]:
    """Parse ``--section id=Title::Body`` arguments."""
    sections = []
    for raw in values:
        head, sep, body = raw.partition("::")
        section_id, eq, title = head.partition("=")
        if not sep or not eq or not section_id.strip() or not title.strip():
            raise ContentError(f"--section expects 'id=Title::Body', got {raw!r}")
        sections.append({"id": section_id.strip(), "title": title.strip(), "body": body.strip()})
    return sections


def cmd_new(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Create a record through the publication pipeline (idempotent by ID)."""
    draft: dict[str, object] = {
        "contract": up.publication.RECORD_DRAFT_CONTRACT,
        "kind": args.kind,
        "title": args.title,
        "summary": args.summary or "",
        "domains": list(args.domain or []),
        "sections": _parse_sections(args.section or []),
    }
    if args.kind == "source":
        if not args.url:
            raise ContentError("a source needs --url")
        draft["url"] = args.url
        draft["requires_metadata_review"] = True
    elif args.url:
        raise ContentError("--url is only valid for sources")
    record_id = args.id or up.publication.suggested_artifact_id(draft, existing_ids=())
    tree = up.materialize.load_content_tree(root)
    existing = {s["id"]: s for s in tree.catalog["subjects"]}
    if record_id in existing:
        current = existing[record_id]
        if current["kind"] == args.kind and current["title"] == args.title:
            print(f"unchanged: {record_id} already exists with this kind and title")
            return EXIT_OK
        raise ContentError(
            f"{record_id} already exists as a {current['kind']} titled {current['title']!r}; "
            "choose another --id or title"
        )
    if args.kind == "source" and not args.metadata_reviewed:
        raise ContentError(
            "sources pass a human metadata review gate: confirm the URL, publisher and version, "
            "then rerun with --metadata-reviewed"
        )
    operation = {
        "op": "create-record",
        "record_id": record_id,
        "created_at": args.created_at or _now(),
        "draft": draft,
    }
    if args.kind == "source":
        operation["metadata_reviewed"] = True
    print(f"record id: {record_id}")
    return _publish(up, root, [operation], dry_run=args.dry_run)


def cmd_cite(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Attach a Source citation to one section (no-op when already present)."""
    tree = up.materialize.load_content_tree(root)
    subjects = {s["id"]: s for s in tree.catalog["subjects"]}
    target = subjects.get(args.record)
    if target is None:
        raise ContentError(f"no record {args.record!r}")
    for section in target.get("sections", ()):
        if section["id"] == args.section and any(
            c == {"source_id": args.source, "locator": args.locator}
            for c in section.get("citations", ())
        ):
            print(f"unchanged: {args.record}/{args.section} already cites {args.source}")
            return EXIT_OK
    operation = {
        "op": "attach-source",
        "subject_id": args.record,
        "section_id": args.section,
        "section_title": args.section_title or args.section.replace("-", " ").title(),
        "source_id": args.source,
        "locator": args.locator,
    }
    return _publish(up, root, [operation], dry_run=args.dry_run)


def check_request_id(raw: bytes, request_id: str) -> None:
    """
    Prove that request bytes are exactly the request an ID names.

    Parameters
    ----------
    raw : bytes
        The request file's bytes, as received.
    request_id : str
        64 lowercase hex characters: the SHA-256 of ``raw``.

    Raises
    ------
    ContentError
        If the ID is malformed, the bytes are empty or larger than
        :data:`MAX_REQUEST_BYTES`, or their SHA-256 differs.
    """
    if not REQUEST_ID.fullmatch(request_id):
        raise ContentError("--request-id: expected 64 lowercase hex characters")
    if not raw or len(raw) > MAX_REQUEST_BYTES:
        raise ContentError(f"request is empty or larger than {MAX_REQUEST_BYTES} bytes")
    if hashlib.sha256(raw).hexdigest() != request_id:
        raise ContentError("request bytes do not match --request-id")


def cmd_apply(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Apply a reviewed publication or a browser publication request."""
    raw = Path(args.file).read_bytes()
    if args.request_id is not None:
        check_request_id(raw, args.request_id)
    try:
        document = json.loads(raw)
    except ValueError as exc:
        raise ContentError(f"{args.file} is not JSON: {exc}") from exc
    contract = document.get("contract") if isinstance(document, dict) else None
    if contract == up.request.REQUEST_CONTRACT:
        request = up.request._load_request(args.file)  # upstream's strict loader
        plan = up.request.plan_publication_request(root, request)
    elif contract == up.publication.PUBLICATION_CONTRACT:
        plan = up.publication.publication_plan(root, document)
    else:
        raise ContentError(
            f"unsupported contract {contract!r}; expected {up.publication.PUBLICATION_CONTRACT!r} "
            f"or {up.request.REQUEST_CONTRACT!r}"
        )
    result = apply_plan(root, plan, dry_run=args.dry_run)
    _report(result, dry_run=args.dry_run, revision=plan["revision"])
    return EXIT_OK


def cmd_drift(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Print what changed since ``--base-revision`` (Markdown, or JSON with ``--json``)."""
    try:
        prefix = root.resolve().relative_to(REPO.resolve()).as_posix()
    except ValueError:
        raise ContentError(f"content root {root} is outside the repository") from None
    try:
        doc = up.drift.drift(REPO, prefix, args.base_revision, max_commits=args.max_commits)
    except up.drift.DriftError as exc:
        raise ContentError(str(exc)) from None
    print(
        json.dumps(doc, indent=2, sort_keys=True) if args.json else up.drift.markdown(doc), end=""
    )
    if args.json:
        print()
    return EXIT_OK


def cmd_root(up: Upstream, root: Path, args: argparse.Namespace) -> int:
    """Print the content root as a POSIX path relative to the repository."""
    try:
        print(root.resolve().relative_to(REPO.resolve()).as_posix())
    except ValueError:
        raise ContentError(f"content root {root} is outside the repository") from None
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    """
    Build the command-line parser.

    Returns
    -------
    argparse.ArgumentParser
        Parser with all subcommands.
    """
    parser = argparse.ArgumentParser(prog="learn_content", description=__doc__.splitlines()[1])
    parser.add_argument(
        "--root", help="content root (default: docs/<site.toml ai_learn.content_root>)"
    )
    parser.add_argument("--site", default=str(REPO / "site.toml"), help="site.toml to read")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="validate the content tree")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("materialize", help="derive RST from JSON")
    p.add_argument("--check", action="store_true", help="prove determinism in a clean copy")
    p.set_defaults(func=cmd_materialize)

    p = sub.add_parser("clean", help="delete generated RST (JSON is never touched)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_clean)

    p = sub.add_parser("new", help="create a topic, source or problem record")
    p.add_argument("kind", choices=("topic", "source", "problem"))
    p.add_argument("--title", required=True)
    p.add_argument("--summary", default="")
    p.add_argument("--id", help="record id (default: derived from kind and title)")
    p.add_argument("--domain", action="append", help="domain id; repeatable")
    p.add_argument("--section", action="append", help="custom section 'id=Title::Body'; repeatable")
    p.add_argument("--url", help="source URL (sources only)")
    p.add_argument("--metadata-reviewed", action="store_true", help="confirm a source's metadata")
    p.add_argument("--created-at", help="UTC second, e.g. 2026-12-15T00:00:00Z (default: now)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("cite", help="attach a source citation to a record section")
    p.add_argument("--record", required=True)
    p.add_argument("--section", required=True)
    p.add_argument("--section-title")
    p.add_argument("--source", required=True)
    p.add_argument(
        "--locator",
        required=True,
        help="exact place in the source, e.g. '1.1.10 Bayesian Regression'",
    )
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_cite)

    p = sub.add_parser("apply", help="apply a reviewed publication JSON file")
    p.add_argument("file")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument(
        "--request-id",
        help="refuse unless the file's SHA-256 is this ID (publication workflow)",
    )
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("root", help="print the content root relative to the repository")
    p.set_defaults(func=cmd_root)

    p = sub.add_parser("drift", help="what changed in the catalog since a draft's revision")
    p.add_argument("--base-revision", required=True, help="the draft's tree- revision")
    p.add_argument("--max-commits", type=int, default=200, help="content commits to search")
    p.add_argument("--json", action="store_true", help="print the drift document")
    p.set_defaults(func=cmd_drift)
    return parser


@contextlib.contextmanager
def resolved_tempdir() -> Iterator[Path]:
    """
    Run with :mod:`tempfile` creating directories under the *resolved* temp root.

    Yields
    ------
    pathlib.Path
        The resolved temp root in use until the block exits.

    Notes
    -----
    **User note.** On macOS the default temp directory lives under ``/var``,
    which is a symlink to ``/private/var``. The extension refuses a content
    root with a symlinked ancestor, and both ``materialize --check`` and every
    publication (``new``, ``cite``, ``apply``) validate a staged copy under the
    temp directory, so without this every such command failed there.

    **Developer note.** Setting :data:`tempfile.tempdir` also covers the
    extension's own staging (``_publication._validate_projected_tree``), which
    this template cannot edit. The previous value is restored on exit, so the
    change never outlives one command.
    """
    previous = tempfile.tempdir
    root = Path(tempfile.gettempdir()).resolve()
    tempfile.tempdir = str(root)
    try:
        yield root
    finally:
        tempfile.tempdir = previous


def main(argv: Iterable[str] | None = None) -> int:
    """
    Run the command line.

    Parameters
    ----------
    argv : iterable of str, optional
        Arguments without the program name.

    Returns
    -------
    int
        ``0`` on success, ``1`` on a validation or usage error.
    """
    args = build_parser().parse_args(None if argv is None else list(argv))
    try:
        site = learn_site.load_site_config(Path(args.site))
        up = Upstream(site)
        root = _content_root(site, args.root)
        with resolved_tempdir():
            return args.func(up, root, args)
    except (ContentError, learn_site.SiteConfigError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # upstream validation errors carry the repair instruction
        if type(exc).__name__ == "LearnValidationError":
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        raise


if __name__ == "__main__":
    raise SystemExit(main())
