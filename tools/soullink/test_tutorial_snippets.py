"""Run the Python snippets embedded in the SoulLink tutorials (PT and EN)."""
from pathlib import Path
import json
import re
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
TUTORIALS = {
    "pt": ROOT / "docs/soullink/tutorial-conexao-e-monitoramento.md",
    "en": ROOT / "docs/soullink/connection-and-monitoring-tutorial.md",
}
STATE_PATH_IN_DOCS = "/tmp/soullink_state.json"

CHUNK_MAGIC = 0x20060623
SOULLINK_MAGIC = 0x534C5356
EXTRA_CHUNK_SIZE_V2 = 0x2D18
EXTRA_CHUNK_PAGE = 47
BANK_SIZE = 0x40000
GENERAL_BLOCK_SIZE = 0xF628
PROFILE_ID_OFFSET = 0x74


def _snippets(lang: str) -> list[str]:
    text = TUTORIALS[lang].read_text(encoding="utf-8")
    return re.findall(r"python3 - [^\n]*<<'PY'\n(.*?)\nPY\n", text, flags=re.S)


def _crc16_ccitt(buf: bytes) -> int:
    crc = 0xFFFF
    for b in buf:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def _build_save(main_tid: int, chunk_local_tid: int, *, with_main_block: bool = True) -> bytes:
    data = bytearray(b"\xFF" * (2 * BANK_SIZE))
    for bank, saveno in ((0, 4), (1, 5)):
        base = bank * BANK_SIZE
        if with_main_block:
            data[base : base + GENERAL_BLOCK_SIZE - 16] = bytes(GENERAL_BLOCK_SIZE - 16)
            # The older bank carries a different Trainer ID to prove the newest block wins.
            tid = main_tid if saveno == 5 else (main_tid ^ 0xFFFF)
            struct.pack_into("<I", data, base + PROFILE_ID_OFFSET, tid)
            crc = _crc16_ccitt(data[base : base + GENERAL_BLOCK_SIZE - 16])
            struct.pack_into(
                "<IIIHH", data, base + GENERAL_BLOCK_SIZE - 16, saveno, GENERAL_BLOCK_SIZE, CHUNK_MAGIC, 0, crc
            )

        off = base + EXTRA_CHUNK_PAGE * 0x1000
        payload = bytearray(EXTRA_CHUNK_SIZE_V2)
        struct.pack_into("<IHH", payload, 0, SOULLINK_MAGIC, 2, 0)
        payload[8:24] = b"johto-duo".ljust(16, b"\x00")
        struct.pack_into("<II", payload, 0x18, chunk_local_tid, 0x0BADBEEF)
        struct.pack_into("<HH", payload, 0x3C, 3, 2)
        data[off : off + EXTRA_CHUNK_SIZE_V2] = payload
        struct.pack_into("<IIIH", data, off + EXTRA_CHUNK_SIZE_V2, CHUNK_MAGIC, saveno, EXTRA_CHUNK_SIZE_V2, 6)
        crc = _crc16_ccitt(data[off : off + EXTRA_CHUNK_SIZE_V2 + 14])
        struct.pack_into("<H", data, off + EXTRA_CHUNK_SIZE_V2 + 14, crc)
    return bytes(data)


class TutorialSnippetsTest(unittest.TestCase):
    def test_both_tutorials_have_panel_and_mirror_snippets(self) -> None:
        for lang in TUTORIALS:
            self.assertEqual(len(_snippets(lang)), 2, lang)

    def test_live_panel_waits_for_missing_state_file(self) -> None:
        for lang in TUTORIALS:
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as tmp:
                state = Path(tmp) / "state.json"
                code = _snippets(lang)[0]
                self.assertIn(STATE_PATH_IN_DOCS, code)
                code = code.replace(STATE_PATH_IN_DOCS, str(state))
                proc = subprocess.Popen(
                    [sys.executable, "-u", "-c", code],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    time.sleep(1.5)
                    self.assertIsNone(proc.poll(), "panel exited while the state file was missing")
                    state.write_text(
                        json.dumps(
                            {
                                "room": "johto-duo",
                                "relay_connected": True,
                                "partner_online": True,
                                "partner": {
                                    "trainer_name": "GOLD",
                                    "roster": {},
                                    "party": [
                                        {
                                            "species": 383,
                                            "level": 100,
                                            "hp": 0,
                                            "max_hp": 354,
                                            "location_name": "FAINTED_DEAD",
                                            "met_location": 232,
                                            "is_dead": True,
                                        }
                                    ],
                                },
                            }
                        ),
                        encoding="utf-8",
                    )
                    time.sleep(1.5)
                    self.assertIsNone(proc.poll(), "panel exited after the state file appeared")
                finally:
                    if proc.poll() is None:
                        proc.send_signal(signal.SIGINT)
                    out, err = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 0, err)
                self.assertIn(str(state), out)
                self.assertIn("GOLD", out)
                self.assertIn("[DEAD]", out)

    def _run_mirror(self, lang: str, save: bytes) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "game.dsv"
            path.write_bytes(save)
            return subprocess.run(
                [sys.executable, "-I", "-c", _snippets(lang)[1], str(path)],
                capture_output=True,
                text=True,
                timeout=60,
            )

    def test_mirror_check_accepts_matching_trainer_id(self) -> None:
        active = {"pt": "Espelho ativo: #1", "en": "Active mirror: #1"}
        for lang in TUTORIALS:
            with self.subTest(lang=lang):
                res = self._run_mirror(lang, _build_save(0x12345678, 0x12345678))
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn(active[lang], res.stdout)
                self.assertIn("0x12345678", res.stdout)

    def test_mirror_check_accepts_zero_local_trainer_id(self) -> None:
        active = {"pt": "Espelho ativo: #1", "en": "Active mirror: #1"}
        for lang in TUTORIALS:
            with self.subTest(lang=lang):
                res = self._run_mirror(lang, _build_save(0x12345678, 0))
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn(active[lang], res.stdout)

    def test_mirror_check_flags_trainer_id_mismatch(self) -> None:
        active = {"pt": "Espelho ativo", "en": "Active mirror"}
        raw = {"pt": "inspecao bruta", "en": "raw inspection"}
        for lang in TUTORIALS:
            with self.subTest(lang=lang):
                res = self._run_mirror(lang, _build_save(0x12345678, 0xCAFEF00D))
                self.assertNotEqual(res.returncode, 0)
                self.assertNotIn(active[lang], res.stdout)
                self.assertIn(raw[lang], res.stdout)
                self.assertIn("0x12345678", res.stderr)
                self.assertIn("0xCAFEF00D", res.stderr)

    def test_mirror_check_labels_raw_when_main_save_unreadable(self) -> None:
        active = {"pt": "Espelho ativo", "en": "Active mirror"}
        raw = {"pt": "inspecao bruta", "en": "raw inspection"}
        for lang in TUTORIALS:
            with self.subTest(lang=lang):
                res = self._run_mirror(lang, _build_save(0x12345678, 0xCAFEF00D, with_main_block=False))
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertNotIn(active[lang], res.stdout)
                self.assertIn(raw[lang], res.stdout)


if __name__ == "__main__":
    unittest.main()
