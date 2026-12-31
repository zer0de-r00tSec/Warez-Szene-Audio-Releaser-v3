import yaml
import os

_config_cache = None

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def resolve_path(path: str) -> str:
    """Relative Pfade gelten ab dem Projektordner, egal von wo aus gestartet wird."""
    return os.path.abspath(os.path.join(BASE_DIR, path))

def _merge(base: dict, extra: dict) -> dict:
    """Übernimmt Werte aus extra, ohne die übrigen Einträge eines Abschnitts zu verlieren."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base

def load_config():
    global _config_cache

    if _config_cache is not None:
        return _config_cache

    config_path = os.path.join(BASE_DIR, 'config', 'config.yml')

    # >>> HIER IST DER TRICK <<<
    # Wir importieren den Logger erst hier drinnen. Dadurch kann die Datei
    # beim Start komplett von Python eingelesen werden, ohne den Logger zu triggern.
    from core.logger import get_logger
    logger = get_logger()

    if not os.path.exists(config_path):
        print(f"Konfigurationsdatei '{config_path}' nicht gefunden! Nutze leeres Standard-Dict.")
        _config_cache = {}
        return _config_cache

    try:
        with open(config_path, 'r', encoding='utf-8') as file:
            _config_cache = yaml.safe_load(file)
            if _config_cache is None: 
                _config_cache = {}

        # Persönliche Werte (Token, Passwörter), die nicht auf GitHub landen sollen
        local_path = os.path.join(BASE_DIR, 'config', 'config.local.yml')
        if os.path.exists(local_path):
            with open(local_path, 'r', encoding='utf-8') as file:
                _merge(_config_cache, yaml.safe_load(file) or {})
    except yaml.YAMLError as e:
        raise RuntimeError(f"Syntax-Fehler beim Lesen der YAML-Datei: {e}")

    return _config_cache

def get_config():
    if _config_cache is None:
        return load_config()
    return _config_cache
