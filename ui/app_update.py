"""Фоновая проверка и диалоги автообновления для собранного ExcellonToG-Code.exe."""

from __future__ import annotations

import contextlib
import logging
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk
from typing import Any, Callable, Union

import core.config as cfg
from core.i18n import t
from core.update import (
    NEW_EXE_NAME,
    UpdateError,
    UpdateInfo,
    check,
    cleanup_old_files,
    download,
    is_win32_build,
    start_replacement,
)
from ui import themed_messagebox as messagebox

__all__ = [
    "AppUpdater",
    "ask_update",
    "built_exe",
    "notify_manual_update",
]

logger = logging.getLogger(__name__)


def built_exe() -> Path | None:
    """Путь к запущенному exe для замороженной сборки Windows, иначе None."""
    if sys.platform != "win32":
        return None
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve()


def _center_on_parent(dialog: tk.Toplevel, parent: tk.Misc | None) -> None:
    dialog.update_idletasks()
    if parent is None:
        return
    try:
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        dw = dialog.winfo_width()
        dh = dialog.winfo_height()
        x = max(0, px + (pw - dw) // 2)
        y = max(0, py + (ph - dh) // 2)
        dialog.geometry(f"+{x}+{y}")
    except tk.TclError:
        pass


def _track_widget(tracked: list[tk.Misc], widget: tk.Misc, **role_map: str) -> tk.Misc:
    cfg.register_themed_widget(widget, **role_map)
    tracked.append(widget)
    return widget


def _untrack_all(tracked: list[tk.Misc]) -> None:
    for widget in tracked:
        cfg.unregister_themed_widget(widget)
    tracked.clear()


ParentWindow = Union[tk.Tk, tk.Toplevel]


def _build_update_dialog(
    parent: ParentWindow,
    info: UpdateInfo,
    current: str,
    *,
    hint_key: str,
    include_github_link: bool,
    open_url: Callable[[str], Any],
) -> tuple[tk.Toplevel, tk.Frame, list[tk.Misc]]:
    tracked: list[tk.Misc] = []
    dialog = tk.Toplevel(parent)
    dialog.title(t("update.title"))
    dialog.resizable(False, False)
    dialog.transient(parent)
    dialog.grab_set()
    _track_widget(tracked, dialog, bg="panel_bg")

    body = tk.Frame(dialog)
    _track_widget(tracked, body, bg="panel_bg")
    body.pack(fill="both", expand=True, padx=20, pady=(18, 10))

    header = tk.Label(
        body,
        text=t("update.available", version=info.version, current=current),
        font=("Arial", 10, "bold"),
        justify="left",
        anchor="w",
        wraplength=460,
    )
    _track_widget(tracked, header, bg="panel_bg", fg="panel_fg")
    header.pack(fill="x", pady=(0, 8))

    if info.notes:
        notes_title = tk.Label(
            body,
            text=t("update.whats_new"),
            font=("Arial", 9, "bold"),
            justify="left",
            anchor="w",
        )
        _track_widget(tracked, notes_title, bg="panel_bg", fg="panel_fg")
        notes_title.pack(fill="x", pady=(0, 2))

        notes_lbl = tk.Label(
            body,
            text=info.notes,
            justify="left",
            anchor="w",
            wraplength=460,
        )
        _track_widget(tracked, notes_lbl, bg="panel_bg", fg="panel_fg")
        notes_lbl.pack(fill="x", pady=(0, 8))

    if include_github_link:
        link = tk.Label(
            body,
            text=t("update.more_on_github"),
            font=("Arial", 9, "underline"),
            cursor="hand2",
            anchor="w",
        )
        _track_widget(tracked, link, bg="panel_bg", fg="link_fg")
        link.bind("<Button-1>", lambda _e: open_url(info.release_url))
        link.pack(anchor="w", pady=(0, 10))

    hint = tk.Label(
        body,
        text=t(hint_key),
        justify="left",
        anchor="w",
        wraplength=460,
    )
    _track_widget(tracked, hint, bg="panel_bg", fg="text_status")
    hint.pack(fill="x", pady=(0, 6))

    btn_frame = tk.Frame(dialog)
    _track_widget(tracked, btn_frame, bg="panel_bg")
    btn_frame.pack(fill="x", padx=20, pady=(4, 18))

    return dialog, btn_frame, tracked


def ask_update(
    parent: ParentWindow,
    info: UpdateInfo,
    current: str,
    *,
    open_url: Callable[[str], Any] = webbrowser.open,
) -> bool:
    """Компактный модальный диалог с кнопками «Обновить» и «Позже»."""
    result = [False]
    dialog, btn_frame, tracked = _build_update_dialog(
        parent,
        info,
        current,
        hint_key="update.hint.auto",
        include_github_link=True,
        open_url=open_url,
    )

    def close(value: bool) -> None:
        result[0] = value
        _untrack_all(tracked)
        dialog.destroy()

    later_btn = tk.Button(
        btn_frame, text=t("update.btn.later"), width=12, command=lambda: close(False)
    )
    _track_widget(tracked, later_btn, bg="btn_bg", fg="btn_fg")
    later_btn.pack(side="right", padx=(6, 0))

    update_btn = tk.Button(
        btn_frame, text=t("update.btn.update"), width=12, command=lambda: close(True)
    )
    _track_widget(tracked, update_btn, bg="btn_bg", fg="btn_fg")
    update_btn.pack(side="right")

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
    dialog.bind("<Return>", lambda _e: close(True))
    dialog.bind("<Escape>", lambda _e: close(False))

    _center_on_parent(dialog, parent)
    cfg.apply_window_theme(dialog)
    dialog.wait_window()
    return result[0]


def notify_manual_update(
    parent: ParentWindow,
    info: UpdateInfo,
    current: str,
    *,
    open_url: Callable[[str], Any] = webbrowser.open,
) -> None:
    """Уведомление для 32-битной сборки (Windows 7) со ссылкой на релиз."""
    dialog, btn_frame, tracked = _build_update_dialog(
        parent,
        info,
        current,
        hint_key="update.hint.win32",
        include_github_link=False,
        open_url=open_url,
    )

    def close() -> None:
        _untrack_all(tracked)
        dialog.destroy()

    def open_and_close() -> None:
        open_url(info.release_url)
        close()

    later_btn = tk.Button(
        btn_frame, text=t("update.btn.later"), width=12, command=close
    )
    _track_widget(tracked, later_btn, bg="btn_bg", fg="btn_fg")
    later_btn.pack(side="right", padx=(6, 0))

    open_btn = tk.Button(
        btn_frame, text=t("update.btn.open_release"), command=open_and_close
    )
    _track_widget(tracked, open_btn, bg="btn_bg", fg="btn_fg")
    open_btn.pack(side="right")

    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Return>", lambda _e: open_and_close())
    dialog.bind("<Escape>", lambda _e: close())

    _center_on_parent(dialog, parent)
    cfg.apply_window_theme(dialog)
    dialog.wait_window()


class _ProgressDialog:
    """Компактное модальное окно прогресса скачивания обновления."""

    def __init__(self, parent: ParentWindow, version: str) -> None:
        self._tracked: list[tk.Misc] = []
        self._dialog = tk.Toplevel(parent)
        self._dialog.title(t("update.title"))
        self._dialog.resizable(False, False)
        self._dialog.transient(parent)
        self._dialog.grab_set()
        self._dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        _track_widget(self._tracked, self._dialog, bg="panel_bg")

        body = tk.Frame(self._dialog)
        _track_widget(self._tracked, body, bg="panel_bg")
        body.pack(fill="both", expand=True, padx=20, pady=18)

        label = tk.Label(
            body,
            text=t("update.downloading", version=version),
            anchor="w",
            justify="left",
        )
        _track_widget(self._tracked, label, bg="panel_bg", fg="panel_fg")
        label.pack(fill="x", pady=(0, 8))

        self._bar = ttk.Progressbar(
            body, orient="horizontal", length=340, mode="indeterminate"
        )
        self._bar.pack(fill="x", pady=(0, 6))
        self._bar.start(12)
        self._determinate = False

        self._status = tk.Label(body, text="", anchor="w")
        _track_widget(self._tracked, self._status, bg="panel_bg", fg="text_status")
        self._status.pack(fill="x")

        _center_on_parent(self._dialog, parent)
        cfg.apply_window_theme(self._dialog)

    def update_progress(self, done: int, total: int) -> None:
        done_mb = done / (1024 * 1024)
        if total > 0:
            if not self._determinate:
                self._bar.stop()
                self._bar.config(mode="determinate", maximum=total)
                self._determinate = True
            self._bar["value"] = min(done, total)
            total_mb = total / (1024 * 1024)
            percent = min(100, int(done * 100 / total))
            self._status.config(
                text=t(
                    "update.progress_mb",
                    done=done_mb,
                    total=total_mb,
                    percent=percent,
                )
            )
        else:
            self._status.config(text=t("update.progress_done_mb", done=done_mb))

    def close(self) -> None:
        with contextlib.suppress(tk.TclError):
            self._bar.stop()
        _untrack_all(self._tracked)
        with contextlib.suppress(tk.TclError):
            self._dialog.destroy()


def _default_inform(parent: ParentWindow, title: str, message: str, ok: bool) -> None:
    func = messagebox.showinfo if ok else messagebox.showwarning
    func(title, message, parent=parent)


class AppUpdater:
    """Фоновая проверка при старте, скачивание с прогрессом и выход для замены exe."""

    def __init__(
        self,
        parent: ParentWindow,
        current: str,
        exe: Path,
        *,
        busy: Callable[[], bool] | None = None,
        can_auto_update: bool | None = None,
        ask: Callable[[ParentWindow, UpdateInfo, str], bool] | None = None,
        notify_manual: Callable[[ParentWindow, UpdateInfo, str], None] | None = None,
        inform: Callable[[ParentWindow, str, str, bool], None] | None = None,
        check_update: Callable[[str], UpdateInfo | None] = check,
        fetch: Callable[..., None] = download,
        replace: Callable[[Path, str], Any] = start_replacement,
        cleanup: Callable[[Path], None] = cleanup_old_files,
        quit_app: Callable[[], None] | None = None,
        poll_ms: int = 50,
    ) -> None:
        self._parent = parent
        self._current = current
        self._exe = exe
        self._busy = busy if busy is not None else self._default_busy
        self._can_auto_update = (
            (not is_win32_build()) if can_auto_update is None else can_auto_update
        )
        self._ask = ask if ask is not None else ask_update
        self._notify_manual = (
            notify_manual if notify_manual is not None else notify_manual_update
        )
        self._inform = inform if inform is not None else _default_inform
        self._check = check_update
        self._fetch = fetch
        self._replace = replace
        self._cleanup = cleanup
        self._quit = quit_app if quit_app is not None else parent.destroy
        self._poll_ms = poll_ms

        self._events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self._dialog: _ProgressDialog | None = None
        self._active_workers = 0
        self._polling = False

    def _default_busy(self) -> bool:
        try:
            return self._parent.grab_current() is not None
        except tk.TclError:
            return True

    def start(self) -> threading.Thread:
        """Очистить старые временные файлы и запустить фоновую проверку."""
        try:
            self._cleanup(self._exe.parent)
        except Exception as error:
            logger.debug("очистка старых файлов обновления: %s", error)
        self._active_workers += 1
        worker = threading.Thread(
            target=self._look, name="excellon-update-check", daemon=True
        )
        worker.start()
        self._schedule_poll()
        return worker

    def _schedule_poll(self) -> None:
        if self._polling:
            return
        self._polling = True
        try:
            self._parent.after(self._poll_ms, self._poll)
        except tk.TclError:
            self._polling = False

    def _look(self) -> None:
        try:
            info = self._check(self._current)
        except Exception:
            logger.exception("проверка обновления программы")
            info = None
        if info is not None:
            logger.info("доступна версия %s (у нас %s)", info.version, self._current)
            self._events.put(("found", info))
        self._events.put(("worker_done",))

    def _work(self, info: UpdateInfo) -> None:
        target = self._exe.with_name(NEW_EXE_NAME)
        result: Any
        try:
            self._fetch(
                info,
                target,
                lambda done, total: self._events.put(("progress", done, total)),
            )
            result = info
        except UpdateError as error:
            result = str(error)
        except Exception as error:
            logger.exception("обновление программы")
            result = str(error)
        self._events.put(("done", result))
        self._events.put(("worker_done",))

    def _poll(self) -> None:
        self._polling = False
        try:
            if not self._parent.winfo_exists():
                return
        except tk.TclError:
            return

        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "worker_done":
                self._active_workers = max(0, self._active_workers - 1)
            elif kind == "found":
                self._on_found(event[1])
            elif kind == "progress":
                if self._dialog is not None:
                    self._dialog.update_progress(event[1], event[2])
            elif kind == "done":
                self._on_done(event[1])

        if self._active_workers > 0 or not self._events.empty():
            self._schedule_poll()

    def _on_found(self, info: UpdateInfo) -> None:
        if self._busy():
            logger.info(
                "обновление %s не предложено: открыто модальное окно", info.version
            )
            return
        if not self._can_auto_update:
            self._notify_manual(self._parent, info, self._current)
            return
        if not self._ask(self._parent, info, self._current):
            return
        self._dialog = _ProgressDialog(self._parent, info.version)
        self._active_workers += 1
        threading.Thread(
            target=self._work,
            args=(info,),
            name="excellon-update-download",
            daemon=True,
        ).start()
        self._schedule_poll()

    def _on_done(self, result: Any) -> None:
        if self._dialog is not None:
            self._dialog.close()
            self._dialog = None
        if not isinstance(result, UpdateInfo):
            self._inform(
                self._parent,
                t("update.title"),
                t("update.failed", error=result),
                False,
            )
            return
        self._inform(
            self._parent,
            t("update.title"),
            t("update.ready", version=result.version),
            True,
        )
        self._replace(self._exe.parent, self._exe.name)
        self._quit()
