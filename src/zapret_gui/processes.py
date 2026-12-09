"""Управление процессом zapret: запуск, остановка, статус, сбор логов."""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import psutil

from zapret_gui import system

# Имена процессов движков zapret — для обнаружения ручных запусков вне GUI.
ENGINE_NAMES = {"winws.exe", "winws2.exe"}

# Сколько секунд ждать подтверждения старта движка при проверке стратегии.
VALIDATE_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class EngineCheckResult:
    """Результат проверки запуска движка (кнопка «Проверить»)."""

    ok: bool
    """True — движок проработал таймаут, ошибок старта не обнаружено."""

    returncode: int | None
    """Код возврата движка; None — процесс остановила проверка, а не он сам."""

    output: str
    """Весь перехваченный вывод движка (stdout и stderr вместе)."""


def check_engine_startup(
    command: list[str], cwd: Path, timeout_s: float = VALIDATE_TIMEOUT_S
) -> EngineCheckResult:
    """Запустить движок и проверить, что он не падает на старте.

    Движок живёт `timeout_s` секунд. Если он завершился раньше — это ошибка
    старта (синтаксис Lua в --lua-init, неизвестный аргумент, битый путь):
    текст движка попадает в `output`. Живой процесс мягко останавливается
    (при таймауте — жёстко), чтобы проверка не оставляла движок работать.

    Args:
        command: Командная строка (путь к движку и аргументы).
        cwd: Рабочая папка (папка бандла).
        timeout_s: Сколько секунд ждать, пока движок не упадёт сам.

    Returns:
        EngineCheckResult с вердиктом, кодом возврата и перехваченным выводом.

    Raises:
        RuntimeError: Если процесс не удалось запустить.
    """
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            creationflags=system.CREATE_NO_WINDOW,
        )
    except OSError as exc:
        raise RuntimeError(f"Не удалось запустить движок: {exc}") from exc
    try:
        output, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        # Движок жив — значит старт прошёл; останавливаем проверочный процесс.
        proc.terminate()
        try:
            output, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            output, _ = proc.communicate()
        return EngineCheckResult(ok=True, returncode=None, output=output or "")
    return EngineCheckResult(ok=False, returncode=proc.returncode, output=output or "")


class LogCollector:
    """Асинхронно собирает строки из потока вывода процесса.

    Демон-поток читает поток до EOF, не блокируя интерфейс.
    """

    def __init__(self, stream: IO[str] | None, maxlen: int = 5000) -> None:
        self._maxlen = maxlen
        self._lines: list[str] = []
        self._lock = threading.Lock()
        if stream is not None:
            threading.Thread(target=self._pump, args=(stream,), daemon=True).start()

    def _pump(self, stream: IO[str]) -> None:
        for line in stream:
            with self._lock:
                self._lines.append(line.rstrip("\r\n"))
                overflow = len(self._lines) - self._maxlen
                if overflow > 0:
                    del self._lines[:overflow]

    @property
    def total(self) -> int:
        """Общее количество собранных строк (с учётом отсечённых старых)."""
        with self._lock:
            return len(self._lines)

    def tail(self, count: int = 300) -> list[str]:
        """Вернуть последние `count` строк лога."""
        with self._lock:
            return list(self._lines[-count:])


class ZapretProcessManager:
    """Запуск и остановка процесса движка zapret."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._collector: LogCollector | None = None

    @staticmethod
    def find_running() -> list[psutil.Process]:
        """Найти все запущенные процессы движков zapret (вручную или службой)."""
        result: list[psutil.Process] = []
        for proc in psutil.process_iter(["name"]):
            try:
                if (proc.info["name"] or "").lower() in ENGINE_NAMES:
                    result.append(proc)
            except psutil.NoSuchProcess:
                continue
        return result

    @property
    def collector(self) -> LogCollector | None:
        """Коллектор логов процесса, запущенного этим менеджером (если есть)."""
        return self._collector

    @property
    def pid(self) -> int | None:
        """PID запущенного процесса или None."""
        return self._process.pid if self._process is not None else None

    def is_managed_running(self) -> bool:
        """Запущен ли процесс, стартованный этим менеджером."""
        return self._process is not None and self._process.poll() is None

    def start(self, command: list[str], cwd: Path) -> subprocess.Popen[str]:
        """Запустить движок с захватом вывода для лога.

        Args:
            command: Командная строка (путь к движку и аргументы).
            cwd: Рабочая папка (папка бандла).

        Returns:
            Объект запущенного процесса.

        Raises:
            RuntimeError: Если уже запущен управляемый процесс или запуск не удался.
        """
        if self.is_managed_running():
            raise RuntimeError("zapret уже запущен")
        try:
            self._process = subprocess.Popen(
                command,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                creationflags=system.CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self._process = None
            raise RuntimeError(f"Не удалось запустить zapret: {exc}") from exc
        self._collector = LogCollector(self._process.stdout)
        return self._process

    def stop(self) -> None:
        """Остановить управляемый процесс (мягко, при таймауте — жёстко)."""
        if self._process is None:
            return
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process = None
        self._collector = None

    def stop_all(self) -> int:
        """Остановить все найденные процессы zapret. Возвращает число остановленных."""
        stopped = 0
        for proc in self.find_running():
            try:
                proc.terminate()
                stopped += 1
            except psutil.Error:
                continue
        self._process = None
        self._collector = None
        return stopped
