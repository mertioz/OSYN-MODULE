import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from app.captures.analysis import analyze, compare, crc8, decode_ibutton, decode_nec, sector_blocks, validate_pulses
from app.captures.models import Capture, ToolKind, MAX_CAPTURE_BYTES
from app.captures.store import CaptureStore, export_capture, read_capture_file
from app.captures.formats import import_mifare, export_mifare


def nec_pulses():
    result = [9000, 4500]
    for byte in (0x10, 0xEF, 0x34, 0xCB):
        for bit in range(8):
            result.extend((560, 1690 if byte & (1 << bit) else 560))
    return result + [560]


def synthetic_captures():
    rom = bytes((1, 2, 3, 4, 5, 6, 7))
    rom += bytes((crc8(rom),))
    return (
        Capture(ToolKind.RFID, "MIFARE Classic", {"blocks": ["00" * 16] + [None] * 63}, decoded={"uid": "11223344"}),
        Capture(ToolKind.IBUTTON, "1-Wire ROM", {"rom": rom.hex()}),
        Capture(ToolKind.INFRARED, "IR raw", {"pulses_us": nec_pulses(), "carrier_hz": 38000, "truncated": False}),
        Capture(ToolKind.SUBGHZ, "OOK raw", {"pulses_us": [300, 900, 300], "frequency_hz": 433920000, "modulation": "OOK", "truncated": False}),
    )


class CaptureTests(unittest.TestCase):
    def test_all_technologies_roundtrip_store_and_import_export(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CaptureStore(Path(directory) / "library.sqlite")
            for capture in synthetic_captures():
                capture = analyze(replace(capture, title="Échantillon", notes="Test synthétique"))
                self.assertEqual(Capture.decode(capture.encode()), capture)
                store.save(capture)
                self.assertEqual(store.load(capture.identifier), capture)
                target = Path(directory) / f"{capture.kind.value}.osyn"
                export_capture(capture, target)
                self.assertEqual(read_capture_file(target), capture)
                with self.assertRaises(FileExistsError):
                    export_capture(capture, target)
                export_capture(capture, target, overwrite=True)
            self.assertEqual(len(store.list()), 4)
            self.assertEqual(store.list(offset=4), ())
            self.assertEqual(len(store.list(limit=2)), 2)

    def test_storage_update_and_reopen_preserves_one_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "library.sqlite"
            capture = synthetic_captures()[2]
            CaptureStore(path).save(capture)
            changed = replace(capture, title="Nouvelle note", notes="Bonjour")
            CaptureStore(path).save(changed)
            self.assertEqual(len(CaptureStore(path).list()), 1)
            self.assertEqual(CaptureStore(path).load(capture.identifier), changed)

    def test_untrusted_schema_identifiers_dates_json_and_bounds(self):
        original = synthetic_captures()[0].to_dict()
        for field, value in (("schema", "other"), ("version", True), ("version", 99), ("id", "../../file"),
                             ("kind", "shell"), ("created_at", "2026-09-09"), ("raw", []), ("notes", "x" * 2001)):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    Capture.from_dict({**original, field: value})
        with self.assertRaises(ValueError):
            Capture.from_dict({**original, "command": "anything"})
        with self.assertRaises(ValueError):
            Capture.decode(b"x" * (MAX_CAPTURE_BYTES + 1))
        with self.assertRaises(ValueError):
            replace(synthetic_captures()[0], raw={"nan": float("nan")})

    def test_nec_known_fixture_and_raw_fallback(self):
        decoded = decode_nec(nec_pulses())
        self.assertEqual(decoded["address"], "0x10")
        self.assertEqual(decoded["command"], "0x34")
        values = nec_pulses()
        values[65] = 560 if values[65] == 1690 else 1690
        self.assertEqual(decode_nec(values), {})
        self.assertEqual(decode_nec([500, 600, 500]), {})
        self.assertEqual(analyze(synthetic_captures()[2]).protocol, "NEC")

    def test_ibutton_crc_and_family_never_imply_memory_or_write(self):
        capture = analyze(synthetic_captures()[1])
        self.assertTrue(capture.decoded["crc_valid"])
        self.assertIn("DS1990A", capture.decoded["family"])
        self.assertFalse(capture.decoded["memory_read"])
        self.assertFalse(decode_ibutton("01020304050607FF")["crc_valid"])
        with self.assertRaises(ValueError):
            decode_ibutton("33;exec")

    def test_pulse_validation_rejects_booleans_floats_and_long_signal(self):
        for pulses in ([], [1, 2, 3], [True, 560, 560], [500.0, 500, 500], [30000] * 9, [100] * 1025):
            with self.assertRaises(ValueError):
                validate_pulses(pulses)

    def test_partial_dump_and_sector_geometry(self):
        self.assertEqual(list(sector_blocks(31)), [124, 125, 126, 127])
        self.assertEqual(list(sector_blocks(39)), list(range(240, 256)))
        capture = analyze(synthetic_captures()[0])
        self.assertEqual(capture.analysis["readable_blocks"], 1)
        self.assertFalse(capture.analysis["complete"])
        with self.assertRaises(ValueError):
            export_mifare(capture, ".bin")

    def test_complete_mifare_dumps_roundtrip_binary_and_mct_text(self):
        data = bytes(range(256)) * 4
        capture = import_mifare(data, ".bin")
        self.assertEqual(export_mifare(capture, ".bin"), data)
        self.assertEqual(export_mifare(import_mifare(export_mifare(capture, ".eml"), ".eml"), ".bin"), data)
        with self.assertRaises(ValueError):
            import_mifare(data[:16], ".bin")

    def test_compare_same_kind_reports_missing_and_changed_blocks(self):
        left = synthetic_captures()[0]
        blocks = list(left.raw["blocks"])
        blocks[1] = "FF" * 16
        result = compare(left, replace(left, raw={"blocks": blocks}))
        self.assertEqual(result["different_blocks"], [1])
        self.assertFalse(result["same_raw"])
        with self.assertRaises(ValueError):
            compare(left, synthetic_captures()[1])


if __name__ == "__main__":
    unittest.main()
