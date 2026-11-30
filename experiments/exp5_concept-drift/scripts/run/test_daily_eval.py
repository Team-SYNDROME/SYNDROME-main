#!/usr/bin/env python3
"""daily_eval.py 단위 테스트 (가상 CSV 사용). 실행: python3 tools/test_daily_eval.py"""
import csv
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import daily_eval as d

DS = "CLEARSCOPE_E5"
TZ = ZoneInfo("US/Eastern")


def ns(s):
    """'2019-05-15 10:00:00' (US/Eastern) -> 나노초 epoch"""
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()) * 10**9


def manifest(dates=("2019-05-15", "2019-05-16"), roles=None, status=None):
    roles, status = roles or {}, status or {}
    return [{"dataset": DS, "date": x, "original_split": "test", "role": roles.get(x, "evaluation"),
             "status": status.get(x, "planned")} for x in dates]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.t = Path(self._tmp.name)
        (self.t / "losses").mkdir()
        self.n_files = 0

    def tearDown(self):
        self._tmp.cleanup()

    def csv(self, rows, name=None, header=("loss", "srcnode", "dstnode", "time", "edge_type")):
        """rows: (loss, src, dst, 'YYYY-mm-dd HH:MM:SS')"""
        self.n_files += 1
        p = self.t / "losses" / (name or f"w{self.n_files}.csv")
        with p.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            for loss, s, dst, tm in rows:
                w.writerow([loss, s, dst, ns(tm) if isinstance(tm, str) else tm, 4])
        return p

    def write(self, name, obj):
        p = self.t / name
        p.write_text(json.dumps(obj))
        return p

    def run_eval(self, mf=None, thr=0.5, gt=None, extra=(), out="r/daily.csv", thr_obj=None):
        mpath = self.write("manifest.json", mf if mf is not None else manifest())
        tpath = self.write("thr.json", thr_obj or {"threshold": thr})
        args = ["--dataset", DS, "--manifest", str(mpath), "--losses-dir", str(self.t / "losses"),
                "--threshold-file", str(tpath), "--output", str(self.t / out), *extra]
        if gt is not None:
            args += ["--gt-file", str(self.write("gt.json", gt))]
        return d.main(args)

    def rows(self, out="r/daily.csv"):
        with (self.t / out).open() as f:
            return {r["date"]: r for r in csv.DictReader(f)}


class Aggregation(Base):
    def test_dates_not_mixed(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00"), (0.1, 2, 2, "2019-05-15 11:00:00"),
                  (0.2, 1, 1, "2019-05-16 10:00:00")])
        self.assertEqual(self.run_eval(), 0)
        r = self.rows()
        self.assertEqual(r["2019-05-15"]["n_nodes"], "2")
        self.assertEqual(r["2019-05-15"]["n_alarms"], "1")
        # 노드 1은 5/15에는 0.9지만 5/16에는 0.2: 미래/다른 날짜 점수가 합산되지 않는다
        self.assertEqual(r["2019-05-16"]["n_nodes"], "1")
        self.assertEqual(r["2019-05-16"]["n_alarms"], "0")
        self.assertEqual(float(r["2019-05-16"]["score_max"]), 0.2)

    def test_same_day_duplicate_node_uses_max(self):
        self.csv([(0.1, 7, 8, "2019-05-15 10:00:00"), (0.7, 7, 9, "2019-05-15 12:00:00"),
                  (0.3, 7, 9, "2019-05-15 13:00:00")])
        self.run_eval()
        r = self.rows()["2019-05-15"]
        self.assertEqual(r["n_nodes"], "1")  # dst 미사용: src만 귀속
        self.assertEqual(float(r["score_max"]), 0.7)

    def test_use_dst_node_loss(self):
        self.csv([(0.7, 7, 9, "2019-05-15 12:00:00")])
        self.run_eval(extra=["--use-dst-node-loss"])
        self.assertEqual(self.rows()["2019-05-15"]["n_nodes"], "2")

    def test_threshold_is_strict_greater(self):
        self.csv([(0.5, 1, 1, "2019-05-15 10:00:00"), (0.5000001, 2, 2, "2019-05-15 10:01:00")])
        self.run_eval(thr=0.5)
        self.assertEqual(self.rows()["2019-05-15"]["n_alarms"], "1")

    def test_mean_method_from_threshold_file(self):
        self.csv([(0.2, 1, 1, "2019-05-15 10:00:00"), (0.6, 1, 1, "2019-05-15 11:00:00")])
        self.run_eval(thr_obj={"threshold": 0.3, "threshold_method": "mean_val_loss"})
        self.assertAlmostEqual(float(self.rows()["2019-05-15"]["score_max"]), 0.4)

    def test_percentiles(self):
        self.assertEqual(d.percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.5), 3.0)
        self.assertAlmostEqual(d.percentile([0.0, 10.0], 0.95), 9.5)
        self.assertIsNone(d.percentile([], 0.5))


class Boundary(Base):
    def test_window_crossing_midnight_is_split_by_event_time(self):
        self.csv([(0.9, 1, 1, "2019-05-15 23:59:58"), (0.1, 2, 2, "2019-05-16 00:00:02")], name="cross.csv")
        self.run_eval()
        r = self.rows()
        self.assertEqual(r["2019-05-15"]["n_events"], "1")
        self.assertEqual(r["2019-05-16"]["n_events"], "1")
        rep = json.loads((self.t / "r" / "daily_report.json").read_text())
        self.assertEqual(len(rep["boundary_files"]), 1)
        self.assertEqual(rep["boundary_files"][0]["events_per_date"], {"2019-05-15": 1, "2019-05-16": 1})

    def test_date_uses_eastern_not_utc(self):
        # 2019-05-15 21:00 EDT == 2019-05-16 01:00 UTC. UTC 기준이면 5/16으로 잘못 배정된다.
        self.csv([(0.9, 1, 1, "2019-05-15 21:00:00")])
        self.run_eval()
        self.assertEqual(self.rows()["2019-05-15"]["n_events"], "1")
        self.assertEqual(self.rows()["2019-05-16"]["n_events"], "0")

    def test_events_outside_manifest_are_reported_not_aggregated(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00"), (0.9, 2, 2, "2019-05-20 10:00:00")])
        self.run_eval()
        rep = json.loads((self.t / "r" / "daily_report.json").read_text())
        self.assertEqual(rep["events_outside_manifest_evaluation_dates"], {"2019-05-20": 1})
        self.assertNotIn("2019-05-20", self.rows())

    def test_non_evaluation_role_is_skipped(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00"), (0.9, 2, 2, "2019-05-16 10:00:00")])
        self.run_eval(mf=manifest(roles={"2019-05-16": "excluded"}))
        self.assertEqual(set(self.rows()), {"2019-05-15"})


class Gt(Base):
    def gt(self, ids, complete):
        return {"dataset": DS, "malicious_node_ids": ids, "complete_dates": complete}

    def test_no_gt_file_holds_all_classification(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.run_eval()
        r = self.rows()["2019-05-15"]
        self.assertEqual(r["eval_status"], "held_gt_incomplete")
        self.assertEqual(r["n_alarms"], "1")  # 경보 수는 GT 없이도 산출
        for c in ("tp", "fp", "tn", "fn", "precision", "recall", "f1", "fpr"):
            self.assertEqual(r[c], "null", c)

    def test_incomplete_date_is_held_even_with_gt(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00"), (0.9, 1, 1, "2019-05-16 10:00:00")])
        self.run_eval(gt=self.gt([1], ["2019-05-15"]))
        r = self.rows()
        self.assertEqual(r["2019-05-15"]["eval_status"], "evaluated")
        self.assertEqual(r["2019-05-16"]["eval_status"], "held_gt_incomplete")
        self.assertEqual(r["2019-05-16"]["fpr"], "null")

    def test_confusion_and_metrics(self):
        # 노드 1,2 악성 / 3,4,5 정상. 임계 0.5: 1,3 경보 -> TP1 FP1 FN1 TN2
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00"), (0.1, 2, 2, "2019-05-15 10:01:00"),
                  (0.8, 3, 3, "2019-05-15 10:02:00"), (0.1, 4, 4, "2019-05-15 10:03:00"),
                  (0.1, 5, 5, "2019-05-15 10:04:00")])
        self.run_eval(gt=self.gt([1, 2], ["2019-05-15"]))
        r = self.rows()["2019-05-15"]
        self.assertEqual([r[k] for k in ("tp", "fp", "tn", "fn")], ["1", "1", "2", "1"])
        self.assertAlmostEqual(float(r["precision"]), 0.5)
        self.assertAlmostEqual(float(r["recall"]), 0.5)
        self.assertAlmostEqual(float(r["f1"]), 0.5)
        self.assertAlmostEqual(float(r["fpr"]), 1 / 3)

    def test_no_positive_class_gives_null_recall_and_f1(self):
        self.csv([(0.9, 3, 3, "2019-05-15 10:00:00"), (0.1, 4, 4, "2019-05-15 10:01:00")])
        self.run_eval(gt=self.gt([99], ["2019-05-15"]))
        r = self.rows()["2019-05-15"]
        self.assertEqual(r["recall"], "null")
        self.assertEqual(r["f1"], "null")
        self.assertEqual(r["precision"], "0.0")  # 경보 1개가 전부 FP: 정의 가능
        self.assertAlmostEqual(float(r["fpr"]), 0.5)

    def test_no_negative_class_gives_null_fpr(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.run_eval(gt=self.gt([1], ["2019-05-15"]))
        r = self.rows()["2019-05-15"]
        self.assertEqual(r["fpr"], "null")
        self.assertEqual(r["recall"], "1.0")

    def test_no_alarm_gives_null_precision(self):
        self.csv([(0.1, 1, 1, "2019-05-15 10:00:00"), (0.1, 2, 2, "2019-05-15 10:01:00")])
        self.run_eval(gt=self.gt([1], ["2019-05-15"]))
        r = self.rows()["2019-05-15"]
        self.assertEqual(r["precision"], "null")
        self.assertEqual(r["f1"], "null")
        self.assertEqual(r["recall"], "0.0")

    def test_date_without_data_is_no_data(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.run_eval(gt=self.gt([1], ["2019-05-15", "2019-05-16"]))
        r = self.rows()["2019-05-16"]
        self.assertEqual(r["eval_status"], "no_data")
        self.assertEqual(r["n_nodes"], "0")
        self.assertEqual(r["tp"], "null")

    def test_failed_manifest_status_is_held(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.run_eval(mf=manifest(status={"2019-05-15": "failed"}), gt=self.gt([1], ["2019-05-15"]))
        self.assertEqual(self.rows()["2019-05-15"]["eval_status"], "held_data_failed")


class Safety(Base):
    def test_threshold_file_not_modified(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        tpath = self.write("thr.json", {"threshold": 0.5})
        before = hashlib.sha256(tpath.read_bytes()).hexdigest()
        self.run_eval(thr=0.5)
        self.assertEqual(hashlib.sha256(tpath.read_bytes()).hexdigest(), before)
        rep = json.loads((self.t / "r" / "daily_report.json").read_text())
        self.assertFalse(rep["threshold_recomputed"])
        self.assertEqual(rep["threshold_used"], 0.5)

    def test_no_overwrite_output(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.assertEqual(self.run_eval(), 0)
        first = (self.t / "r" / "daily.csv").read_text()
        self.assertEqual(self.run_eval(), 1)
        self.assertEqual((self.t / "r" / "daily.csv").read_text(), first)


class Errors(Base):
    def test_missing_column(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")], header=("loss", "srcnode", "dstnode", "ts", "edge_type"))
        self.assertEqual(self.run_eval(), 1)

    def test_non_numeric_loss(self):
        self.csv([("abc", 1, 1, "2019-05-15 10:00:00")])
        self.assertEqual(self.run_eval(), 1)

    def test_nan_loss(self):
        self.csv([("nan", 1, 1, "2019-05-15 10:00:00")])
        self.assertEqual(self.run_eval(), 1)

    def test_empty_losses_dir(self):
        self.assertEqual(self.run_eval(), 1)

    def test_bad_threshold(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        for bad in ({"x": 1}, {"threshold": "0.5"}, {"threshold": float("nan")}, {"threshold": True},
                    {"threshold": 0.5, "threshold_method": "magic"}):
            self.assertEqual(self.run_eval(thr_obj=bad, out=f"o{id(bad)}.csv"), 1, bad)

    def test_dataset_mismatch(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        bad = [dict(e, dataset="CLEARSCOPE_E3") for e in manifest()]
        self.assertEqual(self.run_eval(mf=bad), 1)

    def test_manifest_extra_field_or_duplicate(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.assertEqual(self.run_eval(mf=[dict(manifest()[0], gt_status="x")]), 1)
        self.assertEqual(self.run_eval(mf=manifest(("2019-05-15", "2019-05-15")), out="o2.csv"), 1)

    def test_gt_errors(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.assertEqual(self.run_eval(gt={"dataset": "X", "malicious_node_ids": [], "complete_dates": []}), 1)
        self.assertEqual(self.run_eval(gt={"dataset": DS, "malicious_node_ids": ["1"], "complete_dates": []},
                                       out="o2.csv"), 1)
        self.assertEqual(self.run_eval(gt={"dataset": DS, "malicious_node_ids": [1],
                                           "complete_dates": ["2019-06-01"]}, out="o3.csv"), 1)

    def test_unknown_timezone(self):
        self.csv([(0.9, 1, 1, "2019-05-15 10:00:00")])
        self.assertEqual(self.run_eval(extra=["--timezone", "Nowhere/Land"]), 1)


if __name__ == "__main__":
    unittest.main()
