"""Автообновление приложения ExcellonToG-Code через GitHub Releases."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import ssl
import struct
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Callable

from core.i18n import t

__all__ = [
    "CHECK_TIMEOUT_S",
    "DIR_VARIABLE",
    "DOWNLOAD_TIMEOUT_S",
    "EXE_NAME",
    "EXE_VARIABLE",
    "MANIFEST_NAME",
    "NEW_EXE_NAME",
    "OLD_EXE_NAME",
    "REPOSITORY",
    "UpdateError",
    "UpdateInfo",
    "check",
    "check_notes_version",
    "cleanup_old_files",
    "download",
    "extract_summary",
    "is_newer",
    "is_win32_build",
    "latest_url",
    "manifest_json",
    "parse_version",
    "release_page_url",
    "replace_script",
    "start_replacement",
    "tls_context",
]

logger = logging.getLogger(__name__)

REPOSITORY = "PavelSirotkin/ExcellonToG-Code"
MANIFEST_NAME = "latest.json"
EXE_NAME = "ExcellonToG-Code.exe"
NEW_EXE_NAME = "ExcellonToG-Code.new.exe"
OLD_EXE_NAME = "ExcellonToG-Code.old.exe"

DIR_VARIABLE = "EXCELLON_UPDATE_DIR"
EXE_VARIABLE = "EXCELLON_UPDATE_EXE"

CHECK_TIMEOUT_S = 5.0
DOWNLOAD_TIMEOUT_S = 30.0

_VERSION = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_HR_LINE = re.compile(r"^\s*([-*_])\1{2,}\s*$")
_SUBHEADER = re.compile(r"^\s*#{2,}\s+")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_BOLD_STAR = re.compile(r"\*\*([^*]+)\*\*")
_MD_BOLD_UNDER = re.compile(r"__([^_]+)__")
_MD_CODE = re.compile(r"`([^`]+)`")
_MD_QUOTE = re.compile(r"^\s*>\s?")

Opener = Callable[[str, float], IO[bytes]]


class UpdateError(Exception):
    """Ошибка обновления с текстом, пригодным для показа пользователю."""


@dataclass(frozen=True)
class UpdateInfo:
    """Метаданные доступного релиза."""

    version: str
    sha256: str
    notes: str
    exe_url: str
    release_url: str


def is_win32_build() -> bool:
    """True для 32-битного интерпретатора/сборки (Windows 7 win32)."""
    return struct.calcsize("P") == 4


def latest_url(name: str, repository: str = REPOSITORY) -> str:
    """Прямая ссылка на ассет самого свежего релиза на GitHub."""
    return f"https://github.com/{repository}/releases/latest/download/{name}"


def release_page_url(version: str, repository: str = REPOSITORY) -> str:
    """Ссылка на веб-страницу конкретного релиза (тега) на GitHub."""
    return f"https://github.com/{repository}/releases/tag/{version}"


def parse_version(text: str) -> tuple[int, int, int] | None:
    """«5.9» -> (5, 9, 0), «6.0.1» -> (6, 0, 1); остальное -> None."""
    found = _VERSION.match(text.strip()) if isinstance(text, str) else None
    if found is None:
        return None
    major_s, minor_s, patch_s = found.groups()
    return (int(major_s), int(minor_s), int(patch_s) if patch_s is not None else 0)


def is_newer(remote: str, local: str) -> bool:
    """Строго новее. Неразборная версия с любой стороны -> False."""
    theirs, ours = parse_version(remote), parse_version(local)
    return theirs is not None and ours is not None and theirs > ours


def _strip_inline_markdown(line: str) -> str:
    line = _MD_QUOTE.sub("", line)
    line = _MD_LINK.sub(r"\1", line)
    line = _MD_BOLD_STAR.sub(r"\1", line)
    line = _MD_BOLD_UNDER.sub(r"\1", line)
    line = _MD_CODE.sub(r"\1", line)
    return line.rstrip()


def extract_summary(markdown: str) -> str:
    """Извлечь компактную выжимку из начала RELEASE_NOTES.md.

    Берёт текст между заголовком `# ...` и первым разделителем `---`
    (или первым подзаголовком `##`), очищая инлайн-разметку Markdown.
    """
    normalized = markdown.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and lines[idx].lstrip().startswith("#"):
        idx += 1

    collected = []
    for line in lines[idx:]:
        if _HR_LINE.match(line) or _SUBHEADER.match(line):
            break
        collected.append(_strip_inline_markdown(line))

    text = "\n".join(collected)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def check_notes_version(markdown: str, version: str) -> bool:
    """Проверить, что первая непустая строка RELEASE_NOTES.md содержит версию."""
    ver = version.strip()
    if not ver:
        return False
    first_line = ""
    for line in markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip():
            first_line = line
            break
    if not first_line:
        return False
    pattern = re.compile(r"(?<!\d)v?" + re.escape(ver) + r"(?![\d.])")
    return pattern.search(first_line) is not None


def manifest_json(version: str, sha256: str, notes: str) -> str:
    """Сформировать текст `latest.json` для публикации релиза."""
    if parse_version(version) is None:
        raise ValueError(f"некорректный формат версии: {version!r}")
    if not _SHA256.match(sha256):
        raise ValueError(f"SHA256 {sha256!r}: требуется 64 hex-символа в нижнем регистре")
    data = {"version": version, "sha256": sha256, "notes": notes}
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def tls_context() -> ssl.SSLContext:
    """Контекст TLS с корневыми сертификатами из `certifi` (или системными)."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _open(url: str, timeout: float) -> IO[bytes]:
    request = urllib.request.Request(
        url, headers={"User-Agent": "ExcellonToG-Code-updater"}
    )
    response: IO[bytes] = urllib.request.urlopen(
        request, timeout=timeout, context=tls_context()
    )
    return response


def check(
    current: str,
    *,
    opener: Opener = _open,
    repository: str = REPOSITORY,
    timeout: float = CHECK_TIMEOUT_S,
) -> UpdateInfo | None:
    """Вернуть метаданные релиза, если он новее `current`; иначе None.

    Сетевые ошибки, таймауты и битый манифест тихо возвращают None.
    """
    try:
        with opener(latest_url(MANIFEST_NAME, repository), timeout) as response:
            data: Any = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        logger.info("проверка обновления не удалась: %s", error)
        return None
    if not isinstance(data, dict):
        logger.warning("манифест обновления не словарь: %r", data)
        return None
    version = str(data.get("version", "")).strip()
    sha256 = str(data.get("sha256", "")).strip().lower()
    if parse_version(version) is None or not _SHA256.match(sha256):
        logger.warning(
            "манифест обновления негоден: версия %r, sha256 %r", version, sha256
        )
        return None
    if not is_newer(version, current):
        return None
    return UpdateInfo(
        version=version,
        sha256=sha256,
        notes=str(data.get("notes", "")).strip(),
        exe_url=latest_url(EXE_NAME, repository),
        release_url=release_page_url(version, repository),
    )


def download(
    info: UpdateInfo,
    target: Path,
    progress: Callable[[int, int], None] | None = None,
    *,
    opener: Opener = _open,
    timeout: float = DOWNLOAD_TIMEOUT_S,
) -> None:
    """Скачать exe в `target` и проверить SHA-256; при ошибке удалить файл."""
    digest = hashlib.sha256()
    try:
        with opener(info.exe_url, timeout) as response, target.open("wb") as out:
            headers = getattr(response, "headers", {})
            total = int(headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
    except Exception as error:
        target.unlink(missing_ok=True)
        raise UpdateError(t("update.err.download", exe=EXE_NAME, error=error)) from error
    if digest.hexdigest() != info.sha256:
        target.unlink(missing_ok=True)
        raise UpdateError(t("update.err.sha256", exe=EXE_NAME))


def cleanup_old_files(directory: Path) -> None:
    """Удалить оставшиеся от прошлого обновления `.old.exe` и `.new.exe`."""
    for name in (OLD_EXE_NAME, NEW_EXE_NAME):
        path = directory / name
        try:
            if path.exists():
                path.unlink()
        except OSError as error:
            logger.debug("не удалось удалить %s: %s", path, error)


def replace_script() -> str:
    """Чистый ASCII CRLF `.bat`-скрипт для безопасной замены exe после выхода."""
    folder = f"%{DIR_VARIABLE}%"
    exe = f"%{EXE_VARIABLE}%"
    lines = [
        "@echo off",
        f'cd /d "{folder}" || goto end',
        "set /a tries=0",
        ":wait",
        "ping -n 2 127.0.0.1 >nul",
        f'move /Y "{exe}" "{OLD_EXE_NAME}" >nul 2>nul',
        "if not errorlevel 1 goto replace",
        "set /a tries+=1",
        "if %tries% geq 60 goto end",
        "goto wait",
        ":replace",
        f'move /Y "{NEW_EXE_NAME}" "{exe}" >nul',
        f'if errorlevel 1 move /Y "{OLD_EXE_NAME}" "{exe}" >nul',
        ":end",
        '(goto) 2>nul & del "%~f0"',
    ]
    return "\r\n".join(lines) + "\r\n"


def start_replacement(directory: Path, exe_name: str = EXE_NAME) -> Path:
    """Записать временный `.bat`-скрипт и запустить его в скрытом процессе cmd."""
    handle, name = tempfile.mkstemp(suffix="_excellon_update.bat")
    try:
        with os.fdopen(handle, "w", encoding="ascii", newline="") as script:
            script.write(replace_script())
    except Exception:
        Path(name).unlink(missing_ok=True)
        raise
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    environment = {**os.environ, DIR_VARIABLE: str(directory), EXE_VARIABLE: exe_name}
    subprocess.Popen(
        ["cmd", "/c", name],
        creationflags=flags,
        close_fds=True,
        cwd=directory,
        env=environment,
    )
    return Path(name)
