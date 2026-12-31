import logging
from rich.logging import RichHandler
from core.config_loader import get_config, resolve_path

def setup_logger(silent_cli=False):
    """
    Richtet das globale Logging ein.
    Schreibt ALLE Logs in die Datei 'releaser.log'.
    Schreibt INFOs und formatierte Logs (Rich) in die Konsole (falls nicht silent).
    """
    config = get_config()

    config_log_level_str = config.get('general', {}).get('log_level', 'INFO').upper()
    log_level = getattr(logging, config_log_level_str, logging.INFO)

    is_silent = silent_cli or config.get('general', {}).get('silent_mode', False)

    logger = logging.getLogger("Releaser")
    logger.setLevel(logging.DEBUG)

    if logger.hasHandlers():
        logger.handlers.clear()

    # -------------------------------------------------------------
    # 1. FILE HANDLER (Die "Blackbox", schreibt alles mit Zeitstempel)
    # -------------------------------------------------------------
    file_formatter = logging.Formatter('%(asctime)s | %(levelname)-8s | %(module)-12s | %(message)s')

    file_handler = logging.FileHandler(resolve_path("releaser.log"), mode='a', encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    # -------------------------------------------------------------
    # 2. CONSOLE HANDLER (Bunte CLI via Rich)
    # -------------------------------------------------------------
    if not is_silent:
        console_handler = RichHandler(
            rich_tracebacks=True,
            markup=True,
            show_time=False,
            show_path=False
        )
        console_handler.setLevel(log_level)
        console_formatter = logging.Formatter("%(message)s")
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)

    return logger

def get_logger():
    return logging.getLogger("Releaser")
