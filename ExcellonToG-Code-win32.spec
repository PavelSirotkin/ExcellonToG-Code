# -*- mode: python ; coding: utf-8 -*-
#
# Spec для сборки 32-битного .exe под Windows 7.
#
# КАК СОБИРАТЬ:
#   1. Установите 32-битный Python 3.8 (Win7 не поддерживается версиями ≥3.9).
#   2. pip install pyinstaller
#   3. pyinstaller ExcellonToG-Code-win32.spec --clean
#   Результат: dist\ExcellonToG-Code-win32.exe (32-битный, ~12–15 MB).
#
# ЧЕМ ОТЛИЧАЕТСЯ ОТ ОБЫЧНОГО ExcellonToG-Code.spec:
#
#   1. Обход бага PyInstaller с pathlib.Path.resolve() на нестандартных
#      дисках (subst, сетевые маппинги Z:/Y:/..., VirtualBox shared
#      folders, WebDAV). На таких дисках WinAPI GetFinalPathNameByHandle
#      возвращает ERROR_INVALID_FUNCTION (WinError 1), и сборка падает
#      на стадии PKG. Обход двойной:
#
#      а) workpath переносится в %TEMP%\pyi_excellon_win32_build, чтобы
#         промежуточные артефакты гарантированно лежали на локальном диске.
#         Финальный .exe всё равно попадает в ./dist/ (как и обычно).
#
#      б) pathlib.Path.resolve() оборачивается в версию, которая при OSError
#         откатывается на os.path.abspath(). Пункта (а) недостаточно: в
#         PyInstaller 6.x стадия PKG вызывает resolve() ещё и для КАЖДОГО
#         исходного файла TOC, а они лежат на проблемном диске рядом со
#         spec'ом. Дополнительно в Python 3.8 (единственная версия для Win7)
#         pathlib ловит только FileNotFoundError и пропускает WinError 1
#         наружу — в 3.9+ там ловится OSError целиком.
#
#      Из-за (б) обязательно запускать сборку именно через этот spec:
#      патч ставится при его исполнении, до создания Analysis и EXE.
#
#   2. upx=False. UPX на 32-битной Windows регулярно ломает упакованные
#      DLL Tcl/Tk (tk86t.dll, tcl86t.dll), приводя к падению .exe на
#      старте с «не является приложением Win32» или «procedure entry
#      point not found». Распакованный .exe чуть больше (~+5 MB), зато
#      гарантированно запускается на чистой Win7 без зависимостей.
#
# Прочие настройки (datas, hiddenimports, icon) совпадают с основным spec.

import importlib.util
import os
import pathlib
import tempfile
from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_data_files

# Переопределяем рабочую директорию ДО создания Analysis/EXE. CONF
# доступен внутри spec'а и читается PyInstaller'ом для всех последующих
# операций.
_safe_workpath = os.path.join(tempfile.gettempdir(), 'pyi_excellon_win32_build')
os.makedirs(_safe_workpath, exist_ok=True)
CONF['workpath'] = _safe_workpath

# Снисходительный resolve(): на дисках без поддержки
# GetFinalPathNameByHandle (сетевые маппинги, shared folders VM, subst)
# откатываемся на abspath вместо падения с WinError 1. Для сравнений путей
# внутри PyInstaller этого достаточно: пути остаются абсолютными и
# нормализованными, теряется только разыменование симлинков и 8.3-имён.
_orig_resolve = pathlib.Path.resolve


def _tolerant_resolve(self, strict=False):
    try:
        return _orig_resolve(self, strict=strict)
    except OSError:
        if strict:
            raise
        return pathlib.Path(os.path.abspath(str(self)))


pathlib.Path.resolve = _tolerant_resolve


_datas = [('i18n', 'i18n')]
_hiddenimports = [
    'docs.help_content_en',
    'docs.help_content_ru',
]

if importlib.util.find_spec('certifi') is not None:
    _datas += collect_data_files('certifi')
    _hiddenimports.append('certifi')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=_datas,
    hiddenimports=_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='ExcellonToG-Code-win32',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
