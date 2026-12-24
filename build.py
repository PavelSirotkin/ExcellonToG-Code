"""Сборка ExcellonToG-Code в один exe через PyInstaller и генерация latest.json.

    python build.py                                  dist/ExcellonToG-Code.exe
    python build.py --clean                          очистить кэш PyInstaller, не удаляя dist/
    python build.py --test                           пробная сборка с пометкой "<version>-тест"
    python build.py --check-notes [path]             проверить версию и выжимку в RELEASE_NOTES.md
    python build.py --manifest [--notes-file path]   записать dist/latest.json и вывести ассеты
    python build.py --manifest [--summary text]      то же, но с ручным текстом notes
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from core.update import (
    EXE_NAME,
    MANIFEST_NAME,
    check_notes_version,
    extract_summary,
    manifest_json,
)
from version import VERSION

__all__ = [
    "DIST",
    "FLAVOR_MODULE",
    "NOTES_FILE",
    "ROOT",
    "SMOKE_TIMEOUT_S",
    "SPEC",
    "TEST_FLAVOR",
    "WIN32_EXE_NAME",
    "build",
    "check_notes",
    "command",
    "main",
    "manifest",
    "release_assets",
    "smoke",
    "write_manifest",
]

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SPEC = ROOT / "ExcellonToG-Code.spec"
NOTES_FILE = ROOT / "RELEASE_NOTES.md"
FLAVOR_MODULE = "_build_flavor"
TEST_FLAVOR = "тест"
WIN32_EXE_NAME = "ExcellonToG-Code-win32.exe"
SMOKE_TIMEOUT_S = 120


def command(*, clean: bool = False) -> list[str]:
    """Сформировать команду сборки PyInstaller."""
    args = [sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm"]
    if clean:
        args.append("--clean")
    return args


def release_assets(output: Path | None = None) -> list[Path]:
    """Список файлов для публикации в GitHub Release."""
    out = DIST if output is None else output
    assets = [out / EXE_NAME]
    win32_exe = out / WIN32_EXE_NAME
    if win32_exe.is_file():
        assets.append(win32_exe)
    assets.append(out / MANIFEST_NAME)
    return assets


def write_manifest(notes: str, output: Path | None = None) -> Path:
    """Записать `latest.json` (версия, SHA-256 exe, выжимка описания)."""
    out = DIST if output is None else output
    exe = out / EXE_NAME
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    path = out / MANIFEST_NAME
    path.write_text(manifest_json(VERSION, digest, notes), encoding="utf-8")
    return path


def check_notes(notes_path: Path = NOTES_FILE, version: str = VERSION) -> int:
    """Проверить, что файл описания существует, содержит версию и выжимку."""
    if not notes_path.is_file():
        print(f"ОШИБКА: не найден файл описания релиза: {notes_path}")
        return 1
    text = notes_path.read_text(encoding="utf-8")
    if not text.strip():
        print(f"ОШИБКА: файл описания релиза пуст: {notes_path}")
        return 1
    if not check_notes_version(text, version):
        print(
            f"ОШИБКА: в заголовке {notes_path.name} не найдена версия {version}. "
            "Обновите RELEASE_NOTES.md перед публикацией."
        )
        return 1
    if not extract_summary(text):
        print(
            f"ОШИБКА: в {notes_path.name} пустая выжимка между заголовком и первым '---'."
        )
        return 1
    return 0


def manifest(argv: Sequence[str], output: Path | None = None) -> int:
    """`--manifest [--notes-file path | --summary text]`: записать `latest.json`."""
    out = DIST if output is None else output
    exe = out / EXE_NAME
    if not exe.is_file():
        print(f"ОШИБКА: нет {exe} — сначала выполните python build.py")
        return 1

    notes_path: Path | None = NOTES_FILE
    summary: str | None = None
    idx = 1
    while idx < len(argv):
        flag = argv[idx]
        if flag == "--notes-file":
            if idx + 1 >= len(argv):
                print("ОШИБКА: для --notes-file требуется путь к файлу")
                return 2
            notes_path = Path(argv[idx + 1])
            idx += 2
        elif flag == "--summary":
            if idx + 1 >= len(argv):
                print("ОШИБКА: для --summary требуется текст")
                return 2
            summary = argv[idx + 1].strip()
            idx += 2
        else:
            print(
                f"Ключ не распознан: {flag}; доступны --notes-file <path> и --summary <text>"
            )
            return 2

    if summary is not None:
        notes = summary
    else:
        assert notes_path is not None
        if not notes_path.is_file():
            print(f"ОШИБКА: не найден файл описания релиза: {notes_path}")
            return 1
        notes = extract_summary(notes_path.read_text(encoding="utf-8"))

    write_manifest(notes, output=out)
    assets = release_assets(output=out)
    missing = [path for path in assets if not path.is_file()]
    if missing:
        print("ОШИБКА: нет файлов релиза: " + ", ".join(str(path) for path in missing))
        return 1
    for path in assets:
        print(path)
    return 0


def smoke(exe: Path) -> bool:
    """Запустить собранный exe с флагом --smoke и проверить код выхода 0."""
    if not exe.exists():
        print(f"ОШИБКА: не найден exe: {exe}")
        return False
    try:
        completed = subprocess.run(
            [str(exe), "--smoke"],
            timeout=SMOKE_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        print(f"ОШИБКА: превышено время ожидания --smoke ({SMOKE_TIMEOUT_S} с)")
        return False
    if completed.returncode != 0:
        print(f"ОШИБКА: --smoke завершился с кодом {completed.returncode}")
        return False
    return True


def build(argv: Sequence[str] = ()) -> int:
    """Собрать ExcellonToG-Code через PyInstaller и выполнить smoke-проверку."""
    if argv and argv[0] == "--manifest":
        return manifest(argv)
    if argv and argv[0] == "--check-notes":
        if len(argv) > 2:
            print("ОШИБКА: --check-notes принимает не более одного пути")
            return 2
        target = Path(argv[1]) if len(argv) == 2 else NOTES_FILE
        return check_notes(target)

    unknown = [arg for arg in argv if arg not in {"--clean", "--test"}]
    if unknown:
        print(
            f"Ключи не распознаны: {' '.join(unknown)}; "
            "доступны --clean, --test, --check-notes и --manifest"
        )
        return 2

    clean = "--clean" in argv
    test = "--test" in argv
    args = command(clean=clean)
    print(" ".join(args), flush=True)
    flavor = ROOT / f"{FLAVOR_MODULE}.py"
    if test:
        flavor.write_text(f'FLAVOR = "{TEST_FLAVOR}"\n', encoding="utf-8")
    try:
        result = subprocess.run(args, cwd=ROOT, check=False)
    finally:
        if test:
            flavor.unlink(missing_ok=True)
    if result.returncode:
        return result.returncode

    exe = DIST / EXE_NAME
    if not smoke(exe):
        return 1
    if test:
        print(f"\nПРОБНАЯ сборка {VERSION}-{TEST_FLAVOR}: {exe} (не для публикации)")
    else:
        print(f"\nГотово: {exe}")
    return 0


def main() -> int:
    return build(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
