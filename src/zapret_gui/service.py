"""Управление службой Windows для автозапуска zapret (через sc.exe).

ВНИМАНИЕ: установка службы — экспериментальная возможность. Базовый сценарий
работы — интерактивный запуск движка из GUI. Если служба установилась некорректно,
используйте штатные скрипты бандла (service_stop.cmd / service_del.cmd).
"""

from __future__ import annotations

import subprocess

from zapret_gui.system import CREATE_NO_WINDOW

DEFAULT_SERVICE_NAME = "zapret2"


def _run_sc(*args: str) -> subprocess.CompletedProcess[str]:
    """Выполнить команду sc.exe и вернуть результат (без проверки кода возврата)."""
    return subprocess.run(
        ["sc", *args],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        creationflags=CREATE_NO_WINDOW,
    )


def _output(result: subprocess.CompletedProcess[str]) -> str:
    """Извлечь человекочитаемый вывод из результата команды."""
    text = (result.stdout or result.stderr).strip()
    return text or f"(пусто, код возврата {result.returncode})"


def service_status(name: str = DEFAULT_SERVICE_NAME) -> str:
    """Вернуть состояние службы (строка STATE из вывода sc query)."""
    result = _run_sc("query", name)
    for line in result.stdout.splitlines():
        if line.strip().upper().startswith("state"):
            return line.strip()
    return _output(result)


def install_service(
    name: str = DEFAULT_SERVICE_NAME,
    command: list[str] | None = None,
    display_name: str | None = None,
) -> str:
    """Установить (пересоздать) и запустить службу Windows с заданной командой.

    Args:
        name: Имя службы.
        command: Полная командная строка запуска (движок + аргументы),
            строится через Strategy.build_command. Обязательна для создания службы.
        display_name: Отображаемое имя службы (по умолчанию равно name).

    Returns:
        Сводка вывода всех выполненных команд sc.

    Raises:
        ValueError: Не передана командная строка для создания службы.
    """
    if command is None:
        raise ValueError("Для установки службы нужна командная строка запуска")
    bin_path = subprocess.list2cmdline(command)
    steps = [
        ("stop", _run_sc("stop", name)),
        ("delete", _run_sc("delete", name)),
        (
            "create",
            _run_sc(
                "create",
                name,
                "binPath=",
                bin_path,
                "start=",
                "auto",
                "DisplayName=",
                display_name or name,
            ),
        ),
        ("start", _run_sc("start", name)),
    ]
    return "\n".join(f"[{label}]\n{_output(result)}" for label, result in steps)


def remove_service(name: str = DEFAULT_SERVICE_NAME) -> str:
    """Остановить и удалить службу Windows. Возвращает сводку вывода sc."""
    steps = [("stop", _run_sc("stop", name)), ("delete", _run_sc("delete", name))]
    return "\n".join(f"[{label}]\n{_output(result)}" for label, result in steps)
