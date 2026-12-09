"""Системные операции: права администратора, TCP timestamps, запуск blockcheck."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Скрипты blockcheck, которые разрешено запускать из GUI.
BLOCKCHECK_SCRIPTS = (
    "blockcheck.cmd",
    "blockcheck2.cmd",
    "blockcheck-kyber.cmd",
    "blockcheck2-kyber.cmd",
)

# Скрипт blockcheck -> путь к blog.sh относительно папки blockcheck.
# Повторяет вызов `..\cygwin\bin\bash -i <blog.sh>` из .cmd-обёрток бандла.
BLOCKCHECK_BLOG = {
    "blockcheck.cmd": "zapret/blog.sh",
    "blockcheck2.cmd": "zapret2/blog.sh",
    "blockcheck-kyber.cmd": "zapret/blog_kyber.sh",
    "blockcheck2-kyber.cmd": "zapret2/blog_kyber.sh",
}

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


@dataclass(frozen=True)
class BlockcheckParams:
    """Параметры сканирования blockcheck, заданные в GUI.

    Соответствуют переменным окружения blockcheck2.sh (см. ask_params).
    """

    test: str = "standard"
    domains: str = ""
    ipvs: str = "4"
    enable_http: bool = True
    enable_tls12: bool = True
    enable_tls13: bool = False
    enable_http3: bool = False
    repeats: int = 1
    parallel: bool = False
    scanlevel: str = "standard"


def build_blockcheck_env(params: BlockcheckParams) -> dict[str, str]:
    """Перевести параметры сканирования в словарь переменных окружения.

    ``BATCH=1`` отключает все интерактивные вопросы скрипта; пустой DOMAINS
    не передаётся — скрипт применит своё значение по умолчанию (rutracker.org).

    Args:
        params: Параметры сканирования из окна «С параметрами…».

    Returns:
        Словарь переменных окружения для запуска blockcheck.
    """
    env = {
        "BATCH": "1",
        "TEST": params.test,
        "IPVS": params.ipvs,
        "ENABLE_HTTP": "1" if params.enable_http else "0",
        "ENABLE_HTTPS_TLS12": "1" if params.enable_tls12 else "0",
        "ENABLE_HTTPS_TLS13": "1" if params.enable_tls13 else "0",
        "ENABLE_HTTP3": "1" if params.enable_http3 else "0",
        "REPEATS": str(max(1, params.repeats)),
        "PARALLEL": "1" if params.parallel else "0",
        "SCANLEVEL": params.scanlevel,
    }
    domains = params.domains.strip()
    if domains:
        env["DOMAINS"] = domains
    return env


def list_blockcheck_tests(bundle_dir: Path) -> list[str]:
    """Список каталогов тестов blockcheck2.d (значения для поля TEST).

    Args:
        bundle_dir: Папка бандла zapret.

    Returns:
        Имена подкаталогов ``blockcheck2.d`` по алфавиту; пустой список,
        если папка blockcheck не найдена.
    """
    blockcheck_dir = find_blockcheck_dir(bundle_dir)
    if blockcheck_dir is None:
        return []
    tests_dir = blockcheck_dir / "zapret2" / "blockcheck2.d"
    if not tests_dir.is_dir():
        return []
    return sorted(p.name for p in tests_dir.iterdir() if p.is_dir())


def run_blockcheck(
    bundle_dir: Path, script: str, env: dict[str, str] | None = None
) -> None:
    """Запустить blockcheck в отдельном консольном окне.

    Запускает cygwin bash напрямую, минуя tools\\elevator: GUI и так работает
    от имени администратора, а ShellExecuteExW внутри elevator не передаёт
    дочернему процессу пользовательские переменные окружения — поэтому
    параметры сканирования (BATCH=1, DOMAINS, ...) передаются через ``env``.
    Обёртка cmd /k удерживает окно открытым после выхода bash (в том числе
    после Ctrl+C). Требует остановленного zapret.

    Args:
        bundle_dir: Папка бандла zapret.
        script: Имя скрипта blockcheck (см. BLOCKCHECK_SCRIPTS).
        env: Дополнительные переменные окружения для сканирования
            (см. build_blockcheck_env). Без них blockcheck работает
            в интерактивном режиме.

    Raises:
        ValueError: Имя скрипта отсутствует в списке разрешённых.
        FileNotFoundError: Папка blockcheck, cygwin bash или blog.sh не найдены.
    """
    if script not in BLOCKCHECK_SCRIPTS:
        raise ValueError(f"Неизвестный скрипт blockcheck: {script}")
    blockcheck_dir = find_blockcheck_dir(bundle_dir)
    if blockcheck_dir is None:
        raise FileNotFoundError(
            f"Папка blockcheck не найдена рядом с бандлом: {bundle_dir}"
        )
    bash = blockcheck_dir.parent / "cygwin" / "bin" / "bash.exe"
    blog = blockcheck_dir / BLOCKCHECK_BLOG[script]
    if not bash.is_file() or not blog.is_file():
        raise FileNotFoundError(
            f"Не найдены cygwin bash или скрипт blockcheck: {bash} / {blog}"
        )
    # cmd /k: окно остаётся открытым после выхода bash. bash получает путь
    # с прямыми слешами (формат cygwin) и полное окружение вместе с env.
    subprocess.Popen(
        ["cmd", "/k", str(bash), "-i", str(blog).replace("\\", "/")],
        cwd=str(blockcheck_dir),
        env={**os.environ, **env} if env else None,
    )
