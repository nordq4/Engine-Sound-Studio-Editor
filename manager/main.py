"""Entry point for TS-Sound-Studio Desktop Manager."""

from __future__ import annotations

import logging
import sys

from manager.core.paths import get_log_file


def configure_logging() -> None:
    log_path = get_log_file()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def main() -> None:
    configure_logging()
    start_minimized = "--minimized" in sys.argv
    from manager.ui.app import TSSoundStudioApp

    app = TSSoundStudioApp(start_minimized=start_minimized)
    app.mainloop()


if __name__ == "__main__":
    main()
