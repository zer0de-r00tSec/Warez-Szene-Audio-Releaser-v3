import os
import html
import random
import socket
import ssl
import threading
import time

import requests

from core.config_loader import get_config
from core.logger import get_logger

logger = get_logger()


def _get_random_announce(config_dict: dict, default_cmd: str) -> str:
    raw_path = config_dict.get("announce_file", "")
    if raw_path:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        file_path = raw_path if os.path.isabs(raw_path) else os.path.abspath(os.path.join(base_dir, raw_path))

        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip()]
                if lines:
                    return random.choice(lines)
            except Exception as e:
                logger.error(f"Fehler beim Lesen der Announce-Datei: {e}")
        else:
            logger.warning(f"Announce-Datei nicht gefunden: {file_path}")

    return config_dict.get("announce_command", default_cmd)


def _format_message(template: str, release_name: str, channel: str = "") -> str:
    return (
        template.replace("{channel}", channel)
        .replace("{release}", release_name)
        .replace("{release_name}", release_name)
    )


def send_telegram(release_name: str, config: dict):
    bot_token = (config.get("bot_token") or "").strip()
    chat_id = (config.get("chat_id") or "").strip()

    if not bot_token or not chat_id:
        logger.warning("[red]Telegram: Bot Token oder Chat-ID fehlt in Config![/red]")
        return

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    raw_message = _get_random_announce(config, "🚨 NEW RELEASE:\n<code>{release}</code>")

    # Release-Name escapen, damit <, > und & den HTML-Parser nicht sprengen.
    safe_release = html.escape(release_name, quote=False)
    message = _format_message(raw_message, safe_release)

    try:
        response = requests.post(
            url,
            json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
            timeout=10,
        )
        response.raise_for_status()
        logger.info("[bold green]Telegram Announce gesendet![/bold green]")
    except Exception as e:
        logger.error(f"[bold red]Telegram Error:[/bold red] {e}")


def send_discord(release_name: str, config: dict):
    webhook_url = (config.get("webhook_url") or "").strip()

    if not webhook_url:
        logger.warning("Discord: Webhook-URL fehlt in Config!")
        return

    raw_message = _get_random_announce(config, "**{release}** is now available.")
    description_text = _format_message(raw_message, release_name)

    data = {
        "embeds": [{
            "title": "🆕 New Release Added!",
            "description": description_text,
            "color": 3066993,
        }]
    }

    try:
        response = requests.post(webhook_url, json=data, timeout=10)
        response.raise_for_status()
        logger.info("[green]Discord Webhook erfolgreich gesendet.[/green]")
    except Exception as e:
        logger.error(f"[red]Discord Error:[/red] {e}")


def send_irc_pre(release_name: str, config: dict):
    server = config.get("server")
    port = int(config.get("port", 6697))
    channel = config.get("channel")
    channel_key = config.get("channel_key", "")
    bot_nick = config.get("bot_nickname", "PreBot")
    bot_ident = config.get("bot_ident", "r00tSec")
    server_password = config.get("server_password", "")
    use_ssl = config.get("use_ssl", True)
    verify_ssl = config.get("verify_ssl", True)
    init_commands = config.get("init_commands", [])

    if not all([server, channel]):
        logger.error("IRC: Server oder Channel fehlen in der Config!")
        return

    raw = _get_random_announce(config, f"PRIVMSG {channel} :!pre {release_name}")
    msg = _format_message(raw, release_name, channel)

    # Wenn die Announce-Datei nur den Text enthält, automatisch PRIVMSG ergänzen.
    if not msg.upper().startswith(("PRIVMSG ", "NOTICE ")):
        msg = f"PRIVMSG {channel} :{msg}"

    context = ssl.create_default_context()
    if not verify_ssl:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    sock = None
    try:
        raw_socket = socket.create_connection((server, port), timeout=15)

        if use_ssl:
            sock = context.wrap_socket(raw_socket, server_hostname=server)
        else:
            sock = raw_socket

        sock.settimeout(15)

        def send_raw(cmd: str):
            sock.sendall(f"{cmd}\r\n".encode("utf-8"))

        def read_lines(timeout: float):
            sock.settimeout(timeout)
            buffer = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("IRC-Server hat die Verbindung geschlossen")
                buffer += chunk
                while b"\r\n" in buffer:
                    line, buffer = buffer.split(b"\r\n", 1)
                    yield line.decode("utf-8", errors="ignore")

        def wait_for(predicate, timeout: float, label: str) -> str:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                remaining = max(0.1, deadline - time.monotonic())
                for line in read_lines(remaining):
                    upper = line.upper()

                    # PING sauber beantworten
                    if " PING " in upper or upper.startswith("PING "):
                        token = line.split("PING", 1)[1].strip().lstrip(":")
                        send_raw(f"PONG :{token}")

                    for code, text in (
                        (" 433 ", "Nickname bereits vergeben"),
                        (" 464 ", "Falsches Server-Passwort"),
                        (" 465 ", "Server hat den Client gebannt"),
                        (" 471 ", "Channel ist voll"),
                        (" 473 ", "Channel ist invite-only"),
                        (" 474 ", "Channel ist gebannt"),
                        (" 475 ", "Falscher Channel-Key"),
                        (" 477 ", "Channel erfordert Registrierung"),
                    ):
                        if code in line:
                            raise RuntimeError(f"IRC {text}: {line.strip()}")

                    if predicate(line):
                        return line

            raise TimeoutError(f"IRC: Timeout beim Warten auf {label}")

        if server_password:
            send_raw(f"PASS {server_password}")
        send_raw(f"NICK {bot_nick}")
        send_raw(f"USER {bot_ident} 0 * :r00tSec Announce Bot")

        wait_for(
            lambda line: any(code in line for code in (" 001 ", " 376 ", " 422 ")),
            timeout=20,
            label="Login/MOTD",
        )

        for cmd in init_commands:
            send_raw(cmd)
        if init_commands:
            time.sleep(2)

        if channel_key:
            send_raw(f"JOIN {channel} {channel_key}")
        else:
            send_raw(f"JOIN {channel}")

        logger.info(f"Betrete {channel}...")

        wait_for(
            lambda line: " JOIN " in line.upper() and channel.lower() in line.lower(),
            timeout=10,
            label=f"JOIN {channel}",
        )

        time.sleep(1)
        send_raw(msg)
        logger.info(f"IRC Announce gesendet: {msg}")

        time.sleep(1)
        send_raw("QUIT :r00tSec Releaser out.")

    except Exception as e:
        logger.error(f"Kritischer IRC Fehler: {e}")
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def announce_release(release_name: str):
    config = get_config().get("announce", {})

    if not config.get("global_enable", False):
        logger.info("Announcements sind global deaktiviert.")
        return

    logger.info(f">>> Sende Announce für '{release_name}'... <<<")

    threads = []

    if config.get("telegram", {}).get("enabled", False):
        threads.append(threading.Thread(
            target=send_telegram,
            args=(release_name, config["telegram"]),
        ))

    if config.get("discord", {}).get("enabled", False):
        threads.append(threading.Thread(
            target=send_discord,
            args=(release_name, config["discord"]),
        ))

    if config.get("irc", {}).get("enabled", False):
        threads.append(threading.Thread(
            target=send_irc_pre,
            args=(release_name, config["irc"]),
        ))

    for t in threads:
        t.start()

    for t in threads:
        t.join(timeout=30)