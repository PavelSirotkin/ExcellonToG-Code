"""
Excellon To G-code — точка входа.
Конвертация Excellon-файлов в G-code с визуализацией.
"""
import sys

# Минимальная версия Python — 3.8 (это заявлено в README и явно тестируется).
# Проверяем ДО любых импортов из проекта: если запустить на 3.7, импорт может
# упасть с непонятным traceback (например, через f-strings c walrus или
# typing-конструкции). Здесь — понятное сообщение и аккуратный выход.
if sys.version_info < (3, 8):
    sys.stderr.write(
        "ExcellonToG-Code requires Python 3.8 or newer.\n"
        "ExcellonToG-Code требует Python 3.8 или новее.\n"
        "Current version: {}.{}.{}\n".format(*sys.version_info[:3])
    )
    sys.exit(1)

import logging
import os

# Корневой логгер настраиваем до любых импортов, которые могут писать в лог.
# EXCELLON_DEBUG=1 переключает на DEBUG; иначе INFO.
# EXCELLON_LOG_ENABLE=1 включает логирование в консоль.
# EXCELLON_LOG_FILE_ENABLE=1 включает запись в файл excellon2gcode.log.
_log_level = logging.DEBUG if os.environ.get("EXCELLON_DEBUG") else logging.INFO

from typing import List

# Формируем список обработчиков
_handlers: List[logging.Handler] = []

# Добавляем файловый обработчик, если явно включен
if os.environ.get("EXCELLON_LOG_FILE_ENABLE"):
    _handlers.append(logging.FileHandler("excellon2gcode.log", encoding="utf-8"))

# Добавляем консольный обработчик, если явно включен
if os.environ.get("EXCELLON_LOG_ENABLE"):
    _handlers.append(logging.StreamHandler())

# Если хотя бы один обработчик включен, настраиваем логирование
if _handlers:
    logging.basicConfig(
        level=_log_level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=_handlers,
    )
else:
    # Если ни один обработчик не включен, отключаем логирование
    logging.basicConfig(level=logging.CRITICAL + 1)

import argparse

from ui.app import create_app
from ui.app_update import AppUpdater, built_exe
from version import LABEL, VERSION

_app_updater = None


def main(argv=None):
    """Запуск приложения."""
    global _app_updater
    parser = argparse.ArgumentParser(description="Excellon To G-code")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Проверить создание главного окна и сразу завершиться",
    )
    args, _ = parser.parse_known_args(argv)

    root = create_app()
    if args.smoke:
        root.withdraw()
        root.update_idletasks()
        ok = LABEL in root.title()
        root.destroy()
        return 0 if ok else 2

    exe = built_exe()
    if exe is not None:
        _app_updater = AppUpdater(root, VERSION, exe)
        _app_updater.start()

    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
