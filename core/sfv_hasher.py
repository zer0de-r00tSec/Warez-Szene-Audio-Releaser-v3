import os
import zlib
import concurrent.futures
from core.config_loader import get_config
from core.logger import get_logger
from core.renamer import to_ascii

logger = get_logger()

def calculate_crc32(file_path: str) -> tuple:
    """
    Berechnet den CRC32-Hash einer einzelnen Datei extrem RAM-schonend in Chunks.
    Gibt ein Tuple (Dateiname, Hash) zurück.
    """
    crc = 0
    try:
        # Wir lesen in 1 MB Blöcken, um den Arbeitsspeicher nicht zu überlasten
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                crc = zlib.crc32(chunk, crc)

        # Formatiert den Hash als 8-stelligen Hex-String
        return os.path.basename(file_path), f"{crc & 0xFFFFFFFF:08x}"
    except Exception as e:
        logger.error(f"Fehler beim Hashing von {file_path}: {e}")
        raise

def create_sfv(release_dir: str, release_name: str, file_list: list):
    """
    Erstellt die .sfv Datei für eine Liste von Dateien.
    Nutzt Multithreading, um alle RAR-Dateien gleichzeitig zu hashen.
    """
    config = get_config()

    if not config.get('meta_files', {}).get('generate_sfv', True):
        logger.info("SFV-Erstellung ist deaktiviert. Überspringe...")
        return

    uppercase = config.get('meta_files', {}).get('sfv_uppercase', True)
    max_threads = config.get('general', {}).get('max_threads', 10)

    sfv_path = os.path.join(release_dir, f"{release_name}.sfv")
    logger.info(f"Berechne CRC32-Hashes für {len(file_list)} Dateien (mit {max_threads} Threads)...")

    results = []

    # Hier kommt die Magie: Multithreading!
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_threads) as executor:
        # Startet das Hashing für alle Dateien gleichzeitig im Hintergrund
        future_to_file = {executor.submit(calculate_crc32, path): path for path in file_list}

        # Sobald eine Datei fertig ist, schnappen wir uns das Ergebnis
        for future in concurrent.futures.as_completed(future_to_file):
            file_name, file_hash = future.result()

            if uppercase:
                file_hash = file_hash.upper()
            results.append(f"{file_name} {file_hash}")

    results.sort()

    try:
        with open(sfv_path, 'w', encoding='utf-8') as sfv_file:
            # Optionaler Kommentar aus der Config, leer = keiner
            for line in str(config.get('meta_files', {}).get('sfv_comment') or '').splitlines():
                sfv_file.write(f"; {to_ascii(line)}\n")

            for line in results:
                sfv_file.write(f"{line}\n")

        logger.info(f"[green]Erfolgreich:[/green] SFV gespeichert -> {os.path.basename(sfv_path)}")
    except Exception as e:
        logger.error(f"[red]Fehler beim Schreiben der SFV-Datei:[/red] {e}")
        raise
