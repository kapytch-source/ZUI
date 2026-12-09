"""Парсер логов blockcheck2: извлечение сработавших стратегий.

blockcheck2.sh пишет весь вывод в blockcheck2.log (через tee), поэтому лог
переживает закрытие окна по Ctrl+C. Каждый тест стратегии — строка вида:

    - curl_test_https_tls12 ipv4 www.youtube.com : winws2 --wf-l3=ipv4 ...

Сразу за ней идёт вердикт: ``!!!!! AVAILABLE !!!!!`` (успех) либо ошибка curl
и ``UNAVAILABLE code=N`` (провал). В параллельном режиме вердикт может иметь
префикс ``[attempt N]``. Парсер собирает строки с вердиктом успеха,
дедуплицирует их и готовит для импорта в GUI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from zapret_gui.system import find_blockcheck_dir

# Строка теста: - <имя тест-функции> ipv<N> <домен> : <движок> <аргументы>
_TEST_LINE = re.compile(
    r"^-\s+(curl_test_\w+)\s+(ipv[46])\s+(\S+)\s*:\s*(\S+)\s+(\S.*)$"
)

# Структурная строка: следующий тест, секция, тест IP-блока, «checking
# without DPI». Ограничивает поиск вердикта для текущего теста.
_SECTION = re.compile(r"^(-\s|!!!|\*\s|>\s)")

# Имена логов blockcheck рядом с бандлом (в порядке приоритета).
LOG_NAMES = ("blockcheck2.log", "blockcheck.log")

# Человекочитаемые имена протоколов.
PROTOCOL_LABELS = {
    "http": "HTTP",
    "https_tls12": "TLS 1.2",
    "https_tls13": "TLS 1.3",
    "http3": "QUIC",
}


@dataclass(frozen=True)
class FoundStrategy:
    """Одна сработавшая стратегия из лога blockcheck."""

    domain: str
    ip_version: str
    protocol: str
    engine: str
    args: tuple[str, ...]
    line_no: int


def _split_args(raw: str) -> list[str]:
    """Разбить строку аргументов по пробелам, сохранив кавычки.

    Одинарные кавычки — строковые литералы lua-кода winws2 (например,
    ``tls_mod(fake_default_tls,'rnd')``), blockcheck передаёт их движку
    как есть (bash: ``"$@"``), поэтому съедать их нельзя. Кавычки
    используются только для группировки: сегмент в кавычках (даже с
    пробелами внутри) остаётся одним аргументом вместе с кавычками.
    """
    args: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for char in raw:
        if quote is not None:
            current.append(char)
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            quote = char
            current.append(char)
        elif char.isspace():
            if current:
                args.append("".join(current))
                current = []
        else:
            current.append(char)
    if current:
        args.append("".join(current))
    return args


def _find_verdict(lines: list[str], start: int) -> str:
    """Найти ближайший вердикт, начиная со строки ``start``.

    Args:
        lines: Все строки лога.
        start: Индекс строки, с которой начинается поиск (после строки теста).

    Returns:
        "ok" — AVAILABLE, "fail" — UNAVAILABLE, "unknown" — сначала попалась
        структурная строка (вердикта для этого теста нет).
    """
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped:
            continue
        # UNAVAILABLE проверяем раньше AVAILABLE — он содержит его как подстроку.
        if "UNAVAILABLE" in stripped:
            return "fail"
        if "AVAILABLE" in stripped:
            return "ok"
        if _SECTION.match(stripped):
            return "unknown"
        # Иначе: ошибка curl, сообщение cygwin — пропускаем и ищем дальше.
    return "unknown"


def parse_blockcheck_log(text: str) -> list[FoundStrategy]:
    """Извлечь сработавшие стратегии из текста blockcheck2.log.

    Обходит строки по очереди: после каждой строки теста ищет ближайший
    вердикт (пропуская ошибки curl и сообщения cygwin). В результат попадают
    только строки с вердиктом ``AVAILABLE``. Одинаковые стратегии
    (домен + IP-версия + аргументы) сохраняются один раз — первое вхождение.

    Args:
        text: Полный текст лога.

    Returns:
        Список FoundStrategy в порядке первого появления.
    """
    lines = text.splitlines()
    found: list[FoundStrategy] = []
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    for idx, line in enumerate(lines):
        match = _TEST_LINE.match(line)
        if match is None:
            continue
        test_func, ip_version, domain, engine, raw_args = match.groups()
        if _find_verdict(lines, idx + 1) != "ok":
            continue
        args = tuple(_split_args(raw_args))
        if not args:
            continue
        key = (domain, ip_version, args)
        if key in seen:
            continue
        seen.add(key)
        found.append(
            FoundStrategy(
                domain=domain,
                ip_version=ip_version,
                protocol=test_func.removeprefix("curl_test_"),
                engine=engine,
                args=args,
                line_no=idx + 1,
            )
        )
    return found


def find_blockcheck_logs(bundle_dir: Path) -> list[Path]:
    """Существующие логи blockcheck рядом с бандлом (в порядке приоритета).

    Args:
        bundle_dir: Папка бандла zapret.

    Returns:
        Список существующих файлов blockcheck2.log / blockcheck.log;
        пустой список, если папка blockcheck не найдена.
    """
    blockcheck_dir = find_blockcheck_dir(bundle_dir)
    if blockcheck_dir is None:
        return []
    return [p for name in LOG_NAMES if (p := blockcheck_dir / name).is_file()]


def protocol_label(protocol: str) -> str:
    """Человекочитаемое имя протокола (неизвестное — заглавными как есть)."""
    return PROTOCOL_LABELS.get(protocol, protocol.upper())


def strategy_name(domain: str, protocol: str) -> str:
    """Имя пресета для импортированной стратегии."""
    return f"blockcheck: {domain} {protocol_label(protocol)}"
