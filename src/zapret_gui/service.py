"""Управление службой Windows для автозапуска zapret (через sc.exe).

ВНИМАНИЕ: установка службы — экспериментальная возможность. Базовый сценарий
работы — интерактивный запуск движка из GUI. Если служба установилась некорректно,
используйте штатные скрипты бандла (service_stop.cmd / service_del.cmd).
"""

from __future__ import annotations

import re
import subprocess

from zapret_gui.system import CREATE_NO_WINDOW

DEFAULT_SERVICE_NAME = "zapret2"

# Заголовок строки состояния в выводе ``sc query``: русский и английский варианты.
_STATE_LINE = re.compile(
    r"^\s*(?:STATE|СОСТОЯНИЕ)\s*:\s*(\d+)\s*([A-Za-z_]+)?",
    re.IGNORECASE | re.MULTILINE,
)

# Русские названия состояний службы по коду SERVICE_STATUS (1-7).
_STATE_NAMES: dict[int, str] = {
    1: "остановлена",
    2: "запускается",
    3: "приостанавливается",
    4: "выполняется",
    5: "возобновляется",
    6: "приостановлена",
    7: "удаляется",
}


def _run_sc(*args: str) -> subprocess.CompletedProcess[str]:
    """Запустить sc.exe и вернуть результат, декодировав вывод из OEM-кодировки.

    sc.exe пишет сообщения в OEM-кодировке консоли (на русской Windows — cp866),
    а не в ANSI/UTF-8, поэтому текст декодируется явно через кодек ``oem``.
    """
    result = subprocess.run(
        ["sc", *args],
        capture_output=True,
        timeout=30,
        creationflags=CREATE_NO_WINDOW,
    )
    return subprocess.CompletedProcess(
        args=result.args,
        returncode=result.returncode,
        stdout=result.stdout.decode("oem", errors="replace"),
        stderr=result.stderr.decode("oem", errors="replace"),
    )


def _output(result: subprocess.CompletedProcess[str]) -> str:
    """Извлечь человекочитаемый вывод из результата команды."""
    text = (result.stdout or result.stderr).strip()
    return text or f"(пусто, код возврата {result.returncode})"


def parse_service_status(output: str) -> str | None:
    """Вытащить состояние службы из вывода ``sc query``.

    Заголовок строки состояния локализован («Состояние» / «STATE»), поэтому
    поиск идёт по обоим вариантам; код состояния переводится в русское слово.

    Args:
        output: Текст вывода ``sc query`` (уже декодированный).

    Returns:
        Строка вида «выполняется (4 RUNNING)» или None, если не найдено.
    """
    match = _STATE_LINE.search(output)
    if match is None:
        return None
    code = int(match.group(1))
    word = (match.group(2) or "").strip()
    name = _STATE_NAMES.get(code, "неизвестное состояние")
    return f"{name} ({code} {word})" if word else f"{name} ({code})"


def service_status(name: str = DEFAULT_SERVICE_NAME) -> str:
    """Вернуть статус службы: состояние службы или текст ошибки sc.exe."""
    result = _run_sc("query", name)
    parsed = parse_service_status(result.stdout)
    if parsed is not None:
        return parsed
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
        Сводка вывода всех выполненных команд sc; код 1060 на очисточных шагах
        (первая установка службы) показывается как пояснение, а не как ошибка.

    Raises:
        ValueError: Не передана командная строка для создания службы.
    """
    if command is None:
        raise ValueError("Для установки службы нужна командная строка запуска")
    bin_path = subprocess.list2cmdline(command)
    # Очисточные шаги (stop/delete) при первой установке возвращают 1060 —
    # службы ещё нет, и это норма, а не ошибка.
    steps = [
        ("stop", _run_sc("stop", name), True),
        ("delete", _run_sc("delete", name), True),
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
            False,
        ),
        ("start", _run_sc("start", name), False),
    ]
    parts: list[str] = []
    for label, result, cleanup in steps:
        if cleanup and result.returncode == 1060:
            verb = "останавливать" if label == "stop" else "удалять"
            parts.append(f"[{label}]\nСлужба не была установлена — нечего {verb}.")
        else:
            parts.append(f"[{label}]\n{_output(result)}")
    return "\n".join(parts)


def remove_service(name: str = DEFAULT_SERVICE_NAME) -> str:
    """Остановить и удалить службу Windows. Возвращает сводку вывода sc."""
    steps = [("stop", _run_sc("stop", name)), ("delete", _run_sc("delete", name))]
    return "\n".join(f"[{label}]\n{_output(result)}" for label, result in steps)
