"""Point d'entrée principal de Ramuntxo — Assistant Vocal Personnel (PC Windows)."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.config import LOGS_DIR


def setup_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / "ramuntxo.log"
    handlers: list[logging.Handler] = [logging.FileHandler(log_file, encoding="utf-8")]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )

    def _excepthook(exc_type, exc_value, exc_tb):
        logging.critical("Erreur non gérée au démarrage de Ramuntxo", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = _excepthook


def main() -> None:
    parser = argparse.ArgumentParser(description="Ramuntxo — Assistant Vocal Personnel (PC Windows)")
    parser.add_argument("--no-stt", action="store_true", help="Démarrer sans capture micro continue")
    parser.add_argument("--silent-start", action="store_true", help="Ne pas annoncer 'Ramuntxo prêt' au démarrage")
    args = parser.parse_args()

    setup_logging()
    from desktop.gui import RamuntxoDesktopApp

    app = RamuntxoDesktopApp(
        headless_announce_ready=not args.silent_start,
        start_stt=not args.no_stt,
    )
    app.run()


if __name__ == "__main__":
    main()
