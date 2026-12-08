"""Системные операции: права администратора, TCP timestamps, запуск blockcheck."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

# Скрипты blockcheck, которые разрешено запускать из GUI.
BLOCKCHECK_SCRIPTS = (
    "blockcheck.cmd",
    "blockcheck2.cmd",
    "blockcheck-kyber.cmd",
    "blockcheck2-kyber.cmd",
)

# Флаг «без нового консольного окна» для дочерних процессов на Windows.
# На других платформах атрибут отсутствует — получаем 0.
CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_admin() -> bool:
    """Проверить, есть ли у текущего процесса права администратора."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except OSError:
        return False


def relaunch_as_admin() -> int:
    """Перезапустить приложение от имени администратора (запрос UAC).

    Для запуска из исходников выбирается pythonw.exe (без консольного окна),
    чтобы после повышения не появлялось лишнее чёрное окно терминала.

    Returns:
        Код результата ShellExecuteW (больше 32 — успех, запуск состоялся).
    """
    if getattr(sys, "frozen", False):
        # Замороженная сборка (PyInstaller): запускаем сам себя.
        params = subprocess.list2cmdline(sys.argv[1:])
        target = sys.executable
    else:
        # Запуск из исходников: интерпретатор с модулем пакета.
        params = subprocess.list2cmdline(["-m", "zapret_gui", *sys.argv[1:]])
        target = _pythonw_path() or sys.executable
    return ctypes.windll.shell32.ShellExecuteW(  # type: ignore[attr-defined]
        None, "runas", target, params, None, 1
    )


def _pythonw_path() -> str | None:
    """Путь к pythonw.exe рядом с текущим интерпретатором (если есть)."""
    exe = Path(sys.executable)
    if exe.name.lower() != "python.exe":
        return None
    candidate = exe.with_name("pythonw.exe")
    return str(candidate) if candidate.exists() else None


def get_tcp_timestamps_raw() -> str:
    """Сырой вывод `netsh interface tcp show global` (для отображения статуса).

    netsh пишет в OEM-кодировке консоли (на русской Windows — cp866), поэтому
    вывод декодируется явно через кодек ``oem``, а не через ``text=True``.
    """
    result = subprocess.run(
        ["netsh", "interface", "tcp", "show", "global"],
        capture_output=True,
        timeout=15,
        creationflags=CREATE_NO_WINDOW,
    )
    return result.stdout.decode("oem", errors="replace")


def parse_timestamps_state(raw_output: str) -> str:
    """Вытащить строку состояния TCP timestamps из вывода netsh.

    Ищет строку по ключевым словам в русском и английском вариантах вывода
    (в русском netsh строка состояния называется «Метки времени RFC 1323»).
    Если ничего не найдено, возвращает пустую строку.
    """
    for line in raw_output.splitlines():
        lowered = line.lower()
        if "timestamp" in lowered or "времен" in lowered:
            return line.strip()
    return ""


def set_tcp_timestamps(enabled: bool) -> None:
    """Включить или выключить TCP timestamps (требуются права администратора).

    Args:
        enabled: True — включить, False — выключить.

    Raises:
        subprocess.CalledProcessError: Команда netsh завершилась с ошибкой.
    """
    state = "enabled" if enabled else "disabled"
    subprocess.run(
        ["netsh", "interface", "tcp", "set", "global", f"timestamps={state}"],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=15,
        creationflags=CREATE_NO_WINDOW,
    )


def find_blockcheck_dir(bundle_dir: Path) -> Path | None:
    """Найти папку blockcheck: внутри бандла или рядом с ним.

    В исходном бандле blockcheck — сосед zapret-winws (его скрипты обращаются
    к ``..\\cygwin`` и ``..\\tools``), но папку могли положить и внутрь бандла.

    Args:
        bundle_dir: Папка бандла zapret (zapret-winws).

    Returns:
        Путь к существующей папке blockcheck или None, если не найдена.
    """
    for candidate in (bundle_dir / "blockcheck", bundle_dir.parent / "blockcheck"):
        if candidate.is_dir():
            return candidate
    return None


def run_blockcheck(bundle_dir: Path, script: str) -> None:
    """Запустить blockcheck в отдельном консольном окне.

    blockcheck интерактивный, поэтому выполняется в собственном окне cmd,
    а не встраивается в GUI. Требует остановленного zapret.

    Args:
        bundle_dir: Папка бандла zapret.
        script: Имя скрипта blockcheck (см. BLOCKCHECK_SCRIPTS).

    Raises:
        ValueError: Имя скрипта отсутствует в списке разрешённых.
        FileNotFoundError: Папка blockcheck не найдена рядом с бандлом.
    """
    if script not in BLOCKCHECK_SCRIPTS:
        raise ValueError(f"Неизвестный скрипт blockcheck: {script}")
    blockcheck_dir = find_blockcheck_dir(bundle_dir)
    if blockcheck_dir is None:
        raise FileNotFoundError(
            f"Папка blockcheck не найдена рядом с бандлом: {bundle_dir}"
        )
    # Прямой запуск cmd /k: у GUI-процесса нет консоли, поэтому Windows
    # само создаст видимое окно для этого консольного процесса.
    subprocess.Popen(
        ["cmd", "/k", str(blockcheck_dir / script)],
        cwd=str(blockcheck_dir),
    )
