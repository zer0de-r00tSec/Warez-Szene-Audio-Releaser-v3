```text
   ___  ___  ___  __  ____
  / _ \/ _ \/ _ \/ /_/ __/__ ____
 / , _/ // / // / __/\ \/ -_) __/
/_/|_|\___/\___/\__/___/\__/\__/
  A U D I O   R E L E A S E R   v3
```

<div align="center">
  <p><b>The ultimate, fully automated Scene-Release Generator for MP3 & FLAC.</b></p>
  <p>
    <img src="https://img.shields.io/badge/Python-3.9+-blue.svg" alt="Python 3.9+" />
    <img src="https://img.shields.io/badge/Scene-Compliant-success.svg" alt="Scene Compliant" />
    <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License MIT" />
    <img src="https://img.shields.io/badge/Upload-FTP%20%7C%20SFTP-orange.svg" alt="Upload protocols" />
  </p>
</div>

---

## 🎧 About The Project

**Warez Audio Releaser v3** is a highly specialized, multi-threaded command-line tool designed to completely automate the creation of Scene-compliant Music Releases. 
Just throw in a folder with raw `.mp3` or `.flac` files, and the engine handles the rest: It reads ID3/Vorbis tags, cleans up filenames, generates `.sfv` & `.m3u` files, builds beautiful ASCII `.nfo` files, uploads everything via FTP/SFTP, and announces the release to IRC, Discord, and Telegram.

Say goodbye to manual renaming and tagging. **Fully automated. Zero bloat.**

## 🔥 Features

* **🏷️ Smart Tag Parsing:** Uses `mutagen` to extract exact durations, bitrates, sample rates, catalog numbers, and labels directly from the audio files.
* **📏 Strict Scene Renaming:** Forces strict Scene rules for directories and files (replaces spaces with underscores, transliterates umlauts, accents and non-Latin scripts to plain ASCII).
* **💿 Sampler Auto-Detection:** Automatically detects multi-artist albums and prefixes the release folder with `VA-` (Various Artists).
* **📝 Meta-Data Generation:** 
  * Blazing fast, multi-threaded CRC32 `.sfv` hashing.
  * Dynamic `.m3u` / `.pls` playlist creation with relative paths.
  * Fully automated ASCII `.nfo` generation including perfectly formatted tracklists and calculated total playtimes.
* **📡 Multi-Protocol Upload:** Supports standard FTP, FTPS (TLS), and secure SFTP (SSH). Uploads meta-files first, then multi-threads the audio files.
* **📢 Multi-Platform Announce:** Automatically fires `!pre` commands to your IRC channels (incl. NickServ identify & Channel Keys), Discord Webhooks, and Telegram Bots.
* **⚡ Batch Processing:** Drop 50 album folders into your input directory, run with `--batch`, and watch the magic happen.

---

## 🛠️ Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/zer0de-r00tSec/Warez-Szene-Audio-Releaser-v3.git
   cd Warez-Szene-Audio-Releaser-v3
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
   *(Required: `mutagen`, `anyascii`, `paramiko`, `pyyaml`, `requests`, `rich`)*

---

## ⚙️ Configuration

`config/config.example.yml` lists every setting with its default. Create `config/config.local.yml` and add only what you want to change, e.g. your Group Name. Announcements are off by default (`announce.global_enable`). Relative paths are resolved from the project folder. 

Templates for your NFO and announce texts are located in the `templates/` directory. Feel free to customize your ASCII art!

**NFO templates** are copied character by character: spaces and `{ }` in the artwork stay untouched, only known placeholders are replaced. Templates may be saved as UTF-8 or CP437; the NFO is written as `meta_files.nfo_encoding` (default `cp437`). Tag values are transliterated to ASCII.

* `{artist:30}` pads or cuts the value to exactly 30 characters, so a right-hand border stays in line. `{artist:>30}` aligns right, `{artist:^30}` centers.
* `{tracklist_formatted:60}` builds every track line exactly 60 characters wide. Text before and after it on the same line is repeated for every track, e.g. `║{tracklist_formatted:60}║`.

**Label, catalog number and genre** can be looked up online when the tags are missing. Existing tags always win, and ambiguous results stay `N/A`. `lookup.country` (e.g. `DE`) prefers releases from one country.

* **Discogs** is asked first as soon as a token is set. Create a personal access token in your [Discogs developer settings](https://www.discogs.com/settings/developers).
* **MusicBrainz** needs no key: set `musicbrainz.enabled` to `true` and enter a contact URL or email. With `-s CD` the disc is identified by its track lengths. It fills whatever Discogs left open.

**Keep secrets out of Git:** tokens, passwords and your email belong in `config/config.local.yml`. Git ignores this file, and its values override the example:

```yaml
discogs:
  token: "YOUR_TOKEN"
musicbrainz:
  enabled: true
  contact: "you@example.com"
```

You can also set the values yourself: `python main.py -i "./album" --label "My Label" --catalog "CAT 001" --genre "Rock"`. If the lookup misses the right edition, point it there: `--discogs "https://www.discogs.com/release/123"` (needs a Discogs token).

**Check first:** `python main.py -i "./album" -s CD --check` shows the tags, anything missing or odd about them, and what the online lookup finds. It creates and deletes nothing.

**SFV comment:** set `meta_files.sfv_comment`, or leave it empty for none.

---

## 🚀 Usage

Start the tool via CLI. The beautiful `rich` terminal output will guide you through the process.

**Standard Release (Single Album):**
```bash
python main.py -i "./input_music/My_Awesome_Album"
```

**Override Source (e.g., force CD or VINYL instead of WEB):**
```bash
python main.py -i "./input_music/My_Awesome_Album" -s CD
```

**🔥 The Magic Batch-Mode:**
Got a folder full of unsorted albums? Process them ALL at once recursively:
```bash
python main.py -i "./input_music/Unsorted_Albums" --batch
```

**Auto-Delete Source Audio after successful Release** (only after every copy has been verified; other files in the folder are kept):
```bash
python main.py -i "./input_music/Album" --delete
```

**Quiet Mode (No CLI colors/output, only logs to file):**
```bash
python main.py -i "./input_music/Album" -q
```

**Run the tests:**
```bash
python -m unittest discover -s tests
```

---

## 📁 Output Structure

The Engine transforms your chaotic input into a clean, unpacked Scene directory:

```text
VA-Bravo_Hits_Vol_1-CD-MP3-2026-GROUP/
├── 01-backstreet_boys_-_quit_playing_games.mp3
├── 02-spice_girls_-_wannabe.mp3
├── VA-Bravo_Hits_Vol_1-CD-MP3-2026-GROUP.m3u
├── VA-Bravo_Hits_Vol_1-CD-MP3-2026-GROUP.nfo
└── VA-Bravo_Hits_Vol_1-CD-MP3-2026-GROUP.sfv
```

---

## ⚠️ Disclaimer

This tool is created for **educational and archival purposes only**. The authors do not support or encourage software piracy or copyright infringement. You are solely responsible for your actions and the files you process and upload using this software.

<div align="center">
  <i>Written with ❤️ by zer0.de / R00tSec</i>
</div>
