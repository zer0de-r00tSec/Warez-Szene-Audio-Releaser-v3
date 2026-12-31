"""Tests für den Release-Ablauf. Laufen offline mit künstlich erzeugten Audio-Dateien."""
import contextlib
import io
import os
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

import yaml
from mutagen.easyid3 import EasyID3
from mutagen.flac import FLAC

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main
from core import config_loader, release_engine
from core.renamer import clean_scene_string, get_main_artist


def make_mp3(path, frames=50, **tags):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write((b'\xff\xfb\x90\x00' + b'\0' * 413) * frames)
    if tags:
        id3 = EasyID3()
        for key, value in tags.items():
            id3[key] = value
        id3.save(path)


def make_flac(path, **tags):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fields = (44100 << 44) | (1 << 41) | (15 << 36) | 441000
    info = struct.pack('>HH', 4096, 4096) + b'\0' * 6 + fields.to_bytes(8, 'big') + b'\0' * 16
    with open(path, 'wb') as f:
        f.write(b'fLaC\x80\0\0\x22' + info)
    flac = FLAC(path)
    for key, value in tags.items():
        flac[key] = value
    flac.save()


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = os.path.join(tmp.name, 'album')
        self.out = os.path.join(tmp.name, 'out')
        os.makedirs(self.src)
        config = {'general': {'output_dir': self.out, 'group_name': 'GRP'}}
        patcher = mock.patch.object(config_loader, '_config_cache', config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def path(self, *parts):
        return os.path.join(self.src, *parts)

    def run_release(self, src=None, **kwargs):
        """Startet ein Release und gibt (Ordnername, Audio-Dateien) zurück."""
        before = set(os.listdir(self.out)) if os.path.isdir(self.out) else set()
        release_engine.process_music_release(src or self.src, **kwargs)
        (name,) = set(os.listdir(self.out)) - before
        files = sorted(os.listdir(os.path.join(self.out, name)))
        return name, [f for f in files if f.endswith(('.mp3', '.flac'))]

    def read(self, name, ext):
        with open(os.path.join(self.out, name, name + ext), encoding='utf-8') as f:
            return f.read()

    # --- Datenverlust ---
    def test_untagged_files_do_not_overwrite_each_other(self):
        for i in (1, 2, 3):
            make_mp3(self.path(f'Track{i}.mp3'), frames=50 + i)
        name, files = self.run_release()
        self.assertEqual(len(files), 3)
        self.assertEqual(self.read(name, '.sfv').count('.mp3'), 3)

    def test_identical_tags_get_unique_names(self):
        for i in (1, 2):
            make_mp3(self.path(f'{i}.mp3'), title='A', artist='X', album='Y', tracknumber='1')
        self.assertEqual(self.run_release()[1], ['01-x_-_a.mp3', '01-x_-_a_2.mp3'])

    def test_unreadable_file_aborts_and_keeps_source(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y', tracknumber='1')
        with open(self.path('2.mp3'), 'w') as f:
            f.write('kaputt')
        with self.assertRaises(ValueError):
            self.run_release(delete_source=True)
        self.assertEqual(sorted(os.listdir(self.src)), ['1.mp3', '2.mp3'])
        self.assertFalse(os.path.exists(self.out))

    def test_delete_keeps_other_files(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        with open(self.path('booklet.pdf'), 'w') as f:
            f.write('x')
        self.run_release(delete_source=True)
        self.assertEqual(os.listdir(self.src), ['booklet.pdf'])

    def test_delete_removes_empty_folder(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        self.run_release(delete_source=True)
        self.assertFalse(os.path.exists(self.src))

    def test_delete_refused_when_copy_differs(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')

        def broken_copy(_src, dst):
            with open(dst, 'wb') as f:
                f.write(b'x')

        with mock.patch.object(release_engine.shutil, 'copy2', broken_copy):
            with self.assertRaises(RuntimeError):
                self.run_release(delete_source=True)
        self.assertEqual(os.listdir(self.src), ['1.mp3'])

    def test_failure_leaves_no_partial_release(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        with mock.patch.object(release_engine, 'create_nfo', side_effect=OSError('voll')):
            with self.assertRaises(OSError):
                self.run_release(delete_source=True)
        self.assertEqual(os.listdir(self.out), [])
        self.assertEqual(os.listdir(self.src), ['1.mp3'])

    def test_existing_release_is_not_touched(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        name, files = self.run_release()
        with self.assertRaises(FileExistsError):
            release_engine.process_music_release(self.src)
        self.assertIn(files[0], os.listdir(os.path.join(self.out, name)))

    # --- Namen ---
    def test_names_are_plain_ascii(self):
        cases = {
            'Tést': 'Test', 'Süß': 'Suess', 'Su\u0308d': 'Sued', 'Ærø': 'Aero',
            'Кино': 'Kino', 'A:B?*"<>|C': 'ABC', '???': 'Unknown', '-_x_-': 'x',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_scene_string(raw), expected)
        for raw in ('Привет', '東京', 'Ελλάδα', 'Łódź', '“Zitat” – …', 'I\u0307'):
            with self.subTest(raw=raw):
                self.assertRegex(clean_scene_string(raw), r'^[A-Za-z0-9_.()-]+$')

    def test_all_output_names_are_windows_safe(self):
        make_mp3(self.path('1.mp3'), title='Où: ça?', artist='Мумий Тролль', album='Ñu "X"', tracknumber='A:1')
        name, _ = self.run_release()
        for entry in [name] + os.listdir(os.path.join(self.out, name)):
            self.assertTrue(re.fullmatch(r'[A-Za-z0-9_.()-]+', entry), entry)

    # --- Sampler, Doppel-CD, Tags ---
    def test_feat_is_not_a_sampler(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X feat. Y', album='Alb', tracknumber='1')
        make_mp3(self.path('2.mp3'), title='B', artist='X', album='Alb', tracknumber='2')
        self.assertTrue(self.run_release()[0].startswith('X-Alb-'))

    def test_main_artist(self):
        for raw in ('X feat. Y', 'X ft Y', 'X (Featuring Y)', 'X [feat. Y]'):
            self.assertEqual(get_main_artist(raw), 'X')
        for raw in ('Daft Punk', 'Little Feat', 'Defeater'):
            self.assertEqual(get_main_artist(raw), raw)

    def test_different_artists_are_a_sampler(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Alb', tracknumber='1')
        make_mp3(self.path('2.mp3'), title='B', artist='Z', album='Alb', tracknumber='2')
        name, _ = self.run_release()
        self.assertTrue(name.startswith('VA-Alb-'))
        self.assertIn('Various Artists', self.read(name, '.nfo'))

    def test_album_artist_wins(self):
        for i, artist in enumerate(('X', 'X & Z'), 1):
            make_flac(self.path(f'{i}.flac'), title='A', artist=artist, albumartist='X', album='Alb', tracknumber=str(i))
        self.assertTrue(self.run_release()[0].startswith('X-Alb-'))

    def test_two_discs_stay_in_order(self):
        for disc in '12':
            for track in '12':
                make_mp3(self.path(f'{track}-{disc}.mp3'), title=f'D{disc}T{track}', artist='X', album='Alb',
                         tracknumber=track, discnumber=f'{disc}/2')
        name, files = self.run_release()
        expected = ['101-x_-_d1t1.mp3', '102-x_-_d1t2.mp3', '201-x_-_d2t1.mp3', '202-x_-_d2t2.mp3']
        self.assertEqual(files, expected)
        self.assertEqual([l for l in self.read(name, '.m3u').splitlines() if l[0] != '#'], expected)

    def test_flac_label_and_catalog_in_nfo(self):
        make_flac(self.path('1.flac'), title='A', artist='X', album='Alb', label='MeinLabel', catalognumber='CAT1')
        nfo = self.read(self.run_release()[0], '.nfo')
        self.assertIn('MeinLabel', nfo)
        self.assertIn('CAT1', nfo)

    # --- Start ---
    def test_works_from_other_directory(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(tempfile.gettempdir())
        self.assertIn('TRACKLIST', self.read(self.run_release()[0], '.nfo'))

    def test_batch_skips_output_and_reports_failure(self):
        config_loader._config_cache['general']['output_dir'] = self.path('out')
        make_mp3(self.path('ok', '1.mp3'), title='A', artist='X', album='Y')
        make_mp3(self.path('out', 'alt', '1.mp3'), title='B', artist='X', album='Z')
        with mock.patch.object(main, 'process_music_release') as process, \
                mock.patch.object(main, 'setup_logger'), \
                mock.patch.object(sys, 'argv', ['main.py', '-b', '-i', self.src]), \
                contextlib.redirect_stdout(io.StringIO()):
            main.main()
            self.assertEqual([c.args[0] for c in process.call_args_list], [self.path('ok')])
            process.side_effect = ValueError('kaputt')
            with self.assertRaises(SystemExit):
                main.main()

    def test_announce_is_off_by_default(self):
        with open(os.path.join(config_loader.BASE_DIR, 'config', 'config.yml'), encoding='utf-8') as f:
            self.assertFalse(yaml.safe_load(f)['announce']['global_enable'])


if __name__ == '__main__':
    unittest.main()
