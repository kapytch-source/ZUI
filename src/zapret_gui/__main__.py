"""Точка входа: проверка прав администратора и запуск GUI."""

from __future__ import annotations

import sys


def main() -> int:
    """Точка входа приложения.

    Движок zapret требует прав администратора (драйвер WinDivert), поэтому
    при запуске без повышения приложение перезапускается себя через UAC
    и завершается.

    Returns:
        Код возврата процесса.
    """
    from zapret_gui.system import is_admin, relaunch_as_admin

    if not is_admin():
        code = relaunch_as_admin()
        if code <= 32:
            # Пользователь отклонил запрос UAC или запуск не удался.
            print("Не получены права администратора, выход.", file=sys.stderr)
            return 1
        return 0

    from zapret_gui.ui.main_window import run_app

    return run_app()


if __name__ == "__main__":
    raise SystemExit(main())
