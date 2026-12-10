"""Tests for scripts/measure_python_share.py (methodology: architecture section 10)."""

import json
from pathlib import Path

import pytest

from scripts import measure_python_share as mps

REPO_ROOT = Path(__file__).resolve().parents[2]


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- Python line counting --------------------------------------------------------------


def test_blank_and_comment_lines_are_not_counted() -> None:
    source = "# header comment\n\nx = 1  # trailing comment counts as code line\n\n# end\n"
    assert mps.count_python_code_lines(source) == 1


def test_module_class_and_function_docstrings_are_not_counted() -> None:
    source = (
        '"""Module docstring\nover two lines."""\n'
        "class A:\n"
        '    """Class docstring."""\n'
        "    def f(self) -> int:\n"
        '        """Function\n        docstring.\n        """\n'
        "        return 1\n"
        "async def g() -> None:\n"
        "    '''Async docstring.'''\n"
    )
    # Code lines: class A, def f, return 1, async def g
    assert mps.count_python_code_lines(source) == 4


def test_docstring_on_same_line_as_code_keeps_the_code_line() -> None:
    assert mps.count_python_code_lines('def f() -> None: """doc"""\n') == 1


def test_non_docstring_multiline_strings_are_counted() -> None:
    source = 'x = 1\nQUERY = """\nSELECT 1\nFROM t\n"""\n'
    assert mps.count_python_code_lines(source) == 5


def test_string_after_first_statement_is_not_a_docstring() -> None:
    source = 'def f() -> None:\n    x = 1\n    "not a docstring"\n'
    assert mps.count_python_code_lines(source) == 3


def test_multiline_statements_count_every_physical_line() -> None:
    source = "values = [\n    1,\n    2,\n]\n"
    assert mps.count_python_code_lines(source) == 4


def test_non_ascii_text_before_docstring_is_handled() -> None:
    source = 'π = 3\ndef f() -> None:\n    """Ünïcode docstring."""\n    return None\n'
    assert mps.count_python_code_lines(source) == 3


def test_invalid_python_is_a_measurement_error() -> None:
    with pytest.raises(mps.MeasurementError):
        mps.count_python_code_lines("def broken(:\n")


def test_non_python_counts_comments_but_not_blank_lines() -> None:
    assert mps.count_non_blank_lines("/* comment */\n\nbody { color: red; }\n   \n") == 2


# --- Repository classification -----------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    write(tmp_path, "src/pkg/__init__.py", '"""Doc."""\n')
    write(tmp_path, "src/pkg/core.py", "A = 1\nB = 2\n# comment\n")
    write(tmp_path, "src/pkg/py.typed", "")
    write(tmp_path, "scripts/tool.py", "print('x')\n")
    write(tmp_path, "tests/test_core.py", "def test_a() -> None:\n    assert True\n")
    write(tmp_path, "tests/data/sample.json", "{}\n")
    write(tmp_path, "firestore.rules", "rules_version = '2';\n// deny all\n")
    write(tmp_path, "pyproject.toml", "[project]\nname = 'x'\n")
    write(tmp_path, "README.md", "# readme\n")
    write(tmp_path, "uv.lock", "version = 1\n")
    write(tmp_path, ".env.example", "FINDBACK_ENV=dev\n")
    write(tmp_path, "docs/example.py", "IGNORED = True\n")
    write(tmp_path, ".venv/lib/site.py", "IGNORED = True\n")
    write(tmp_path, "node_modules/lib/index.js", "ignored();\n")
    write(tmp_path, "src/pkg/__pycache__/core.cpython-313.pyc", "")
    return tmp_path


def test_classification_and_exclusions(repo: Path) -> None:
    report = mps.measure(repo)
    by_path = {f.path: f for f in report.files}
    assert set(by_path) == {
        "src/pkg/__init__.py",
        "src/pkg/core.py",
        "scripts/tool.py",
        "tests/test_core.py",
        "firestore.rules",
    }
    assert by_path["src/pkg/__init__.py"].code_lines == 0  # docstring only
    assert by_path["src/pkg/core.py"].code_lines == 2
    assert by_path["firestore.rules"].category == mps.APPLICATION
    assert by_path["firestore.rules"].code_lines == 2  # comment line counted (conservative)
    assert by_path["tests/test_core.py"].category == mps.TESTS


def test_shares_are_reported_separately(repo: Path) -> None:
    report = mps.measure(repo)
    app = report.application_share
    assert (app.python_lines, app.total_lines) == (3, 5)  # core 2 + tool 1, rules 2
    assert app.percent == pytest.approx(60.0)
    combined = report.application_plus_tests_share
    assert (combined.python_lines, combined.total_lines) == (5, 7)


def test_nested_docs_directory_inside_source_is_measured(repo: Path) -> None:
    write(repo, "src/pkg/docs/helpers.py", "X = 1\n")
    paths = {f.path for f in mps.measure(repo).files}
    assert "src/pkg/docs/helpers.py" in paths


def test_unknown_file_type_in_source_fails(repo: Path) -> None:
    write(repo, "src/pkg/data.bin", "?")
    with pytest.raises(mps.MeasurementError, match="unknown file type"):
        mps.measure(repo)


def test_unknown_file_type_in_scripts_fails(repo: Path) -> None:
    write(repo, "scripts/notes.txt", "x")
    with pytest.raises(mps.MeasurementError, match="unknown file type"):
        mps.measure(repo)


def test_generated_files_are_excluded_and_listed(repo: Path) -> None:
    write(repo, "src/pkg/schema_gen.py", "# @generated by a tool\nX = 1\n")
    report = mps.measure(repo)
    assert "src/pkg/schema_gen.py" in report.generated_files
    assert "src/pkg/schema_gen.py" not in {f.path for f in report.files}


def test_non_python_source_lowers_the_share(repo: Path) -> None:
    write(repo, "src/pkg/static/app.js", "a();\n// comment\nb();\n")
    app = mps.measure(repo).application_share
    assert (app.python_lines, app.total_lines) == (3, 8)


def test_empty_repository_has_no_percentage(tmp_path: Path) -> None:
    assert mps.measure(tmp_path).application_share.percent is None


# --- Command line ---------------------------------------------------------------------


def test_cli_text_output(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert mps.main(["--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "APPLICATION-SOURCE PYTHON SHARE:  60.00%" in out
    assert "APPLICATION+TESTS PYTHON SHARE:" in out
    assert "Measured at (UTC):" in out


def test_cli_json_output(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert mps.main(["--root", str(repo), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["application"]["percent"] == pytest.approx(60.0)
    assert payload["application_plus_tests"]["total_lines"] == 7


def test_cli_fail_under(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert mps.main(["--root", str(repo), "--fail-under", "95"]) == 1
    assert mps.main(["--root", str(repo), "--fail-under", "50"]) == 0
    capsys.readouterr()


def test_cli_reports_measurement_errors(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "src/pkg/blob.dat", "?")
    assert mps.main(["--root", str(repo)]) == 2
    assert "measurement failed" in capsys.readouterr().err


def test_real_repository_can_be_measured() -> None:
    report = mps.measure(REPO_ROOT)
    paths = {f.path for f in report.files}
    assert "scripts/measure_python_share.py" in paths
    assert not any(p.startswith(("docs/", ".venv/", ".git/")) for p in paths)
