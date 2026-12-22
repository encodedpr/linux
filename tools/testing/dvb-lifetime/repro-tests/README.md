# Captured-source WinTV lifecycle regression models

Verified final result: all 80 scenarios passed with these exact helper bytes
on Linux x86_64 using native GCC 16.2.1 with
`-std=c11 -Wall -Wextra -Werror -O0`. The final frontend source SHA-256 was
`1416e75ba13ca55487354d7166420ae67e7ad50b1778f8463f7a5c86c946ed81`.
All suites passed; inputs, snapshots and helpers remained unchanged. Final
receipt SHA-256:
`22207d0fb708d33145e4fe797a3aed624bb05c049ac365bdec5ca07c4676c601`.
Private outputs are excluded. The root `VALIDATION.json` records sanitized
results and exact identities; its kernel-build boundary is incremental, with
no hardware validation.

This package runs five retained guarded suites (68 scenarios) and the sibling
frontend-publication suite (12 scenarios, 80 total). It compiles captured functions from the source you
provide into native userspace C models. It does not load modules, operate DVB
devices, use a network connection, install dependencies, or start a Linux kernel.

Use an already installed Python 3.11 or newer and a native GCC-compatible C11
compiler with standard C headers. Run on the designated Linux build host. A
kernel cross-compiler cannot produce the native executables these models run.
The source may be a complete kernel tree or a flat directory containing:

- `dvb_frontend.c` and `dvb_frontend.h`
- `lgdt3306a.c` and `lgdt3306a.h`
- `em28xx-dvb.c`

Preserve `repro-tests/` and `publication-tests/` as sibling directories. From any
working directory, use absolute paths or paths relative to that working directory:

```sh
python3 /path/to/repro-tests/run_tests.py \
  --source-dir /path/to/linux \
  --build-dir /path/to/new-model-run \
  --cc /usr/bin/gcc
```

For a relocated publication suite, add
`--publication-tests-dir /path/to/publication-tests`. To deliberately run only
the five earlier suites, add `--skip-publication-tests`. That option omits the
new worker-race checks and must not be described as complete validation.

`--build-dir` must not already exist and must be outside both the source tree
and test packages. Use a different directory for every run. Required source
files are copied into that directory before any suite runs, then hashed again
afterward. All generated harnesses, executables, compiler temporary files,
compiler version output, per-suite JSONL logs, and `RESULTS.json` remain there.
`SHA256SUMS` covers the generated files other than itself. No original input is
edited or removed. The runner checks helper and source hashes before/after.

Exit codes:

- `0`: every selected suite compiled and passed its expected scenario count.
- `1`: at least one clean, bounded behavioral assertion failed.
- `2`: setup, compiler, timeout, unexpected termination, skipped contract,
  incorrect scenario count, or changing input/helper bytes invalidated the run.

The wrapper prints a `package_summary` JSON record and writes `RESULTS.json`
with exact commands, execution host, Python/compiler identity, observed UTC
times, source/helper SHA-256 values, scenario totals and classifications.
Compiler/setup failures are not behavioral Red. Run the original and corrected
sources separately, then compare the per-scenario evidence. A baseline predating
the ownership API may skip that contract; the wrapper deliberately rejects that
as a complete passing run. The dedicated publication suite can be run directly
to isolate its before/after behavioral checks.

| Retained suite | Scenarios | Boundary |
| --- | ---: | --- |
| LGDT opt-in | 27 | binding/frontend/config/module ownership bookkeeping |
| Unstarted worker | 6 | inherited semaphore permit and stopped-before-entry path |
| Frontend state | 12 | bounded worker-exit, restart and compat dispatch snippets |
| Core/parent | 13 | final storage hook and bridge parent reference ordering |
| Target lifecycle | 10 | target registration, removal, feed and reference accounting |

The two worker suites preserve their case counts while adapting fixture fields,
create/wake helpers and owner-reference assertions for the retained-task design.
Their `owner_refs` fields count only the driver-owned reference. The separate
publication suite models worker-base, creator-owner and transient-stop references.

The publication suite's own README lists its scenarios and controlled schedule
points. Its 12-case count is enforced separately and added to the retained 68.

These models replace kernel scheduling, locks, waits, memory freeing, module
operations, USB/I2C transfers, and portions of device registration with stable
fixtures and guarded bookkeeping. They can expose specific ordering and
ownership mistakes. They cannot establish kernel memory ordering, all possible
interleavings, real task lifetime, lockdep/KASAN cleanliness, safe hardware
disconnect, module unload, RF lock or A/V streaming. No modeled pass is evidence
that a real kernel unregister, shutdown, or recovery will complete.

The package-level `MANIFEST.json` records predecessor and included helper hashes.
SPDX comments and two generic docstrings are the only helper packaging changes.
These exact included helper bytes passed the final 80-case run. Historical
input records and private verification outputs are retained separately.
