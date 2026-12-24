"""Офлайн-тесты для core.update и локализации update.*."""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import subprocess
import tempfile
import types
from pathlib import Path
from typing import IO, Any, cast
from unittest.mock import patch

import pytest

from core import update
from core.i18n import set_language
from core.update import (
    DIR_VARIABLE,
    EXE_NAME,
    EXE_VARIABLE,
    MANIFEST_NAME,
    NEW_EXE_NAME,
    OLD_EXE_NAME,
    UpdateError,
    UpdateInfo,
    check,
    check_notes_version,
    cleanup_old_files,
    download,
    extract_summary,
    is_newer,
    is_win32_build,
    latest_url,
    manifest_json,
    parse_version,
    release_page_url,
    replace_script,
    start_replacement,
    tls_context,
)


class _FakeResponse(io.BytesIO):
    def __init__(self, payload: bytes, headers: dict[str, str] | None = None) -> None:
        super().__init__(payload)
        self.headers = (
            headers if headers is not None else {"Content-Length": str(len(payload))}
        )

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


def test_is_win32_build():
    with patch("core.update.struct.calcsize", return_value=4):
        assert is_win32_build() is True
    with patch("core.update.struct.calcsize", return_value=8):
        assert is_win32_build() is False


def test_tls_context_with_and_without_certifi():
    sentinel = object()
    with patch("core.update.ssl.create_default_context", return_value=sentinel) as mock_ctx:
        assert tls_context() is sentinel
        assert mock_ctx.call_count == 1
        assert "cafile" in mock_ctx.call_args.kwargs

    real_import = builtins.__import__

    def no_certifi(name, *args, **kwargs):
        if name == "certifi":
            raise ImportError("no certifi")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=no_certifi):
        with patch(
            "core.update.ssl.create_default_context", return_value=sentinel
        ) as mock_ctx:
            assert tls_context() is sentinel
            mock_ctx.assert_called_once_with()


def test_open_sets_user_agent_timeout_and_context():
    fake_ctx = object()
    fake_resp = _FakeResponse(b"ok")
    captured: dict[str, Any] = {}

    def fake_urlopen(request, timeout, context):
        captured["request"] = request
        captured["timeout"] = timeout
        captured["context"] = context
        return fake_resp

    with patch("core.update.tls_context", return_value=fake_ctx):
        with patch("core.update.urllib.request.urlopen", side_effect=fake_urlopen):
            resp = update._open("https://example.invalid/latest.json", 7.5)

    assert resp is fake_resp
    assert captured["request"].get_header("User-agent") == "ExcellonToG-Code-updater"
    assert captured["timeout"] == 7.5
    assert captured["context"] is fake_ctx


def test_parse_version_and_is_newer():
    assert parse_version("5.9") == (5, 9, 0)
    assert parse_version("6.0.1") == (6, 0, 1)
    assert parse_version(" 6.0 ") == (6, 0, 0)
    assert parse_version("v6.0") is None
    assert parse_version("6") is None
    assert parse_version("1.2.3.4") is None
    assert parse_version("6.x") is None
    assert parse_version(None) is None  # type: ignore[arg-type]
    assert parse_version(123) is None  # type: ignore[arg-type]

    assert is_newer("6.0", "5.9")
    assert is_newer("6.0.1", "6.0")
    assert is_newer("10.0", "9.9")
    assert is_newer("6.10", "6.2")
    assert not is_newer("6.0.0", "6.0")
    assert not is_newer("5.9", "6.0")
    assert not is_newer("bad", "6.0")
    assert not is_newer("6.0", "bad")


def test_extract_summary_release_notes_format():
    md = (
        "\n\n"
        "# ExcellonToG-Code v6.0 — Декабрь 2026\r\n"
        "\r\n"
        "Короткое описание **важного** и **второго** релиза.   \r\n"
        "\r\n\r\n\r\n"
        "**Обновление бесшовное:** `gcode_params.json` и `tool_base.json` обновятся сами.\r\n"
        "\r\n"
        "---\r\n"
        "\r\n"
        "## Подробности\r\n"
        "Этот текст не должен попасть в выжимку.\r\n"
    )
    assert extract_summary(md) == (
        "Короткое описание важного и второго релиза.\n\n"
        "Обновление бесшовное: gcode_params.json и tool_base.json обновятся сами."
    )


def test_extract_summary_edge_cases():
    assert extract_summary("") == ""
    assert extract_summary("   \n  \n") == ""
    assert extract_summary("Первый абзац\n---\nЛишнее") == "Первый абзац"
    assert extract_summary("# Заголовок\nТело\n***\nЛишнее") == "Тело"
    assert extract_summary("# Заголовок\nТело\n___\nЛишнее") == "Тело"

    md = (
        "# Release 6.0\n"
        "> Подробности в [документации](https://example.invalid/docs) и __файле__.\n"
        "## Раздел\n"
        "Лишнее.\n"
    )
    assert extract_summary(md) == "Подробности в документации и файле."


def test_check_notes_version():
    assert check_notes_version("# ExcellonToG-Code v6.0 — Декабрь 2026\n", "6.0")
    assert check_notes_version("\n\n# ExcellonToG-Code 6.0\n", "6.0")
    assert not check_notes_version("# ExcellonToG-Code v5.9 — Октябрь 2026\n", "6.0")
    assert not check_notes_version("# ExcellonToG-Code v5.9\nv6.0\n", "6.0")
    assert not check_notes_version("# ExcellonToG-Code v6.0.1 — Патч\n", "6.0")
    assert not check_notes_version("# ExcellonToG-Code v16.0\n", "6.0")
    assert not check_notes_version("# ExcellonToG-Code v6.0\n", "")
    assert not check_notes_version("   \n\n", "6.0")


def test_manifest_json_validates_and_formats():
    digest = "a" * 64
    raw = manifest_json("6.0", digest, "Автообновление")
    assert "Автообновление" in raw
    assert '\n  "version":' in raw
    assert json.loads(raw) == {
        "version": "6.0",
        "sha256": digest,
        "notes": "Автообновление",
    }

    with pytest.raises(ValueError, match="версии"):
        manifest_json("bad", digest, "")
    with pytest.raises(ValueError, match="SHA256"):
        manifest_json("6.0", "short", "")
    with pytest.raises(ValueError, match="SHA256"):
        manifest_json("6.0", "A" * 64, "")


def test_check_returns_info_only_when_newer_and_valid():
    digest = "b" * 64
    seen: list[tuple[str, float]] = []

    def make_opener(raw: bytes):
        def _opener(url: str, timeout: float) -> io.BytesIO:
            seen.append((url, timeout))
            return _FakeResponse(raw)

        return _opener

    payload = json.dumps(
        {"version": "6.0", "sha256": digest.upper(), "notes": "Что нового"}
    ).encode("utf-8")
    info = check("5.9", opener=make_opener(payload), repository="org/repo", timeout=9.0)
    assert info is not None
    assert info.version == "6.0"
    assert info.sha256 == digest
    assert info.notes == "Что нового"
    assert info.exe_url == latest_url(EXE_NAME, "org/repo")
    assert info.release_url == release_page_url("6.0", "org/repo")
    assert seen == [(latest_url(MANIFEST_NAME, "org/repo"), 9.0)]

    no_notes = json.dumps({"version": "6.0", "sha256": digest}).encode("utf-8")
    info_no_notes = check("5.9", opener=make_opener(no_notes))
    assert info_no_notes is not None and info_no_notes.notes == ""

    assert check("6.0", opener=make_opener(payload)) is None
    assert check("6.1", opener=make_opener(payload)) is None

    def fail_opener(_url: str, _timeout: float) -> io.BytesIO:
        raise OSError("offline")

    assert check("5.9", opener=fail_opener) is None
    assert check("5.9", opener=make_opener(b"{bad")) is None
    assert check("5.9", opener=make_opener(b"[]")) is None
    assert check("5.9", opener=make_opener(b'{"version":"bad"}')) is None
    assert (
        check("5.9", opener=make_opener(b'{"version":"6.0","sha256":"short"}')) is None
    )


def test_download_verifies_sha256_chunks_and_cleans_up_on_error():
    set_language("ru")
    body = b"MZ" + b"x" * (150 * 1024)
    digest = hashlib.sha256(body).hexdigest()
    info = UpdateInfo(
        version="6.0",
        sha256=digest,
        notes="",
        exe_url="https://example.invalid/ExcellonToG-Code.exe",
        release_url="https://example.invalid/releases/tag/6.0",
    )

    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        target = tmp_path / NEW_EXE_NAME
        ticks: list[tuple[int, int]] = []
        seen_timeout: list[float] = []

        def ok_opener(_u: str, timeout: float) -> io.BytesIO:
            seen_timeout.append(timeout)
            return _FakeResponse(body)

        download(
            info,
            target,
            progress=lambda d, total: ticks.append((d, total)),
            opener=ok_opener,
            timeout=12.0,
        )
        assert seen_timeout == [12.0]
        assert target.read_bytes() == body
        assert len(ticks) >= 3
        assert ticks[-1] == (len(body), len(body))

        no_cl_target = tmp_path / "no_cl.exe"
        no_cl_ticks: list[tuple[int, int]] = []
        download(
            info,
            no_cl_target,
            progress=lambda d, total: no_cl_ticks.append((d, total)),
            opener=lambda _u, _t: _FakeResponse(body, headers={}),
        )
        assert no_cl_ticks[-1] == (len(body), 0)

        no_prog_target = tmp_path / "no_prog.exe"
        download(
            info,
            no_prog_target,
            progress=None,
            opener=lambda _u, _t: _FakeResponse(body),
        )
        assert no_prog_target.read_bytes() == body

        bad_target = tmp_path / "bad.exe"
        with pytest.raises(UpdateError, match="SHA256"):
            download(
                info,
                bad_target,
                opener=lambda _u, _t: _FakeResponse(b"corrupted"),
            )
        assert not bad_target.exists()

        class _PartialFailResponse:
            headers = {"Content-Length": "100"}

            def __init__(self) -> None:
                self._calls = 0

            def read(self, _n: int) -> bytes:
                self._calls += 1
                if self._calls == 1:
                    return b"part"
                raise OSError("network dropped")

            def __enter__(self) -> _PartialFailResponse:
                return self

            def __exit__(self, *_args: object) -> None:
                pass

        err_target = tmp_path / "err.exe"
        with pytest.raises(UpdateError, match="не удалось"):
            download(
                info,
                err_target,
                opener=lambda _u, _t: cast(IO[bytes], _PartialFailResponse()),
            )
        assert not err_target.exists()


def test_cleanup_old_files_removes_only_temp_exes_and_ignores_errors():
    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        # Empty folder should not fail.
        cleanup_old_files(tmp_path)

        main_exe = tmp_path / EXE_NAME
        old_exe = tmp_path / OLD_EXE_NAME
        new_exe = tmp_path / NEW_EXE_NAME
        main_exe.write_bytes(b"main")
        old_exe.write_bytes(b"old")
        new_exe.write_bytes(b"new")

        cleanup_old_files(tmp_path)

        assert main_exe.exists()
        assert not old_exe.exists()
        assert not new_exe.exists()

        old_exe.write_bytes(b"locked")
        with patch.object(Path, "unlink", side_effect=OSError("locked")):
            cleanup_old_files(tmp_path)


def test_replace_script_and_start_replacement():
    script = replace_script()
    script.encode("ascii")
    assert "\r\n" in script
    assert "cd /d " in script
    assert f"%{DIR_VARIABLE}%" in script
    assert f"%{EXE_VARIABLE}%" in script
    assert OLD_EXE_NAME in script
    assert NEW_EXE_NAME in script
    assert "geq 60" in script
    assert "if errorlevel 1 move /Y" in script
    assert 'del "%~f0"' in script
    assert "\nstart " not in script.lower()

    calls: list[dict[str, Any]] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> object:
        calls.append({"cmd": cmd, **kwargs})
        return types.SimpleNamespace(pid=1234)

    with tempfile.TemporaryDirectory() as folder:
        with patch("core.update.subprocess.Popen", side_effect=fake_popen):
            bat_dir = Path(folder) / "Папка с пробелом"
            bat_dir.mkdir()
            bat_path = start_replacement(bat_dir, "Мой Excellon.exe")
            try:
                assert bat_path.exists()
                assert len(calls) == 1
                assert calls[0]["cmd"][:2] == ["cmd", "/c"]
                assert calls[0]["cwd"] == bat_dir
                assert calls[0]["close_fds"] is True
                expected_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                )
                assert calls[0]["creationflags"] == expected_flags
                assert calls[0]["env"][DIR_VARIABLE] == str(bat_dir)
                assert calls[0]["env"][EXE_VARIABLE] == "Мой Excellon.exe"
            finally:
                bat_path.unlink(missing_ok=True)

    with tempfile.TemporaryDirectory() as folder:
        bat_file = Path(folder) / "fail.bat"
        bat_file.write_text("", encoding="ascii")
        with patch("core.update.tempfile.mkstemp", return_value=(123, str(bat_file))):
            with patch("core.update.os.fdopen", side_effect=OSError("disk full")):
                with pytest.raises(OSError, match="disk full"):
                    start_replacement(Path(folder))
        assert not bat_file.exists()


def test_i18n_update_keys_parity():
    root = Path(__file__).resolve().parent.parent
    ru = json.loads((root / "i18n" / "strings_ru.json").read_text(encoding="utf-8"))
    en = json.loads((root / "i18n" / "strings_en.json").read_text(encoding="utf-8"))
    ru_keys = {k for k in ru if k.startswith("update.")}
    en_keys = {k for k in en if k.startswith("update.")}
    assert ru_keys
    assert ru_keys == en_keys
