"""Тесты парсера логов blockcheck2: вердикты, дедупликация, аргументы."""

from __future__ import annotations

from pathlib import Path

import pytest

from zapret_gui import config as cfg
from zapret_gui.blockcheck_log import (
    find_blockcheck_logs,
    parse_blockcheck_log,
    protocol_label,
    strategy_name,
)

# Фрагмент реального лога: успех, провал, шум cygwin, тест IP-блока и
# строка «checking without DPI bypass».
LOG_SAMPLE = """\
* script : standard/20-multi.sh
- curl_test_https_tls12 ipv4 youtube.com : winws2 --wf-l3=ipv4 --lua-desync=wssize
!!!!! AVAILABLE !!!!!
- curl_test_https_tls12 ipv4 youtube.com : winws2 --lua-desync=multidisorder:pos=1
curl: (28) Connection timed out after 2013 milliseconds
UNAVAILABLE code=28
- curl_test_https_tls12 ipv4 rutracker.org : winws2 --lua-desync=luaexec:code=desync
      0 [main] winws2 (4396) child_copy: cygheap read copy failed
!!!!! AVAILABLE !!!!!
> testing youtube.com on 192.0.43.8 (iana.org)
!!!!! AVAILABLE !!!!!
- checking without DPI bypass
"""


def test_parse_success_and_failures() -> None:
    """Собраны только успешные стратегии; провал и тест IP-блока отброшены."""
    found = parse_blockcheck_log(LOG_SAMPLE)
    assert [f.domain for f in found] == ["youtube.com", "rutracker.org"]
    assert found[0].protocol == "https_tls12"
    assert found[0].ip_version == "ipv4"
    assert found[0].engine == "winws2"
    assert found[0].args[0] == "--wf-l3=ipv4"
    assert found[0].line_no == 2


def test_parse_dedup() -> None:
    """Одинаковая стратегия сохраняется один раз."""
    doubled = LOG_SAMPLE + LOG_SAMPLE
    assert len(parse_blockcheck_log(doubled)) == 2


def test_parse_attempt_prefix() -> None:
    """В параллельном режиме вердикт имеет префикс [attempt N] — это успех."""
    text = (
        "- curl_test_http ipv6 example.com : winws2 --fake-tcp=once\n"
        "[attempt 1] AVAILABLE\n"
    )
    found = parse_blockcheck_log(text)
    assert len(found) == 1
    assert found[0].domain == "example.com"
    assert found[0].protocol == "http"


def test_parse_preserves_quotes() -> None:
    """Одинарные кавычки — lua-литералы winws2; аргумент сохраняется как в логе."""
    found = parse_blockcheck_log(
        "- curl_test_https_tls12 ipv4 a.com : winws2 "
        "--lua-init=fake=tls_mod(fake,'rnd')\n!!!!! AVAILABLE !!!!!\n"
    )
    assert found[0].args == ("--lua-init=fake=tls_mod(fake,'rnd')",)


def test_parse_quoted_segment_with_space() -> None:
    """Сегмент в кавычках с пробелом — один аргумент, кавычки сохранены."""
    found = parse_blockcheck_log(
        "- curl_test_http ipv4 a.com : winws2 --lua-init='fake mod' --x=1\n"
        "!!!!! AVAILABLE !!!!!\n"
    )
    assert found[0].args == ("--lua-init='fake mod'", "--x=1")


def test_parse_unbalanced_quote() -> None:
    """Несбалансированная кавычка не роняет парсер: остаток — один аргумент."""
    found = parse_blockcheck_log(
        "- curl_test_http ipv4 a.com : winws2 --x=foo'bar\n!!!!! AVAILABLE !!!!!\n"
    )
    assert found[0].args == ("--x=foo'bar",)


def test_parse_empty() -> None:
    """Пустой лог и текст без тестов — пустой список."""
    assert parse_blockcheck_log("") == []
    assert parse_blockcheck_log("просто текст\n") == []


def test_labels_and_names() -> None:
    """Метки протоколов и имена пресетов."""
    assert protocol_label("https_tls12") == "TLS 1.2"
    assert protocol_label("http3") == "QUIC"
    assert protocol_label("weird") == "WEIRD"
    assert strategy_name("a.com", "https_tls12") == "blockcheck: a.com TLS 1.2"


def test_find_blockcheck_logs(tmp_path: Path) -> None:
    """Логи находятся рядом с бандлом в порядке приоритета."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    bc = tmp_path / "blockcheck"
    bc.mkdir()
    (bc / "blockcheck.log").write_text("old", encoding="utf-8")
    (bc / "blockcheck2.log").write_text("new", encoding="utf-8")
    assert find_blockcheck_logs(bundle) == [
        bc / "blockcheck2.log",
        bc / "blockcheck.log",
    ]
    (bc / "blockcheck.log").unlink()
    (bc / "blockcheck2.log").unlink()
    assert find_blockcheck_logs(bundle) == []


def test_real_bundle_log() -> None:
    """Реальный лог blockcheck парсится, если в нём есть доступные стратегии.

    Лог — пересоздаваемый артефакт: после прогона без результата
    (все стратегии UNAVAILABLE) инварианты проверять не на чем, поэтому skip.
    """
    log = cfg.PROJECT_ROOT / "bundle" / "blockcheck" / "blockcheck2.log"
    if not log.exists():
        pytest.skip("ЛОГ blockcheck отсутствует в проекте")
    text = log.read_text(encoding="utf-8", errors="replace")
    found = parse_blockcheck_log(text)
    if not found:
        pytest.skip("в логе нет доступных стратегий (прогон без результата)")
    assert all(f.engine == "winws2" for f in found)
    assert all(f.args for f in found)
    assert all(f.line_no > 0 for f in found)
    assert all(f.domain for f in found)
    # Регрессия: кавычки lua-литералов не должны съедаться парсером.
    broken = [a for f in found for a in f.args if "tls_mod(fake_default_tls,rnd)" in a]
    assert not broken, f"кавычки lua-литералов потеряны: {broken}"
