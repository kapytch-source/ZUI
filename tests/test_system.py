"""Тесты системных операций: парсинг статуса timestamps и валидация blockcheck."""

from __future__ import annotations

from pathlib import Path

import pytest

from zapret_gui import system
from zapret_gui.system import (
    BLOCKCHECK_SCRIPTS,
    BlockcheckParams,
    build_blockcheck_env,
    find_blockcheck_dir,
    list_blockcheck_tests,
    parse_timestamps_state,
    run_blockcheck,
)

ENGLISH_OUTPUT = """
Global parameters
-----------------------------------------
Checksum offload:                     disabled
Recv window auto-tuning:              disabled
ECN capability:                       capability on
TCP timestamps:                       disabled
"""

RUSSIAN_OUTPUT = """
Глобальные параметры
-----------------------------------------
Выгрузка контрольных сумм:            отключено
Автонастройка окна приема:            отключено
TCP timestamps:                       включено
"""

# Фрагмент реального русского вывода netsh: заголовки локализованы,
# а строка состояния называется «Метки времени RFC 1323».
REAL_RUSSIAN_NETSH = """
Глобальные параметры TCP
----------------------------------------------
Мощность ECN                      : disabled
Метки времени RFC 1323                 : enabled
"""


def test_parse_timestamps_english() -> None:
    """Строка состояния находится в английском выводе netsh."""
    assert (
        parse_timestamps_state(ENGLISH_OUTPUT)
        == "TCP timestamps:                       disabled"
    )


def test_parse_timestamps_russian() -> None:
    """Строка состояния находится в русском выводе netsh."""
    assert (
        parse_timestamps_state(RUSSIAN_OUTPUT)
        == "TCP timestamps:                       включено"
    )


def test_parse_timestamps_russian_real_netsh() -> None:
    """Строка находится в реальном русском выводе netsh («Метки времени»)."""
    result = parse_timestamps_state(REAL_RUSSIAN_NETSH)
    assert result.startswith("Метки времени RFC 1323")
    assert result.endswith("enabled")


def test_parse_timestamps_not_found() -> None:
    """Если строки нет — пустая строка."""
    assert parse_timestamps_state("какой-то другой вывод") == ""


def test_run_blockcheck_rejects_unknown_script(tmp_path: Path) -> None:
    """Неизвестный скрипт отклоняется до запуска процесса."""
    with pytest.raises(ValueError, match="Неизвестный скрипт"):
        run_blockcheck(tmp_path, "evil.cmd")


def test_find_blockcheck_dir_sibling(tmp_path: Path) -> None:
    """blockcheck рядом с бандлом (раскладка исходного бандла) — находится."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    (tmp_path / "blockcheck").mkdir()
    assert find_blockcheck_dir(bundle) == tmp_path / "blockcheck"


def test_find_blockcheck_dir_inside_has_priority(tmp_path: Path) -> None:
    """blockcheck внутри папки бандла — находится с приоритетом."""
    bundle = tmp_path / "zapret-winws"
    (bundle / "blockcheck").mkdir(parents=True)
    (tmp_path / "blockcheck").mkdir()
    assert find_blockcheck_dir(bundle) == bundle / "blockcheck"


def test_find_blockcheck_dir_missing(tmp_path: Path) -> None:
    """Если blockcheck нигде нет — None."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    assert find_blockcheck_dir(bundle) is None


def test_run_blockcheck_missing_dir_raises(tmp_path: Path) -> None:
    """Без папки blockcheck — FileNotFoundError (в GUI ловится как OSError)."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    with pytest.raises(FileNotFoundError, match="blockcheck"):
        run_blockcheck(bundle, "blockcheck.cmd")


def test_blockcheck_scripts_are_known_files() -> None:
    """Все скрипты из списка — из Known наборов бандла."""
    assert "blockcheck.cmd" in BLOCKCHECK_SCRIPTS
    assert "blockcheck2.cmd" in BLOCKCHECK_SCRIPTS


def test_build_blockcheck_env_defaults() -> None:
    """Параметры по умолчанию: BATCH, standard, только TLS 1.2, без DOMAINS."""
    env = build_blockcheck_env(BlockcheckParams())
    assert env["BATCH"] == "1"
    assert env["TEST"] == "standard"
    assert env["SCANLEVEL"] == "standard"
    assert env["IPVS"] == "4"
    assert env["ENABLE_HTTP"] == "1"
    assert env["ENABLE_HTTPS_TLS12"] == "1"
    assert env["ENABLE_HTTPS_TLS13"] == "0"
    assert env["ENABLE_HTTP3"] == "0"
    assert env["REPEATS"] == "1"
    assert "DOMAINS" not in env


def test_build_blockcheck_env_custom() -> None:
    """Свои параметры переводятся в env; DOMAINS — только если не пуст."""
    env = build_blockcheck_env(
        BlockcheckParams(
            test="custom",
            domains=" a.com b.com ",
            ipvs="46",
            enable_http=False,
            enable_tls13=True,
            repeats=3,
            parallel=True,
            scanlevel="force",
        )
    )
    assert env["TEST"] == "custom"
    assert env["DOMAINS"] == "a.com b.com"
    assert env["IPVS"] == "46"
    assert env["ENABLE_HTTP"] == "0"
    assert env["ENABLE_HTTPS_TLS13"] == "1"
    assert env["REPEATS"] == "3"
    assert env["PARALLEL"] == "1"
    assert env["SCANLEVEL"] == "force"


def test_list_blockcheck_tests(tmp_path: Path) -> None:
    """Каталоги тестов blockcheck2.d перечисляются по алфавиту."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    tests_dir = tmp_path / "blockcheck" / "zapret2" / "blockcheck2.d"
    tests_dir.mkdir(parents=True)
    (tests_dir / "standard").mkdir()
    (tests_dir / "custom").mkdir()
    (tests_dir / "file.txt").write_text("x", encoding="utf-8")
    assert list_blockcheck_tests(bundle) == ["custom", "standard"]


def test_list_blockcheck_tests_missing(tmp_path: Path) -> None:
    """Нет папки blockcheck — пустой список."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    assert list_blockcheck_tests(bundle) == []


def _fake_bundle(tmp_path: Path) -> tuple[Path, Path]:
    """Создать структуру blockcheck + cygwin; вернуть (bundle, blockcheck)."""
    bundle = tmp_path / "zapret-winws"
    blockcheck = tmp_path / "blockcheck"
    for sub in ("zapret", "zapret2"):
        (blockcheck / sub).mkdir(parents=True)
        (blockcheck / sub / "blog.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    bash = tmp_path / "cygwin" / "bin" / "bash.exe"
    bash.parent.mkdir(parents=True)
    bash.write_bytes(b"MZ")
    return bundle, blockcheck


def test_run_blockcheck_launches_bash_with_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Прямой запуск bash: cmd /k, путь с прямыми слешами, env объединяется."""
    bundle, blockcheck = _fake_bundle(tmp_path)
    captured: dict = {}

    class FakePopen:
        def __init__(
            self,
            args: list[str],
            cwd: str | None = None,
            env: dict[str, str] | None = None,
        ) -> None:
            captured["args"] = args
            captured["cwd"] = cwd
            captured["env"] = env

    monkeypatch.setattr(system.subprocess, "Popen", FakePopen)
    run_blockcheck(bundle, "blockcheck2.cmd", env={"BATCH": "1"})
    assert captured["args"] == [
        "cmd",
        "/k",
        str(tmp_path / "cygwin" / "bin" / "bash.exe"),
        "-i",
        str(blockcheck / "zapret2" / "blog.sh").replace("\\", "/"),
    ]
    assert captured["cwd"] == str(blockcheck)
    assert captured["env"] is not None
    assert captured["env"]["BATCH"] == "1"
    assert "PATH" in captured["env"]


def test_run_blockcheck_without_env_has_no_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Без env — Popen получает env=None (наследует окружение родителя)."""
    bundle, _blockcheck = _fake_bundle(tmp_path)
    captured: dict = {}

    class FakePopen:
        def __init__(
            self,
            args: list[str],
            cwd: str | None = None,
            env: dict[str, str] | None = None,
        ) -> None:
            captured["env"] = env

    monkeypatch.setattr(system.subprocess, "Popen", FakePopen)
    run_blockcheck(bundle, "blockcheck.cmd")
    assert captured["env"] is None
