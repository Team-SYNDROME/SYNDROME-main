#!/usr/bin/env python3
"""manifest.py 단위 테스트. 실행: python3 tools/test_manifest.py [config.py 경로]"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifest as m

CONFIG = sys.argv.pop(1) if len(sys.argv) > 1 else m.DEFAULT_CONFIG
E5_UNUSED = {"2019-05-10", "2019-05-13", "2019-05-14", "2019-05-15"}


def fake(train=("2018-04-02",), val=("2018-04-03",), test=("2018-04-04",), unused=()):
    return {"train_dates": list(train), "val_dates": list(val),
            "test_dates": list(test), "unused_dates": list(unused)}


class RealConfig(unittest.TestCase):
    def entries(self, name):
        return m.build_manifest(name, m.load_dataset_config(CONFIG, name))

    def test_cadets_e3(self):
        e = self.entries("CADETS_E3")
        self.assertEqual(len(e), 12)
        self.assertFalse([x for x in e if x["original_split"] == "unused"])
        by_date = {x["date"]: x for x in e}
        self.assertEqual(by_date["2018-04-06"]["role"], "evaluation")
        self.assertEqual(by_date["2018-04-07"]["role"], "train_reference")
        self.assertEqual(by_date["2018-04-10"]["role"], "validation_reference")

    def test_cadets_e5(self):
        e = self.entries("CADETS_E5")
        self.assertEqual(len(e), 10)
        self.assertEqual({x["date"] for x in e if x["original_split"] == "unused"}, E5_UNUSED)
        self.assertEqual({x["role"] for x in e}, {"evaluation"})

    def test_all_dates_sorted_and_status_planned(self):
        for name in ("CADETS_E3", "CADETS_E5", "THEIA_E3", "THEIA_E5",
                     "CLEARSCOPE_E3", "CLEARSCOPE_E5"):
            e = self.entries(name)
            self.assertEqual([x["date"] for x in e], sorted(x["date"] for x in e))
            self.assertEqual({x["status"] for x in e}, {"planned"})


class Errors(unittest.TestCase):
    def test_duplicate(self):
        with self.assertRaises(m.ManifestError):
            m.build_manifest("CADETS_E3", fake(test=("2018-04-02",)))

    def test_bad_date(self):
        for date in ("2018-4-2", "2018-02-30", None):
            with self.assertRaises(m.ManifestError):
                m.build_manifest("CADETS_E3", fake(test=(date,)))

    def test_not_e3_e5(self):
        with self.assertRaises(m.ManifestError):
            m.build_manifest("optc_h201", fake())

    def test_validate_detects_changed_role(self):
        cfg = fake()
        e = m.build_manifest("CADETS_E5", cfg)
        e[0]["role"] = "train_reference"
        with self.assertRaises(m.ManifestError):
            m.validate_manifest(e, "CADETS_E5", cfg)

    def test_validate_allows_status_update(self):
        cfg = fake()
        e = m.build_manifest("CADETS_E5", cfg)
        e[0]["status"] = "verified"
        m.validate_manifest(e, "CADETS_E5", cfg)


class Cli(unittest.TestCase):
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x" / "CADETS_E5.json"
            args = ["--dataset", "CADETS_E5", "--output", str(out), "--config", CONFIG]
            self.assertEqual(m.main(args), 0)
            first = out.read_text(encoding="utf-8")
            self.assertEqual(len(json.loads(first)), 10)
            self.assertEqual(m.main(args), 1)
            self.assertEqual(out.read_text(encoding="utf-8"), first)

    def test_unknown_dataset(self):
        with tempfile.TemporaryDirectory() as d:
            args = ["--dataset", "NOPE_E5", "--output", f"{d}/a.json", "--config", CONFIG]
            self.assertEqual(m.main(args), 1)


if __name__ == "__main__":
    unittest.main()
