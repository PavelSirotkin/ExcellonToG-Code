"""Тесты для build.py и version.py (без реального запуска PyInstaller)."""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import io
import json
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch

import pytest

import build
import version as version_mod
from core.update import EXE_NAME, MANIFEST_NAME
from version import VERSION


def test_version_flavor_label(monkeypatch):
    monkeypatch.setitem(sys.modules, "_build_flavor", types.SimpleNamespace(FLAVOR="тест"))
    reloaded = importlib.reload(version_mod)
    assert reloaded._flavor() == "тест"
    assert f"{reloaded.VERSION}-тест" == reloaded.LABEL

    monkeypatch.delitem(sys.modules, "_build_flavor", raising=False)
    with patch("importlib.import_module", side_effect=ImportError("no flavor")):
        assert version_mod._flavor() == ""


def test_command_clean_flag():
    regular = build.command(clean=False)
    assert "-m" in regular
    assert "PyInstaller" in regular
    assert str(build.SPEC) in regular
    assert "--noconfirm" in regular
    assert "--clean" not in regular

    cleaned = build.command(clean=True)
    assert "--clean" in cleaned


def test_default_output_uses_dist(monkeypatch):
    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        monkeypatch.setattr(build, "DIST", tmp_path)
        assert build.release_assets() == [tmp_path / EXE_NAME, tmp_path / MANIFEST_NAME]

        exe = tmp_path / EXE_NAME
        exe.write_bytes(b"MZdata")
        written = build.write_manifest("notes")
        assert written == tmp_path / MANIFEST_NAME

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert build.build(["--manifest", "--summary", "ok"]) == 0
        data = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
        assert data["notes"] == "ok"


def test_check_notes_validation_and_cli(monkeypatch, capsys):
    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        missing = tmp_path / "missing.md"
        assert build.check_notes(missing, "6.0") == 1

        spaces = tmp_path / "spaces.md"
        spaces.write_text("   \n\t  ", encoding="utf-8")
        assert build.check_notes(spaces, "6.0") == 1

        old = tmp_path / "old.md"
        old.write_text("# ExcellonToG-Code v5.9\n\nОписание.\n---\n", encoding="utf-8")
        assert build.check_notes(old, "6.0") == 1

        empty_summary = tmp_path / "empty.md"
        empty_summary.write_text(
            "# ExcellonToG-Code v6.0\n---\n## Детали\n", encoding="utf-8"
        )
        assert build.check_notes(empty_summary, "6.0") == 1

        ok = tmp_path / "ok.md"
        ok.write_text(
            f"# ExcellonToG-Code v{VERSION}\n\nАвтообновление.\n---\n",
            encoding="utf-8",
        )
        assert build.check_notes(ok, VERSION) == 0
        assert build.build(["--check-notes", str(ok)]) == 0
        assert build.build(["--check-notes", "a", "b"]) == 2
        monkeypatch.setattr(build, "NOTES_FILE", ok)
        assert build.build(["--check-notes"]) == 0
        capsys.readouterr()


def test_manifest_cli_notes_file_summary_and_errors():
    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert build.manifest(["--manifest"], output=tmp_path) == 1

        exe = tmp_path / EXE_NAME
        payload = b"MZfake-excellon-exe"
        exe.write_bytes(payload)
        notes_file = tmp_path / "RELEASE_NOTES.md"
        notes_file.write_text(
            f"# ExcellonToG-Code v{VERSION}\n\n"
            "Релиз с **автообновлением**.\n\n"
            "---\n\n"
            "## Подробно\nТекст после разделителя.\n",
            encoding="utf-8",
        )

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = build.manifest(
                ["--manifest", "--notes-file", str(notes_file)], output=tmp_path
            )
        assert rc == 0
        lines = [line.strip() for line in buf.getvalue().splitlines() if line.strip()]
        assert lines == [str(exe), str(tmp_path / MANIFEST_NAME)]
        data = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
        assert data["version"] == VERSION
        assert data["sha256"] == hashlib.sha256(payload).hexdigest()
        assert data["notes"] == "Релиз с автообновлением."

        # Two flags in a row check idx += 2 advancement.
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = build.manifest(
                [
                    "--manifest",
                    "--notes-file",
                    str(notes_file),
                    "--summary",
                    "override",
                ],
                output=tmp_path,
            )
        assert rc == 0
        data = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
        assert data["notes"] == "override"

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = build.manifest(
                [
                    "--manifest",
                    "--summary",
                    "first",
                    "--notes-file",
                    str(notes_file),
                ],
                output=tmp_path,
            )
        assert rc == 0
        data = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
        assert data["notes"] == "first"

        with contextlib.redirect_stdout(io.StringIO()):
            assert build.manifest(["--manifest", "--notes-file"], output=tmp_path) == 2
            assert build.manifest(["--manifest", "--summary"], output=tmp_path) == 2
            assert (
                build.manifest(
                    ["--manifest", "--notes-file", str(tmp_path / "missing.md")],
                    output=tmp_path,
                )
                == 1
            )
            assert build.manifest(["--manifest", "--bogus"], output=tmp_path) == 2

        with patch("build.release_assets", return_value=[tmp_path / "nope.bin"]):
            with contextlib.redirect_stdout(io.StringIO()):
                assert (
                    build.manifest(["--manifest", "--summary", "ok"], output=tmp_path) == 1
                )


def test_smoke_direct():
    with tempfile.TemporaryDirectory() as folder:
        missing = Path(folder) / "missing.exe"
        assert build.smoke(missing) is False

        exe = Path(folder) / EXE_NAME
        exe.write_bytes(b"fake")

        with patch(
            "build.subprocess.run", return_value=types.SimpleNamespace(returncode=0)
        ) as mock_run:
            assert build.smoke(exe) is True
            mock_run.assert_called_once_with(
                [str(exe), "--smoke"], timeout=build.SMOKE_TIMEOUT_S, check=False
            )

        with patch("build.subprocess.run", return_value=types.SimpleNamespace(returncode=2)):
            assert build.smoke(exe) is False

        with patch(
            "build.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=str(exe), timeout=1),
        ):
            assert build.smoke(exe) is False


def test_build_rejects_unknown_flags():
    assert build.build(["--unknown"]) == 2


def test_release_assets_includes_win32_when_present():
    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        exe = tmp_path / EXE_NAME
        win32_exe = tmp_path / build.WIN32_EXE_NAME
        manifest_path = tmp_path / MANIFEST_NAME
        x64_payload = b"MZx64-payload"
        win32_payload = b"MZwin32-payload"
        exe.write_bytes(x64_payload)

        assert build.release_assets(tmp_path) == [exe, manifest_path]

        win32_exe.write_bytes(win32_payload)
        assert build.release_assets(tmp_path) == [exe, win32_exe, manifest_path]

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = build.manifest(["--manifest", "--summary", "ok"], output=tmp_path)
        assert rc == 0
        lines = [line.strip() for line in buf.getvalue().splitlines() if line.strip()]
        assert lines == [str(exe), str(win32_exe), str(manifest_path)]
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert data["sha256"] == hashlib.sha256(x64_payload).hexdigest()


def test_build_clean_regular_and_test_flavor(monkeypatch):
    flavor = build.ROOT / f"{build.FLAVOR_MODULE}.py"
    assert not flavor.exists()

    with tempfile.TemporaryDirectory() as folder:
        tmp_dist = Path(folder) / "dist"
        tmp_dist.mkdir()
        win32_file = tmp_dist / build.WIN32_EXE_NAME
        params_file = tmp_dist / "gcode_params.json"
        win32_file.write_bytes(b"win32")
        params_file.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(build, "DIST", tmp_dist)

        seen_calls: list[tuple[list[str], dict]] = []

        def fake_run(args, **kwargs):
            seen_calls.append((list(args), dict(kwargs)))
            assert not flavor.exists()
            return types.SimpleNamespace(returncode=0)

        with patch("build.subprocess.run", side_effect=fake_run):
            with patch("build.smoke", return_value=True):
                assert build.build(["--clean"]) == 0
        assert win32_file.is_file()
        assert params_file.is_file()
        assert "--clean" in seen_calls[0][0]
        assert seen_calls[0][1]["check"] is False

        with patch("build.subprocess.run", side_effect=fake_run):
            with patch("build.smoke", return_value=False):
                assert build.build([]) == 1
        assert win32_file.is_file()
        assert params_file.is_file()

    seen_during_run: list[str] = []

    def test_run(_args, **_kwargs):
        assert flavor.is_file()
        seen_during_run.append(flavor.read_text(encoding="utf-8"))
        return types.SimpleNamespace(returncode=0)

    with patch("build.subprocess.run", side_effect=test_run):
        with patch("build.smoke", return_value=True):
            assert build.build(["--test"]) == 0
    assert seen_during_run == [f'FLAVOR = "{build.TEST_FLAVOR}"\n']
    assert not flavor.exists()

    def failing_run(_args, **_kwargs):
        assert flavor.is_file()
        return types.SimpleNamespace(returncode=1)

    with patch("build.subprocess.run", side_effect=failing_run):
        assert build.build(["--test"]) == 1
    assert not flavor.exists()

    def raising_run(_args, **_kwargs):
        assert flavor.is_file()
        raise RuntimeError("boom")

    with patch("build.subprocess.run", side_effect=raising_run):
        with pytest.raises(RuntimeError, match="boom"):
            build.build(["--test"])
    assert not flavor.exists()
