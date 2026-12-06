"""Bounded process-isolated unittest modules, with logs and measured slow-test timings."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SELECTOR = re.compile(r"tests\.test_[A-Za-z0-9_]+(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timings = []

    def startTest(self, test):
        super().startTest(test)
        self.started = time.perf_counter()

    def stopTest(self, test):
        self.timings.append(dict(test=test.id(), seconds=time.perf_counter()-self.started))
        super().stopTest(test)


def worker(selector, output, root=ROOT):
    sys.path.insert(0, str(root))
    started = time.perf_counter()
    suite = unittest.defaultTestLoader.loadTestsFromName(selector)
    result = unittest.TextTestRunner(verbosity=2, resultclass=TimedResult).run(suite)
    report = dict(selector=selector, tests=result.testsRun, skipped=len(result.skipped),
                  failures=len(result.failures), errors=len(result.errors),
                  expected_failures=len(result.expectedFailures),
                  unexpected_successes=len(result.unexpectedSuccesses),
                  passed=result.wasSuccessful() and result.testsRun > 0,
                  seconds=time.perf_counter()-started, timings=result.timings)
    with Path(output).open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    return 0 if report["passed"] else 1


def selectors(requested, root=ROOT):
    names = requested or ["tests."+path.stem for path in sorted((root / "tests").glob("test_*.py"))]
    if not names or any(not SELECTOR.fullmatch(name) for name in names):
        raise ValueError("Use dotted tests.test_module[.Class[.method]] selectors.")
    # No overlapping selections: accidentally running a module and one of its
    # tests would inflate totals and waste work.
    if len(set(names)) != len(names) or any(a.startswith(b+".") for a in names for b in names if a != b):
        raise ValueError("Test selections overlap or are duplicated.")
    return names


def run_one(selector, folder, timeout, root=ROOT):
    started = time.perf_counter()
    env = dict(os.environ)
    # Prevent four workers from each starting a full BLAS/OpenMP thread pool.
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        env[key] = "1"
    env["PYTHONHASHSEED"] = "0"
    report_path = folder / "result.json"
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", selector,
               "--worker-output", str(report_path), "--root", str(root)]
    try:
        with (folder / "tests.log").open("x", encoding="utf-8") as log:
            process = subprocess.run(command, cwd=root, env=env, stdout=log,
                                     stderr=subprocess.STDOUT, timeout=timeout)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report["selector"] != selector or not isinstance(report.get("passed"), bool):
            raise ValueError("Worker report identity is invalid.")
        report["passed"] = report["passed"] and process.returncode == 0
        report["exit_code"] = process.returncode
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        report = dict(selector=selector, passed=False, tests=0, skipped=0, failures=0, errors=1,
                      expected_failures=0, unexpected_successes=0, timings=[],
                      seconds=time.perf_counter()-started, error=type(error).__name__+": "+str(error))
    report["log"] = folder.name+"/tests.log"
    return report


def run(requested, output, jobs=4, timeout=3600, previous=None, root=ROOT):
    root, output = Path(root).resolve(), Path(output).resolve()
    if type(jobs) is not int or not 1 <= jobs <= 8 or timeout <= 0:
        raise ValueError("Use 1–8 workers and a positive per-selection timeout.")
    names = selectors(requested, root)
    # Optional longest-first scheduling uses real previous measurements.
    if previous:
        prior = json.loads(Path(previous).read_text(encoding="utf-8"))
        weights = {row["selector"]: row["seconds"] for row in prior["modules"]}
        names.sort(key=lambda name: (-weights.get(name, 0), name))
    if output.exists() or any(output.is_relative_to(root / folder) for folder in ("tests", "tools", "config", "assets", "game", "cities")):
        raise ValueError("Choose a new test-log directory outside source/assets/city packages.")
    output.mkdir(parents=True)
    started = time.perf_counter()
    reports = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        pending = {}
        for index, name in enumerate(names):
            folder = output / f"{index:03d}_{name}"
            folder.mkdir()
            pending[pool.submit(run_one, name, folder, timeout, root)] = name
        for future in as_completed(pending):
            report = future.result()
            reports.append(report)
            print(f"{'PASS' if report['passed'] else 'FAIL'} {report['selector']}: "
                  f"{report['tests']} tests, {report['seconds']:.1f}s", flush=True)
    totals = {key: sum(row[key] for row in reports)
              for key in ("tests", "skipped", "failures", "errors", "expected_failures", "unexpected_successes")}
    summary = dict(schema_version=1, kind="PARALLEL_UNITTEST_RUN", jobs=jobs,
                   seconds=time.perf_counter()-started, passed=all(row["passed"] for row in reports),
                   selection="explicit" if requested else "all_test_modules",
                   modules=sorted(reports, key=lambda row: row["selector"]), **totals)
    with (output / "summary.json").open("x", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
    print(f"{'PASS' if summary['passed'] else 'FAIL'}: {totals['tests']} tests, "
          f"{totals['skipped']} skipped, {summary['seconds']:.1f}s; {output / 'summary.json'}")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suites", nargs="*")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--previous", type=Path, help="Earlier summary.json for measured longest-first scheduling.")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--worker-output", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if not SELECTOR.fullmatch(args.worker) or not args.worker_output:
            parser.error("Invalid internal worker arguments.")
        return worker(args.worker, args.worker_output, args.root)
    if not args.output:
        parser.error("--output must be a new log directory.")
    report = run(args.suites, args.output, args.jobs, args.timeout, args.previous, args.root)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
