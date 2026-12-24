"""Тесты для ui.app_update и main(['--smoke'])."""

from __future__ import annotations

import tempfile
import time
import tkinter as tk
from pathlib import Path
from typing import Callable
from unittest.mock import patch

import pytest

import core.config as cfg
import main as app_main
from core.i18n import set_language, t
from core.update import NEW_EXE_NAME, OLD_EXE_NAME, UpdateError, UpdateInfo
from ui import app_update
from ui.app_update import (
    AppUpdater,
    _ProgressDialog,
    ask_update,
    built_exe,
    notify_manual_update,
)


def _sample_info() -> UpdateInfo:
    return UpdateInfo(
        version="6.1",
        sha256="c" * 64,
        notes="Короткое описание",
        exe_url="https://example.invalid/ExcellonToG-Code.exe",
        release_url="https://example.invalid/releases/tag/6.1",
    )


def _wait_until(
    root: tk.Tk, predicate: Callable[[], bool], timeout: float = 1.5
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for condition")


def _wait_ms(root: tk.Tk, ms: int) -> None:
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)


def _walk_widgets(widget: tk.Misc) -> list[tk.Misc]:
    out = [widget]
    for child in widget.winfo_children():
        out.extend(_walk_widgets(child))
    return out


def _find_toplevel(root: tk.Tk) -> tk.Toplevel:
    tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    assert len(tops) == 1
    return tops[0]


def test_built_exe_source_frozen_and_non_windows():
    with tempfile.TemporaryDirectory() as folder:
        fake_exe = Path(folder) / "ExcellonToG-Code.exe"
        with patch.object(app_update.sys, "platform", "win32"):
            with patch.object(app_update.sys, "frozen", False, create=True):
                assert built_exe() is None
            if hasattr(app_update.sys, "frozen"):
                with patch.object(app_update.sys, "frozen", None):
                    assert built_exe() is None
            with patch.object(app_update.sys, "frozen", True, create=True):
                with patch.object(app_update.sys, "executable", str(fake_exe)):
                    assert built_exe() == fake_exe.resolve()

        with patch.object(app_update.sys, "platform", "linux"):
            with patch.object(app_update.sys, "frozen", True, create=True):
                assert built_exe() is None


@pytest.mark.gui
def test_ask_update_dialog_link_buttons_and_no_theme_leak():
    set_language("ru")
    root = tk.Tk()
    root.withdraw()
    try:
        info = _sample_info()
        opened: list[str] = []
        before = len(cfg._themed_widgets)

        def accept() -> None:
            dlg = _find_toplevel(root)
            widgets = _walk_widgets(dlg)
            links = [
                w
                for w in widgets
                if isinstance(w, tk.Label) and w.cget("text") == t("update.more_on_github")
            ]
            assert len(links) == 1
            link_cmd = links[0].bind("<Button-1>")
            assert link_cmd
            import re

            links[0].tk.eval(re.sub(r"%[a-zA-Z#?]", "0", link_cmd))
            btns = [
                w
                for w in widgets
                if isinstance(w, tk.Button) and w.cget("text") == t("update.btn.update")
            ]
            assert len(btns) == 1
            btns[0].invoke()

        root.after(20, accept)
        assert ask_update(root, info, "6.0", open_url=opened.append) is True
        assert opened == [info.release_url]
        assert len(cfg._themed_widgets) == before

        def decline() -> None:
            dlg = _find_toplevel(root)
            btns = [
                w
                for w in _walk_widgets(dlg)
                if isinstance(w, tk.Button) and w.cget("text") == t("update.btn.later")
            ]
            assert len(btns) == 1
            btns[0].invoke()

        root.after(20, decline)
        assert ask_update(root, info, "6.0", open_url=opened.append) is False
        assert len(cfg._themed_widgets) == before
    finally:
        root.destroy()


@pytest.mark.gui
def test_notify_manual_update_dialog_buttons_and_no_theme_leak():
    set_language("ru")
    root = tk.Tk()
    root.withdraw()
    try:
        info = _sample_info()
        opened: list[str] = []
        before = len(cfg._themed_widgets)

        def click_open() -> None:
            dlg = _find_toplevel(root)
            widgets = _walk_widgets(dlg)
            links = [
                w
                for w in widgets
                if isinstance(w, tk.Label) and w.cget("text") == t("update.more_on_github")
            ]
            assert links == []
            btns = [
                w
                for w in widgets
                if isinstance(w, tk.Button) and w.cget("text") == t("update.btn.open_release")
            ]
            assert len(btns) == 1
            btns[0].invoke()

        root.after(20, click_open)
        notify_manual_update(root, info, "6.0", open_url=opened.append)
        assert opened == [info.release_url]
        assert len(cfg._themed_widgets) == before

        opened.clear()
        no_notes_info = UpdateInfo(
            version="6.1",
            sha256="c" * 64,
            notes="",
            exe_url=info.exe_url,
            release_url=info.release_url,
        )

        def click_later() -> None:
            dlg = _find_toplevel(root)
            widgets = _walk_widgets(dlg)
            whats_new = [
                w
                for w in widgets
                if isinstance(w, tk.Label) and w.cget("text") == t("update.whats_new")
            ]
            assert whats_new == []
            btns = [
                w
                for w in widgets
                if isinstance(w, tk.Button) and w.cget("text") == t("update.btn.later")
            ]
            assert len(btns) == 1
            btns[0].invoke()

        root.after(20, click_later)
        notify_manual_update(root, no_notes_info, "6.0", open_url=opened.append)
        assert opened == []
        assert len(cfg._themed_widgets) == before
    finally:
        root.destroy()


@pytest.mark.gui
def test_progress_dialog_modes_and_cleanup():
    set_language("ru")
    root = tk.Tk()
    root.withdraw()
    try:
        before = len(cfg._themed_widgets)
        dlg = _ProgressDialog(root, "6.1")
        assert str(dlg._bar.cget("mode")) == "indeterminate"

        dlg.update_progress(512 * 1024, 0)
        assert dlg._determinate is False
        assert "0.5" in dlg._status.cget("text")

        dlg.update_progress(1024 * 1024, 2 * 1024 * 1024)
        assert dlg._determinate is True
        assert str(dlg._bar.cget("mode")) == "determinate"
        assert float(dlg._bar["maximum"]) == float(2 * 1024 * 1024)
        assert float(dlg._bar["value"]) == float(1024 * 1024)
        assert dlg._status.cget("text") == "1.0 / 2.0 МБ (50%)"

        dlg.update_progress(3 * 1024 * 1024, 2 * 1024 * 1024)
        assert dlg._status.cget("text") == "3.0 / 2.0 МБ (100%)"

        dlg.close()
        assert not dlg._dialog.winfo_exists()
        assert len(cfg._themed_widgets) == before
    finally:
        root.destroy()


@pytest.mark.gui
def test_updater_default_busy_and_can_auto_update():
    root = tk.Tk()
    root.withdraw()
    try:
        with patch("ui.app_update.is_win32_build", return_value=True):
            u_win32 = AppUpdater(root, "6.0", Path("x.exe"))
            assert u_win32._can_auto_update is False
        with patch("ui.app_update.is_win32_build", return_value=False):
            u_x64 = AppUpdater(root, "6.0", Path("x.exe"))
            assert u_x64._can_auto_update is True
            assert u_x64._busy == u_x64._default_busy
            assert u_x64._ask is ask_update
            assert u_x64._inform is app_update._default_inform
            assert u_x64._default_busy() is False
            modal = tk.Toplevel(root)
            modal.grab_set()
            try:
                assert u_x64._default_busy() is True
            finally:
                modal.grab_release()
                modal.destroy()
    finally:
        root.destroy()


@pytest.mark.gui
def test_updater_accept_downloads_replaces_and_quits():
    root = tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp_path = Path(folder)
            exe = tmp_path / "ExcellonToG-Code.exe"
            exe.write_bytes(b"old")
            (tmp_path / OLD_EXE_NAME).write_bytes(b"stale-old")
            (tmp_path / NEW_EXE_NAME).write_bytes(b"stale-new")

            events: list[str] = []
            replaced: list[tuple[Path, str]] = []
            fetched: list[Path] = []
            informs: list[tuple[str, bool]] = []

            def fake_fetch(_info: UpdateInfo, target: Path, progress: object) -> None:
                fetched.append(target)
                assert callable(progress)
                progress(50, 100)
                progress(100, 100)
                target.write_bytes(b"new")

            updater = AppUpdater(
                root,
                "6.0",
                exe,
                busy=lambda: False,
                can_auto_update=True,
                ask=lambda _p, _info, _cur: True,
                inform=lambda _p, _t, msg, ok: informs.append((msg, ok)),
                check_update=lambda _cur: _sample_info(),
                fetch=fake_fetch,
                replace=lambda d, name: replaced.append((d, name)),
                quit_app=lambda: events.append("quit"),
                poll_ms=10,
            )
            updater.start()
            assert updater._active_workers == 1
            assert updater._polling is True
            _wait_until(root, lambda: "quit" in events)

            assert updater._dialog is None
            assert [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)] == []
            assert not (tmp_path / OLD_EXE_NAME).exists()
            assert fetched == [tmp_path / NEW_EXE_NAME]
            assert replaced == [(tmp_path, "ExcellonToG-Code.exe")]
            assert informs and informs[-1][1] is True
    finally:
        root.destroy()


@pytest.mark.gui
def test_updater_skips_when_busy_or_declined_and_stops_when_no_update():
    root = tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp_path = Path(folder)
            asked: list[str] = []
            fetched: list[Path] = []

            def bad_cleanup(_d: Path) -> None:
                raise OSError("locked")

            none_updater = AppUpdater(
                root,
                "6.0",
                tmp_path / "ExcellonToG-Code.exe",
                busy=lambda: False,
                can_auto_update=True,
                check_update=lambda _cur: None,
                cleanup=bad_cleanup,
                poll_ms=10,
            )
            w0 = none_updater.start()
            w0.join(timeout=1.5)
            _wait_until(
                root,
                lambda: none_updater._active_workers == 0 and not none_updater._polling,
            )

            def ask_yes(_p, info, _cur) -> bool:
                asked.append(info.version)
                return True

            def ask_no(_p, info, _cur) -> bool:
                asked.append(info.version)
                return False

            busy_updater = AppUpdater(
                root,
                "6.0",
                tmp_path / "ExcellonToG-Code.exe",
                busy=lambda: True,
                can_auto_update=True,
                ask=ask_yes,
                inform=lambda *_args: None,
                check_update=lambda _cur: _sample_info(),
                fetch=lambda _i, target, _p: fetched.append(target),
                replace=lambda _d, _n: None,
                quit_app=lambda: None,
                poll_ms=10,
            )
            worker = busy_updater.start()
            worker.join(timeout=1.5)
            _wait_ms(root, 60)
            assert asked == []
            assert fetched == []

            decline_updater = AppUpdater(
                root,
                "6.0",
                tmp_path / "ExcellonToG-Code.exe",
                busy=lambda: False,
                can_auto_update=True,
                ask=ask_no,
                inform=lambda *_args: None,
                check_update=lambda _cur: _sample_info(),
                fetch=lambda _i, target, _p: fetched.append(target),
                replace=lambda _d, _n: None,
                quit_app=lambda: None,
                poll_ms=10,
            )
            worker2 = decline_updater.start()
            worker2.join(timeout=1.5)
            _wait_until(root, lambda: len(asked) == 1)
            assert fetched == []
    finally:
        root.destroy()


@pytest.mark.gui
def test_updater_reports_download_error_and_unexpected_exception():
    root = tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp_path = Path(folder)
            informs: list[tuple[str, bool]] = []
            events: list[str] = []

            def fail_fetch(_info: UpdateInfo, _target: Path, _progress: object) -> None:
                raise UpdateError("SHA256 mismatch")

            updater = AppUpdater(
                root,
                "6.0",
                tmp_path / "ExcellonToG-Code.exe",
                busy=lambda: False,
                can_auto_update=True,
                ask=lambda _p, _info, _cur: True,
                inform=lambda _p, _t, msg, ok: informs.append((msg, ok)),
                check_update=lambda _cur: _sample_info(),
                fetch=fail_fetch,
                replace=lambda _d, _n: events.append("replace"),
                quit_app=lambda: events.append("quit"),
                poll_ms=10,
            )
            updater.start()
            _wait_until(root, lambda: len(informs) == 1)
            assert informs[0][1] is False
            assert "SHA256 mismatch" in informs[0][0]
            assert events == []

            def crash_fetch(_info: UpdateInfo, _target: Path, _progress: object) -> None:
                raise RuntimeError("boom")

            updater2 = AppUpdater(
                root,
                "6.0",
                tmp_path / "ExcellonToG-Code.exe",
                busy=lambda: False,
                can_auto_update=True,
                ask=lambda _p, _info, _cur: True,
                inform=lambda _p, _t, msg, ok: informs.append((msg, ok)),
                check_update=lambda _cur: _sample_info(),
                fetch=crash_fetch,
                replace=lambda _d, _n: events.append("replace"),
                quit_app=lambda: events.append("quit"),
                poll_ms=10,
            )
            updater2.start()
            _wait_until(root, lambda: len(informs) == 2)
            assert informs[1][1] is False
            assert "boom" in informs[1][0]
            assert events == []
    finally:
        root.destroy()


@pytest.mark.gui
def test_updater_win32_only_notifies_without_auto_update():
    root = tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp_path = Path(folder)
            notified: list[str] = []
            events: list[str] = []

            def unexpected_ask(_p, _info, _cur) -> bool:
                events.append("ask")
                return True

            updater = AppUpdater(
                root,
                "6.0",
                tmp_path / "ExcellonToG-Code-win32.exe",
                busy=lambda: False,
                can_auto_update=False,
                ask=unexpected_ask,
                notify_manual=lambda _p, info, _cur: notified.append(info.version),
                inform=lambda *_args: events.append("inform"),
                check_update=lambda _cur: _sample_info(),
                fetch=lambda *_args: events.append("fetch"),
                replace=lambda *_args: events.append("replace"),
                quit_app=lambda: events.append("quit"),
                poll_ms=10,
            )
            worker = updater.start()
            worker.join(timeout=1.5)
            _wait_until(root, lambda: notified == ["6.1"])
            assert events == []
    finally:
        root.destroy()


@pytest.mark.gui
def test_main_smoke_returns_zero_and_two_on_mismatch(monkeypatch):
    """Проверка main(['--smoke']) изолированно от глобального состояния других тестов."""
    # В общем прогоне tests/test_transforms.py оставляет cfg.scale_factor = 0.
    monkeypatch.setattr(cfg, "scale_factor", 10.0)
    monkeypatch.setattr(cfg, "viz_mode", False)
    assert app_main.main(["--smoke"]) == 0

    monkeypatch.setattr(app_main, "LABEL", "NO-SUCH-LABEL")
    assert app_main.main(["--smoke"]) == 2
