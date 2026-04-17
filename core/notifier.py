import socket
import ssl
import time
import requests
import random
import threading
import os

from core.config_loader import get_config
from core.logger import get_logger

logger = get_logger()

def _get_random_announce(config_dict: dict, default_cmd: str) -> str:
    raw_path = config_dict.get('announce_file', '')
    if raw_path:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        file_path = os.path.abspath(os.path.join(base_dir, raw_path))
        if os.path.exists(file_path):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    lines = [line.strip() for line in f if line.strip()]
                if lines:
                    return random.choice(lines)
            except Exception as e:
                logger.error(f"Fehler beim Lesen der Announce-Datei: {e}")
        else:
            logger.warning(f"Announce-Datei nicht gefunden: {file_path}")

    return config_dict.get('announce_command', default_cmd)

def send_telegram(release_name: str, config: dict):
    bot_token = config.get('bot_token')
    chat_id = config.get('chat_id')

    if not bot_token or not chat_id:
        logger.warning("[red]Telegram: Bot Token oder Chat-ID fehlt in Config![/red]")
        return

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    raw_message = _get_random_announce(config, '🚨 NEW RELEASE:\n<code>{release}</code>')
    message = raw_message.replace('{release}', release_name).replace('{release_name}', release_name)

    try:
        response = requests.post(url, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"}, timeout=10)
        response.raise_for_status()
        logger.info("[bold green]Telegram Announce gesendet![/bold green]")
    except Exception as e:
        logger.error(f"[bold red]Telegram Error:[/bold red] {e}")

def send_discord(release_name: str, config: dict):
    webhook_url = config.get('webhook_url')

    if not webhook_url:
        logger.warning("Discord: Webhook-URL fehlt in Config!")
        return

    raw_message = _get_random_announce(config, '**{release}** is now available.')
    description_text = raw_message.replace('{release}', release_name).replace('{release_name}', release_name)

    data = {
        "embeds": [{
            "title": "🆕 New Release Added!",
            "description": description_text,
            "color": 3066993
        }]
    }

    try:
        response = requests.post(webhook_url, json=data, timeout=10)
        response.raise_for_status()
        logger.info("[green]Discord Webhook erfolgreich gesendet.[/green]")
    except Exception as e:
        logger.error(f"[red]Discord Error:[/red] {e}")

def send_irc_pre(release_name: str, config: dict):
    server = config.get('server')
    port = config.get('port', 6697)
    channel = config.get('channel')
    channel_key = config.get('channel_key', '')
    bot_nick = config.get('bot_nickname', 'PreBot')
    bot_ident = config.get('bot_ident', 'r00tSec')
    server_password = config.get('server_password', '')
    use_ssl = config.get('use_ssl', True)
    init_commands = config.get('init_commands', [])

    if not all([server, channel]):
        logger.error("IRC: Server oder Channel fehlen in der Config!")
        return

    raw = _get_random_announce(config, f"PRIVMSG {channel} :!pre {release_name}")
    msg = raw.replace('{channel}', channel).replace('{release}', release_name).replace('{release_name}', release_name)

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    try:
        raw_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw_socket.settimeout(15)

        if use_ssl:
            irc_socket = context.wrap_socket(raw_socket, server_hostname=server)
        else:
            irc_socket = raw_socket

        irc_socket.connect((server, port))

        def send_raw(cmd):
            irc_socket.send(bytes(cmd + "\r\n", "UTF-8"))

        if server_password:
            send_raw(f"PASS {server_password}")
        send_raw(f"NICK {bot_nick}")
        send_raw(f"USER {bot_ident} 0 * :r00tSec Announce Bot")

        connected = False
        while not connected:
            buffer = irc_socket.recv(4096).decode("UTF-8", errors="ignore")
            for line in buffer.split("\r\n"):
                if "PING" in line:
                    send_raw(line.replace("PING", "PONG"))
                if " 376 " in line or " 422 " in line:
                    connected = True
                    break

        for cmd in init_commands:
            send_raw(cmd)
        if init_commands:
            time.sleep(2)

        if channel_key:
            send_raw(f"JOIN {channel} {channel_key}")
            logger.info(f"Betrete {channel} (mit Channel-Key)...")
        else:
            send_raw(f"JOIN {channel}")
            logger.info(f"Betrete {channel}...")
        time.sleep(2)

        # Den Announce senden
        send_raw(msg)
        logger.info(f"IRC Announce gesendet: {msg}")
        time.sleep(1)

        send_raw("QUIT :r00tSec Releaser out.")
        irc_socket.close()

    except Exception as e:
        logger.error(f"Kritischer IRC Fehler: {e}")

def announce_release(release_name: str):
    """Hauptfunktion für Hintergrund-Announcements."""
    config = get_config().get('announce', {})

    if not config.get('global_enable', False):
        logger.info("Announcements sind global deaktiviert.")
        return

    logger.info(f"[magenta]>>> Sende Announce für '{release_name}'... <<<[/magenta]")

    # Threads MIT daemon=True, damit sie lautlos im Hintergrund feuern
    if config.get('telegram', {}).get('enabled', False):
        threading.Thread(target=send_telegram, args=(release_name, config['telegram']), daemon=True).start()

    if config.get('discord', {}).get('enabled', False):
        threading.Thread(target=send_discord, args=(release_name, config['discord']), daemon=True).start()

    if config.get('irc', {}).get('enabled', False):
        threading.Thread(target=send_irc_pre, args=(release_name, config['irc']), daemon=True).start()