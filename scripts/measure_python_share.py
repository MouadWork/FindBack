"""Measure the Python share of FindBack-Python's authored source code.

Methodology (docs/architecture.md section 10):

* Application source is every file under ``src/`` and ``scripts/``, plus any file with
  a code extension anywhere else in the repository, except under ``tests/``.
  Test source is every code file under ``tests/``. The two are reported separately.
* Excluded: third-party and tool directories (.venv, caches, node_modules, ...),
  top-level ``docs/``, ``models/``, ``build/``, ``dist/``, configuration and
  documentation files (they have no code extension), and files that carry an
  ``@generated`` marker in their first five lines.
* A file inside ``src/`` or ``scripts/`` whose type is unknown makes the run fail, so
  nothing is skipped silently.
* Python: a physical line counts when it holds at least one code token. Blank
  lines, comment-only lines and docstrings (module, class and function) do not
  count. Other strings, including multi-line ones, count.
* Other languages (conservative): every non-blank line counts, including comments.
  This can only understate the Python share.

Uses only the standard library. Exit codes: 0 success, 1 below ``--fail-under``,
2 measurement error (unknown file type, undecodable file, syntax error).
"""

import argparse
import ast
import io
import json
import sys
import tokenize
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

PYTHON_EXTENSIONS = frozenset({".py", ".pyi"})
OTHER_CODE_EXTENSIONS: dict[str, str] = {
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".css": "CSS",
    ".scss": "SCSS",
    ".html": "HTML",
    ".htm": "HTML",
    ".sql": "SQL",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".bat": "Batch",
    ".cmd": "Batch",
    ".rules": "Firestore rules",
}
CODE_EXTENSIONS = PYTHON_EXTENSIONS | frozenset(OTHER_CODE_EXTENSIONS)

APPLICATION_DIRS = frozenset({"src", "scripts"})
TEST_DIRS = frozenset({"tests"})
# Skipped wherever they appear.
EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "node_modules",
        "site-packages",
    }
)
# Skipped only at the repository root.
EXCLUDED_ROOT_DIRS = frozenset({"docs", "models", "build", "dist", "htmlcov"})
# Non-code files allowed inside application directories.
ALLOWED_NON_CODE_IN_SOURCE = frozenset({"py.typed"})
GENERATED_MARKER = "@generated"
GENERATED_SCAN_LINES = 5

APPLICATION = "application"
TESTS = "tests"
NON_CODE_TOKENS = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)


class MeasurementError(Exception):
    """The repository cannot be measured reliably."""


@dataclass(frozen=True)
class FileStat:
    path: str
    language: str
    category: str
    code_lines: int
    physical_lines: int


@dataclass(frozen=True)
class Share:
    python_lines: int
    total_lines: int

    @property
    def percent(self) -> float | None:
        if self.total_lines == 0:
            return None
        return 100.0 * self.python_lines / self.total_lines


@dataclass(frozen=True)
class Report:
    root: str
    measured_at: str
    files: tuple[FileStat, ...]
    generated_files: tuple[str, ...]

    def share(self, categories: frozenset[str]) -> Share:
        selected = [f for f in self.files if f.category in categories]
        python = sum(f.code_lines for f in selected if f.language == "Python")
        return Share(python, sum(f.code_lines for f in selected))

    @property
    def application_share(self) -> Share:
        return self.share(frozenset({APPLICATION}))

    @property
    def application_plus_tests_share(self) -> Share:
        return self.share(frozenset({APPLICATION, TESTS}))

    def language_totals(self, category: str | None = None) -> dict[str, tuple[int, int, int]]:
        """Language -> (files, code lines, physical lines)."""
        totals: dict[str, tuple[int, int, int]] = {}
        for f in self.files:
            if category is not None and f.category != category:
                continue
            files, code, physical = totals.get(f.language, (0, 0, 0))
            totals[f.language] = (files + 1, code + f.code_lines, physical + f.physical_lines)
        return dict(sorted(totals.items()))


# --- Line counting -----------------------------------------------------------------


def _char_column(line: str, byte_offset: int) -> int:
    """Convert an ``ast`` UTF-8 byte offset into a character column."""
    return len(line.encode("utf-8")[:byte_offset].decode("utf-8", errors="ignore"))


Position = tuple[int, int]


def _docstring_spans(tree: ast.AST, lines: Sequence[str]) -> list[tuple[Position, Position]]:
    spans: list[tuple[Position, Position]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if not (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            continue
        end_line = first.end_lineno if first.end_lineno is not None else first.lineno
        end_col = first.end_col_offset if first.end_col_offset is not None else 0
        start = (first.lineno, _char_column(lines[first.lineno - 1], first.col_offset))
        end = (end_line, _char_column(lines[end_line - 1], end_col))
        spans.append((start, end))
    return spans


def count_python_code_lines(source: str) -> int:
    """Count physical lines that hold Python code (no blanks, comments or docstrings)."""
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, tokenize.TokenError) as exc:
        raise MeasurementError(f"cannot parse Python source: {exc}") from exc
    docstrings = _docstring_spans(tree, lines)
    code_lines: set[int] = set()
    for token in tokens:
        if token.type in NON_CODE_TOKENS:
            continue
        if token.type == tokenize.STRING and any(
            start <= token.start and token.end <= end for start, end in docstrings
        ):
            continue
        code_lines.update(range(token.start[0], token.end[0] + 1))
    return len(code_lines)


def count_non_blank_lines(source: str) -> int:
    return sum(1 for line in source.splitlines() if line.strip())


# --- Repository walk ---------------------------------------------------------------


def _iter_tree(directory: Path, *, at_root: bool = True) -> Iterator[Path]:
    for path in sorted(directory.iterdir()):
        if path.is_dir():
            if path.name in EXCLUDED_DIR_NAMES or path.name.endswith(".egg-info"):
                continue
            if at_root and path.name in EXCLUDED_ROOT_DIRS:
                continue
            yield from _iter_tree(path, at_root=False)
        elif path.is_file():
            yield path


def _read_text(path: Path) -> str:
    try:
        if path.suffix.lower() in PYTHON_EXTENSIONS:
            with tokenize.open(path) as handle:  # honours PEP 263 encoding declarations
                return handle.read()
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, SyntaxError) as exc:
        raise MeasurementError(f"{path}: cannot decode file: {exc}") from exc


def _is_generated(text: str) -> bool:
    return any(GENERATED_MARKER in line for line in text.splitlines()[:GENERATED_SCAN_LINES])


def _classify(relative: Path) -> str | None:
    """Return the category of a file, or None when it is not measured."""
    top = relative.parts[0] if len(relative.parts) > 1 else ""
    extension = relative.suffix.lower()
    if top in APPLICATION_DIRS:
        if extension in CODE_EXTENSIONS:
            return APPLICATION
        if relative.name in ALLOWED_NON_CODE_IN_SOURCE:
            return None
        raise MeasurementError(
            f"{relative.as_posix()}: unknown file type inside an application directory"
        )
    if extension not in CODE_EXTENSIONS:
        return None  # configuration, documentation, data, lock files
    if top in TEST_DIRS:
        return TESTS
    return APPLICATION


def measure(root: Path) -> Report:
    root = root.resolve()
    stats: list[FileStat] = []
    generated: list[str] = []
    unknown: list[str] = []
    for path in _iter_tree(root):
        relative = path.relative_to(root)
        try:
            category = _classify(relative)
        except MeasurementError as exc:
            unknown.append(str(exc))
            continue
        if category is None:
            continue
        text = _read_text(path)
        if _is_generated(text):
            generated.append(relative.as_posix())
            continue
        extension = path.suffix.lower()
        if extension in PYTHON_EXTENSIONS:
            language = "Python"
            try:
                code = count_python_code_lines(text)
            except MeasurementError as exc:
                raise MeasurementError(f"{relative.as_posix()}: {exc}") from exc
        else:
            language = OTHER_CODE_EXTENSIONS[extension]
            code = count_non_blank_lines(text)
        stats.append(
            FileStat(relative.as_posix(), language, category, code, len(text.splitlines()))
        )
    if unknown:
        raise MeasurementError("; ".join(unknown))
    return Report(
        root=str(root),
        measured_at=datetime.now(UTC).isoformat(timespec="seconds"),
        files=tuple(stats),
        generated_files=tuple(generated),
    )


# --- Output ------------------------------------------------------------------------


def _format_percent(share: Share) -> str:
    percent = share.percent
    return "n/a (no lines)" if percent is None else f"{percent:.2f}%"


def render_text(report: Report) -> str:
    out: list[str] = [
        "FindBack-Python: Python share of authored source code",
        f"Measured at (UTC): {report.measured_at}",
        f"Root: {report.root}",
        "",
        f"{'File':<60} {'Language':<16} {'Category':<12} {'Code':>6} {'Physical':>9}",
        "-" * 107,
    ]
    out += [
        f"{f.path:<60} {f.language:<16} {f.category:<12} {f.code_lines:>6} {f.physical_lines:>9}"
        for f in report.files
    ]
    for title, category in (("Application source", APPLICATION), ("Tests", TESTS)):
        out += ["", f"{title} by language:"]
        totals = report.language_totals(category)
        if not totals:
            out.append("  (none)")
        for language, (files, code, physical) in totals.items():
            out.append(f"  {language:<16} files={files:<4} code={code:<7} physical={physical}")
    if report.generated_files:
        out += ["", "Excluded as generated: " + ", ".join(report.generated_files)]
    app, combined = report.application_share, report.application_plus_tests_share
    out += [
        "",
        f"APPLICATION-SOURCE PYTHON SHARE:  {_format_percent(app)}  "
        f"({app.python_lines} of {app.total_lines} code lines)",
        f"APPLICATION+TESTS PYTHON SHARE:   {_format_percent(combined)}  "
        f"({combined.python_lines} of {combined.total_lines} code lines)",
    ]
    return "\n".join(out)


def render_json(report: Report) -> str:
    payload = {
        "root": report.root,
        "measured_at": report.measured_at,
        "files": [asdict(f) for f in report.files],
        "generated_files": list(report.generated_files),
        "application": asdict(report.application_share)
        | {"percent": report.application_share.percent},
        "application_plus_tests": asdict(report.application_plus_tests_share)
        | {"percent": report.application_plus_tests_share.percent},
    }
    return json.dumps(payload, indent=2)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: the directory above scripts/)",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    parser.add_argument(
        "--fail-under",
        type=float,
        default=None,
        help="exit with status 1 if the application-source share is below this percent",
    )
    args = parser.parse_args(argv)
    try:
        report = measure(args.root)
    except MeasurementError as exc:
        print(f"measurement failed: {exc}", file=sys.stderr)
        return 2
    print(render_json(report) if args.json else render_text(report))
    percent = report.application_share.percent
    if args.fail_under is not None and (percent is None or percent < args.fail_under):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
