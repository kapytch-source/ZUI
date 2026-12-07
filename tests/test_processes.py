"""Тесты менеджера процессов: коллектор логов и поиск процессов zapret."""

from __future__ import annotations

import io

from zapret_gui.processes import ENGINE_NAMES, LogCollector, ZapretProcessManager


def test_log_collector_pump_and_tail() -> None:
    """Коллектор собирает строки и отдаёт хвост."""
    collector = LogCollector(None)
    collector._pump(io.StringIO("первая\nвторая\nтретья\n"))
    assert collector.total == 3
    assert collector.tail(2) == ["вторая", "третья"]


def test_log_collector_maxlen_drops_old() -> None:
    """При переполнении старые строки отбрасываются."""
    collector = LogCollector(None, maxlen=3)
    collector._pump(io.StringIO("\n".join(f"строка {i}" for i in range(10))))
    assert collector.total == 3
    assert collector.tail(10) == ["строка 7", "строка 8", "строка 9"]


def test_log_collector_without_stream() -> None:
    """Коллектор без потока не падает и пуст."""
    collector = LogCollector(None)
    assert collector.total == 0
    assert collector.tail() == []


def test_find_running_returns_list() -> None:
    """Поиск процессов zapret возвращает список (пустой, если ничего не запущено)."""
    result = ZapretProcessManager.find_running()
    assert isinstance(result, list)


def test_engine_names_lowercase() -> None:
    """Имена движков хранятся в нижнем регистре для сравнения."""
    assert all(name == name.lower() for name in ENGINE_NAMES)


def test_managed_not_running_initially() -> None:
    """Новый менеджер ничего не контролирует."""
    manager = ZapretProcessManager()
    assert not manager.is_managed_running()
    assert manager.pid is None
    assert manager.collector is None
