"""Тесты конфигурации: сборка команд и round-trip load/save."""

from __future__ import annotations

import json
from pathlib import Path

from zapret_gui.config import (
    BUNDLE_PLACEHOLDER,
    DEFAULT_BUNDLE_DIR,
    ICON_PATH,
    AppConfig,
    Strategy,
)


def test_icon_asset_exists() -> None:
    """Иконка приложения лежит в репозитории (assets/icon.png)."""
    assert ICON_PATH.is_file(), f"нет иконки: {ICON_PATH}"


def test_load_falls_back_when_bundle_dir_missing(tmp_path: Path) -> None:
    """Несуществующий bundle_dir из чужого конфига -> дефолт проекта."""
    cfg_file = tmp_path / "strategies.json"
    cfg_file.write_text(
        json.dumps({"bundle_dir": "Z:/no/such/bundle", "strategies": []}),
        encoding="utf-8",
    )
    loaded = AppConfig.load(cfg_file)
    assert loaded.bundle_dir == DEFAULT_BUNDLE_DIR


def test_load_keeps_existing_bundle_dir(tmp_path: Path) -> None:
    """Существующий bundle_dir из конфига сохраняется как есть."""
    cfg_file = tmp_path / "strategies.json"
    cfg_file.write_text(
        json.dumps({"bundle_dir": str(tmp_path), "strategies": []}),
        encoding="utf-8",
    )
    loaded = AppConfig.load(cfg_file)
    assert loaded.bundle_dir == str(tmp_path)


def test_build_command_replaces_placeholder() -> None:
    """Плейсхолдер {BUNDLE} заменяется на путь к папке бандла."""
    bundle = Path("E:/bundle")
    strategy = Strategy(
        name="тест",
        args=[
            f"--lua-init=@{BUNDLE_PLACEHOLDER}\\lua\\zapret-lib.lua",
            f"--hostlist={BUNDLE_PLACEHOLDER}\\youtube.txt",
        ],
    )
    command = strategy.build_command(bundle)
    assert command[0] == str(bundle / "winws2.exe")
    assert command[1] == f"--lua-init=@{bundle / 'lua' / 'zapret-lib.lua'}"
    assert command[2] == f"--hostlist={bundle / 'youtube.txt'}"


def test_build_command_default_engine() -> None:
    """По умолчанию используется winws2.exe."""
    strategy = Strategy(name="тест", args=["--wf-tcp=443"])
    command = strategy.build_command(Path("E:/bundle"))
    assert command[0].endswith("winws2.exe")


def test_config_round_trip(tmp_path: Path) -> None:
    """Сохранение и загрузка конфигурации дают тот же результат."""
    path = tmp_path / "config" / "strategies.json"
    original = AppConfig(
        # bundle_dir должен существовать: load() откатывает несуществующие
        # пути на дефолт проекта (переносимость конфига между машинами).
        bundle_dir=str(tmp_path),
        minimize_to_tray=False,
        strategies=[Strategy(name="a", args=["--x=1"]), Strategy(name="б", args=[])],
    )
    original.save(path)
    loaded = AppConfig.load(path)
    assert loaded.bundle_dir == str(tmp_path)
    assert loaded.minimize_to_tray is False
    assert [s.name for s in loaded.strategies] == ["a", "б"]
    assert loaded.strategies[0].args == ["--x=1"]
    assert loaded.strategies[1].args == []


def test_load_missing_file_returns_default(tmp_path: Path) -> None:
    """Если файла нет — конфигурация по умолчанию без стратегий."""
    loaded = AppConfig.load(tmp_path / "nope.json")
    assert loaded.strategies == []
    assert loaded.bundle_dir  # не пустая
    assert loaded.minimize_to_tray is True


def test_load_project_config() -> None:
    """Конфиг проекта содержит стратегии и валидные пути бандла."""
    project_config = (
        Path(__file__).resolve().parent.parent / "config" / "strategies.json"
    )
    if not project_config.exists():
        return  # конфиг может отсутствовать в чистой копии репозитория
    loaded = AppConfig.load(project_config)
    assert loaded.strategies, "в конфиге проекта должны быть стратегии"
    for strategy in loaded.strategies:
        command = strategy.build_command(Path(loaded.bundle_dir))
        assert Path(command[0]).name.lower() in {"winws.exe", "winws2.exe"}
