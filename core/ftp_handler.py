import os
import ftplib
import concurrent.futures
from pathlib import Path

# Für SFTP
import paramiko

from core.config_loader import get_config
from core.logger import get_logger

logger = get_logger()

# =====================================================================
# HILFSFUNKTIONEN FÜR FTP / FTPS
# =====================================================================
def _create_remote_dir_ftp(ftp: ftplib.FTP, remote_dir: str):
    """Navigiert in den Zielordner auf dem FTP und erstellt fehlende Ordner."""
    folders = [f for f in remote_dir.replace('\\', '/').split('/') if f]
    ftp.cwd('/')
    for folder in folders:
        try:
            ftp.cwd(folder)
        except ftplib.error_perm:
            ftp.mkd(folder)
            ftp.cwd(folder)

def _upload_single_file_ftp(file_path: str, remote_dir: str, config: dict) -> bool:
    host = config['host']
    port = config.get('port', 21)
    user = config['username']
    passwd = config['password']
    use_tls = (config.get('protocol', 'ftp').lower() == 'ftps')
    
    file_name = os.path.basename(file_path)

    try:
        ftp = ftplib.FTP_TLS() if use_tls else ftplib.FTP()
        ftp.connect(host, port)
        ftp.login(user, passwd)
        if use_tls:
            ftp.prot_p()

        _create_remote_dir_ftp(ftp, remote_dir)

        with open(file_path, 'rb') as f:
            ftp.storbinary(f'STOR {file_name}', f, 8192)

        ftp.quit()
        logger.info(f"FTP Upload OK: {file_name}")
        return True

    except Exception as e:
        logger.error(f"FTP Fehler bei {file_name}: {e}")
        return False

# =====================================================================
# HILFSFUNKTIONEN FÜR SFTP (SSH)
# =====================================================================
def _create_remote_dir_sftp(sftp: paramiko.SFTPClient, remote_dir: str):
    """Erstellt Ordner auf dem SFTP-Server, falls sie fehlen."""
    folders = [f for f in remote_dir.replace('\\', '/').split('/') if f]
    current_dir = '/'
    
    for folder in folders:
        current_dir = f"{current_dir.rstrip('/')}/{folder}"
        try:
            sftp.stat(current_dir)
        except IOError:
            sftp.mkdir(current_dir)

def _upload_single_file_sftp(file_path: str, remote_dir: str, config: dict) -> bool:
    host = config['host']
    port = config.get('port', 22)
    user = config['username']
    passwd = config['password']
    
    file_name = os.path.basename(file_path)
    remote_file_path = f"{remote_dir.rstrip('/')}/{file_name}"

    try:
        # SSH Client aufbauen
        transport = paramiko.Transport((host, port))
        transport.connect(username=user, password=passwd)
        sftp = paramiko.SFTPClient.from_transport(transport)

        _create_remote_dir_sftp(sftp, remote_dir)

        # Upload
        sftp.put(file_path, remote_file_path)

        sftp.close()
        transport.close()
        logger.info(f"SFTP Upload OK: {file_name}")
        return True

    except Exception as e:
        logger.error(f"SFTP Fehler bei {file_name}: {e}")
        return False


# =====================================================================
# HAUPTFUNKTION (Multithreaded Upload)
# =====================================================================
def upload_release(release_dir: str, release_name: str):
    """
    Sammelt alle lokalen Dateien, lädt Meta-Dateien zuerst hoch
    und nutzt dann Multithreading für die Audio-Files (FTP/FTPS/SFTP).
    """
    main_config = get_config()
    ftp_config = main_config.get('ftp', {})

    if not ftp_config.get('enabled', False):
        logger.info("Upload ist deaktiviert. Überspringe...")
        return

    protocol = ftp_config.get('protocol', 'ftp').lower()
    base_remote_dir = ftp_config.get('upload_dir', '/uploads/MP3')
    max_threads = main_config.get('general', {}).get('max_threads', 3)

    target_remote_dir = f"{base_remote_dir.rstrip('/')}/{release_name}"
    logger.info(f"[{protocol.upper()}] Sammle Dateien für Upload in: {target_remote_dir}")

    # Dateien sammeln
    priority_files = []
    normal_tasks = []
    root_path = Path(release_dir)
    
    for file_path in root_path.rglob('*'):
        if not file_path.is_file():
            continue

        rel_path = file_path.relative_to(root_path)
        parent_str = str(rel_path.parent).replace('\\', '/')
        remote_dest = target_remote_dir if parent_str == '.' else f"{target_remote_dir}/{parent_str}"
        filename = file_path.name.lower()

        # Meta-Dateien (.sfv, .nfo) priorisieren!
        if parent_str == '.' and filename.endswith(('.sfv', '.nfo')):
            priority_files.append((str(file_path), remote_dest))
        else:
            normal_tasks.append((str(file_path), remote_dest))

    # Entscheide, welche Upload-Funktion genutzt wird
    upload_func = _upload_single_file_sftp if protocol == 'sftp' else _upload_single_file_ftp

    # 1. Meta-Dateien hochladen (Synchron, damit der Dump-Bot die Info hat)
    if priority_files:
        logger.info("Lade Meta-Dateien hoch (Prio 1)...")
        for local_file, remote_dest in priority_files:
            if not upload_func(local_file, remote_dest, ftp_config):
                logger.error("Kritischer Fehler: Meta-Upload fehlgeschlagen. Abbruch!")
                return

    # 2. Audio-Dateien hochladen (Multithreaded)
    if normal_tasks:
        logger.info(f"Starte Multithreaded-Upload der restlichen {len(normal_tasks)} Dateien...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_threads) as executor:
            futures = [
                executor.submit(upload_func, local_file, remote_dest, ftp_config)
                for local_file, remote_dest in normal_tasks
            ]
            concurrent.futures.wait(futures)

    logger.info("[bold green]✔ Komplettes Release hochgeladen![/bold green]")
