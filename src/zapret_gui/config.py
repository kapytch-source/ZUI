"""Конфигурация GUI: настройки приложения и стратегии обхода DPI."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Плейсхолдер в аргументах стратегии, заменяемый на путь к папке бандла.
BUNDLE_PLACEHOLDER = "{BUNDLE}"

# Корень проекта: откуда искать bundle/, config/, assets/.
# - обычный запуск из исходников: корень = проект на диске (src/zapret_gui -> ..\..\);
# - запуск из собранного PyInstaller exe: корень = папка, где лежит .exe
#   (рядом с ним кладутся bundle/, assets/ и config/).
if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Папка бандла zapret по умолчанию: копия внутри проекта (bundle/zapret-winws),
# поэтому конфиг переносим между машинами без правок абсолютных путей.
DEFAULT_BUNDLE_DIR = str(PROJECT_ROOT / "bundle" / "zapret-winws")

# Путь к файлу конфигурации по умолчанию (рядом с пакетом, в проекте).
CONFIG_PATH = PROJECT_ROOT / "config" / "strategies.json"

# Иконка приложения (щит с «Z»): трей, заголовок окна, будущий .exe.
ICON_PATH = PROJECT_ROOT / "assets" / "icon.png"


@dataclass
class Strategy:
    """Одна стратегия запуска zapret: движок и аргументы командной строки.

    Аргументы передаются движку как есть (без shell), поэтому кавычки из
    .cmd-файлов сюда не переносятся — их расставляет subprocess.list2cmdline.
    """

    name: str
    engine: str = "winws2.exe"
    args: list[str] = field(default_factory=list)

    def build_command(self, bundle_dir: Path) -> list[str]:
        """Собрать полную командную строку запуска движка.

        Args:
            bundle_dir: Папка бандла zapret (содержит winws2.exe, lua, files).

        Returns:
            Список аргументов: [путь к движку, ...аргументы стратегии
            с заменённым плейсхолдером {BUNDLE}].
        """
        args = [a.replace(BUNDLE_PLACEHOLDER, str(bundle_dir)) for a in self.args]
        return [str(bundle_dir / self.engine), *args]


@dataclass
class AppConfig:
    """Конфигурация приложения: настройки поведения и список стратегий."""

    bundle_dir: str = DEFAULT_BUNDLE_DIR
    # Сворачивать ли окно в трей при закрытии (иначе — выходить из приложения).
    minimize_to_tray: bool = True
    strategies: list[Strategy] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        """Загрузить конфигурацию из JSON-файла.

        Если файл отсутствует, возвращается конфигурация по умолчанию
        (папка бандла из DEFAULT_BUNDLE_DIR, стратегии пустые).

        Args:
            path: Путь к JSON-файлу конфигурации (по умолчанию CONFIG_PATH).

        Returns:
            Загруженная или пустая конфигурация.
        """
        path = path or CONFIG_PATH
        if not path.exists():
            return cls()
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        strategies = [
            Strategy(
                name=item["name"],
                engine=item.get("engine", "winws2.exe"),
                args=list(item.get("args", [])),
            )
            for item in data.get("strategies", [])
        ]
        bundle_dir = str(data.get("bundle_dir", DEFAULT_BUNDLE_DIR))
        if not Path(bundle_dir).is_dir():
            # Сохранённый путь с другой машины/диска — откатываемся
            # на бандл внутри проекта, чтобы GUI не требовал ручных правок.
            bundle_dir = DEFAULT_BUNDLE_DIR
        return cls(
            bundle_dir=bundle_dir,
            minimize_to_tray=bool(data.get("minimize_to_tray", True)),
            strategies=strategies,
        )

    def save(self, path: Path | None = None) -> None:
        """Сохранить конфигурацию в JSON-файл (создавая папку при необходимости).

        Args:
            path: Путь к JSON-файлу конфигурации (по умолчанию CONFIG_PATH).
        """
        path = path or CONFIG_PATH
        data = {
            "bundle_dir": self.bundle_dir,
            "minimize_to_tray": self.minimize_to_tray,
            "strategies": [
                {"name": s.name, "engine": s.engine, "args": s.args}
                for s in self.strategies
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
