# Faster Python regression

Use affected tests during development, then the complete suite at a release
milestone. A focused run is **not** a full-suite result.

```powershell
# One changed behavior (fastest feedback).
.\.venv\Scripts\python.exe -m unittest `
  tests.test_terrain_sidewalks.TerrainSidewalkGeometryTests -v

# Independent affected modules, separate Python processes.
.\.venv\Scripts\python.exe -m tools.run_tests `
  tests.test_terrain_sidewalks tests.test_map_sidewalk_preservation `
  tests.test_map_native_validation --jobs 4 --output work\tests_sidewalks_1

# All Python test modules, with the same bounded workers.
.\.venv\Scripts\python.exe -m tools.run_tests `
  --jobs 4 --output work\tests_full_1
```

Choose new output directories. Default is up to four workers; use `--jobs 2`
if memory/disk contention dominates, or `--jobs 1` for a serial comparison.
This runner uses the current Python interpreter and no new dependencies.

Each selection has a private `tests.log` and `result.json`. The final
`summary.json` includes counts, skips, failures, module wall times and individual
test timings. Worker imports, fixture setup and teardown are included in module
wall time; class/module setup can sit outside individual test timings.

An optional previous summary schedules measured slow modules first:

```powershell
.\.venv\Scripts\python.exe -m tools.run_tests --jobs 4 `
  --previous work\tests_full_1\summary.json --output work\tests_full_2
```

## Safety and interpretation

* Parallelism is across selected modules/classes/methods, **not** test methods
  sharing one interpreter. Each selection has a fresh process, isolating mocks,
  patched environment variables and globals. Existing synthetic package fixtures
  use private temporary directories.
* BLAS/OpenMP threads are limited to one per child to avoid nested CPU
  oversubscription. The caller's environment is not changed.
* No persistent geometry cache, skipped safety assertions, shortened driving
  routes or reused verification receipts are introduced.
* Missing modules, assertion/import errors, process crashes, empty selections
  and timeouts fail the run. Duplicate/overlapping selectors are rejected.
  Worker timeout defaults to one hour per selection and is configurable.
* Full discovery means every top-level `tests/test_*.py` module in this repository.
  New nested test layouts or tests that write shared checkout paths must be
  reviewed before parallel execution. `unittest discover` remains supported.
* Native Godot import, visual/integration and drive verification stays separate.
  Do not run multiple native jobs against the same project/import cache or
  change code/runtime content during verification.
* This is local test evidence, not a signed verification receipt or permission
  to select a map. It does not run generation on a selected package or modify
  `city.local.json`.

Start with targeted geometry tests, broaden to the affected package/preservation
modules, then run a full regression once per integrated milestone. Avoid repeating
the complete suite after documentation-only evidence updates.

## Local benchmark

The same six sidewalk/expansion/native-verifier/ground-support modules ran 61
tests with one skip in both modes:

* Serial `unittest`: 385.507 s (`sidewalk_new_area_regression_v4.log`).
* Four isolated workers: 228.9 s (`work/sidewalk_parallel_benchmark_v1/summary.json`).

That is approximately 41% less elapsed time (1.68× throughput) on this local
run, not a guaranteed speedup on every machine. Expansion-state preservation
was the longest module at 228.4 s; module-level parallelism cannot shorten that
critical path. Measured individual timings can guide a later fixture-cost review
without caching away validation or sharing mutable packages.

The subsequent full run at `6980908` passed 742 tests (715 passed, 27 skipped)
in 1095.0 s (18m15s), recorded in
`work/parallel_full_release_v1/summary.json`. The earlier, slightly smaller
733-test serial run took 2645.6 s (44m06s); this comparison is indicative,
not an identical-suite controlled benchmark. The full run's longest module was
`tests.test_ground_finish` at 791.6 s, making it the next profiling target.
