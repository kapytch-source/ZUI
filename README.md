# Zapret GUI

Локальная GUI-оболочка для управления [zapret2](https://github.com/bol-van/zapret2)
(движок `winws2.exe`) в составе сборки [zapret-win-bundle](https://github.com/bol-van/zapret-win-bundle) на Windows.

GUI — тонкий wrapper: не редактирует файлы бандла, а только собирает командную строку
движка из стратегий в `config/strategies.json` и запускает её от имени администратора.

## Возможности

- Выбор стратегии и запуск/остановка/перезапуск `winws2.exe`;
- статус: запущено через GUI, запущено вне GUI, остановлено;
- лог движка в реальном времени (буфер 5000 строк);
- вкл/выкл TCP timestamps (нужны для ts-десинхронизации);
- установка/удаление службы Windows для автозапуска (экспериментально);
- запуск `blockcheck*` в отдельном окне (интерактивный, только с остановленным zapret);
- сворачивание в системный трей: крестик скрывает окно, zapret продолжает работать;
  выход — только через меню трея («Выход» спросит, останавливать ли zapret);
- окно «Настройки»: папка бандла и чекбокс «Сворачивать в трей при закрытии»
  (если снять — при закрытии окна программа завершится, как раньше).

## Требования

- Windows 10/11 x64, права администратора (драйвер WinDivert);
- установленный бандл zapret-win-bundle (по умолчанию `E:\temp\zapret-win-bundle-master\zapret-winws`);
- [uv](https://docs.astral.sh/uv/) и Python 3.12+.

## Запуск

```bash
uv sync
uv run zapret-gui        # или uv run python -m zapret_gui
```

При запуске без прав администратора приложение перезапустит себя через UAC-запрос.
Повышенный процесс стартует через `pythonw.exe`, поэтому лишнее чёрное окно
терминала не появляется; все дочерние команды (`winws2.exe`, `netsh`, `sc`)
запускаются без консольного окна (исключение — blockcheck, ему нужно видимое окно).

## Конфигурация

`config/strategies.json`:

```json
{
  "bundle_dir": "E:\\temp\\zapret-win-bundle-master\\zapret-winws",
  "minimize_to_tray": true,
  "strategies": [
    {
      "name": "preset2: YouTube + общий",
      "engine": "winws2.exe",
      "args": ["--wf-tcp-out=80,443", "--lua-init=@{BUNDLE}\\lua\\zapret-lib.lua"]
    }
  ]
}
```

- `{BUNDLE}` в аргументах заменяется на путь к папке бандла;
- `minimize_to_tray` — поведение крестика: `true` — свернуть в трей, `false` — выйти;
- кавычки не нужны — команда передаётся в subprocess без shell;
- папку бандла и `minimize_to_tray` можно менять в окне «Настройки» (сохраняются
  в этот же файл); после ручной правки файла нажмите «Перечитать конфиг» в GUI.

## Проверки

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest
```

## Сборка в один exe (опционально)

```bash
uv pip install pyinstaller
uv run pyinstaller --noconfirm --onefile --windowed --name zapret-gui src/zapret_gui/__main__.py
```

## Предупреждения

- Останавливайте zapret перед запуском blockcheck и перед любыми ручными правками
  фильтра WinDivert — иначе стратегия перезапустится со старыми параметрами.
- Служба Windows — экспериментальная функция; при проблемах используйте штатные
  скрипты бандла (`service_stop.cmd`, `service_del.cmd`).
- Антивирусы могут реагировать на драйвер WinDivert — это нормально, см. readme бандла.