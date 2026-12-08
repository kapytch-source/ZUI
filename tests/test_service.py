"""Тесты модуля service: разбор вывода sc.exe и сводка установки службы."""

from __future__ import annotations

import subprocess

import pytest

from zapret_gui import service
from zapret_gui.service import parse_service_status

RUSSIAN_RUNNING = """
Имя_службы: zapret2
        Тип                : 110  WIN32_OWN_PROCESS  (interactive)
        Состояние          : 4  RUNNING
                                (STOPPABLE, NOT_PAUSABLE, IGNORES_SHUTDOWN)
        Код_выхода_Win32   : 0  (0x0)
"""

ENGLISH_RUNNING = """
SERVICE_NAME: zapret2
        TYPE               : 16  WIN32_OWN_PROCESS
        STATE              : 4  RUNNING
                                (STOPPABLE, NOT_PAUSABLE, IGNORES_SHUTDOWN)
"""


def test_parse_service_status_russian() -> None:
    """Русский вывод sc query: «Состояние : 4 RUNNING» → «выполняется»."""
    assert parse_service_status(RUSSIAN_RUNNING) == "выполняется (4 RUNNING)"


def test_parse_service_status_english() -> None:
    """Английский вывод sc query: строка «STATE : 4 RUNNING»."""
    assert parse_service_status(ENGLISH_RUNNING) == "выполняется (4 RUNNING)"


def test_parse_service_status_stopped() -> None:
    """Остановленная служба: код 1 → «остановлена»."""
    assert parse_service_status("Состояние : 1  STOPPED") == "остановлена (1 STOPPED)"


def test_parse_service_status_paused() -> None:
    """Приостановленная служба: код 6 → «приостановлена»."""
    assert parse_service_status("STATE : 6  PAUSED") == "приостановлена (6 PAUSED)"


def test_parse_service_status_not_found() -> None:
    """Если строки состояния нет (служба не найдена) — None."""
    assert parse_service_status("[SC] OpenService: ошибка: 1060:") is None


def test_install_service_first_run_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Первая установка: 1060 на stop/delete — пояснение, а не ошибка."""

    def fake_run_sc(*args: str) -> subprocess.CompletedProcess[str]:
        if args[0] in ("stop", "delete"):
            return subprocess.CompletedProcess(
                args=list(args),
                returncode=1060,
                stdout="[SC] OpenService: ошибка: 1060:",
                stderr="",
            )
        return subprocess.CompletedProcess(
            args=list(args), returncode=0, stdout="ok", stderr=""
        )

    monkeypatch.setattr(service, "_run_sc", fake_run_sc)
    summary = service.install_service("test-svc", command=["winws2.exe"])
    assert "нечего останавливать" in summary
    assert "нечего удалять" in summary
    assert "1060" not in summary
    assert "[create]" in summary
