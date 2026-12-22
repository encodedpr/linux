# WinTV dualHD frontend lifetime repair: review package

This directory contains proposed Linux media driver repairs and regression
models against `torvalds/linux` commit
`b3b75d4f18c4fe2f2be3cb718095483d46330808`, hosted in the public
`encodedpr/linux` fork on review branch
`fix/em28xx-dvb-disconnect-lifetime`. These are unsigned RFC drafts,
not an upstream submission.

The repair addresses a WinTV dualHD 01595 disconnect lifetime sequence in
which open frontend handles can outlive demodulator, adapter and bridge
storage. The revised core protocol creates the worker stopped, retains its
task identity, publishes the owner/running state, and then wakes the worker.
Stopping joins the retained owner while removal prevents restart. LGDT storage
ownership remains opt-in; the 01595 bridge retains its parent until final
frontend destruction. Separate feed guards reject disconnected transfers.

Apply the patches in `review-series/series` order. Their SHA-256 identities and
intermediate source identities are in `review-series/MANIFEST.json`.

| Patch | Scope |
| --- | --- |
| 1 | Existing em28xx MFE registration-failure unwind prerequisite, reconstructed and credited to Guangshuo Li |
| 2 | Frontend worker ownership, startup/removal synchronization and callback drain |
| 3 | Explicit LGDT3306A storage ownership and safe legacy configuration defaults |
| 4 | Core final-storage hook and WinTV 01595 adapter/bridge parent retention |
| 5 | Disconnected/missing-transfer rejection and balanced feed counts |

The earlier dual-TS extension-list patch is outside this series. This package
does not contain a broad kernel source snapshot, deployment recipe, compiled
modules, private incident evidence, device logs or generated model outputs.

## Validation status

The exact final source and included helper bytes passed the recorded compile,
ABI, model and style checks. `VALIDATION.json` contains exact source, patch,
helper, resolved-configuration and retained artifact hashes. The final frontend
source SHA-256 is
`1416e75ba13ca55487354d7166420ae67e7ad50b1778f8463f7a5c86c946ed81`.

- Eight AArch64 incremental build stages passed: baseline, patches 1 through 5,
  final modules with features off, and final builtins with modules disabled.
  The modules-with-features-on configuration is the patch-5 build. Linux x86_64
  hosted the GCC 12.2.0 cross-toolchain with `W=1`, 8 CPU and 8 GiB container
  limits. All recorded incremental rebuild diagnostic lists were empty.
- All 35 module ELF, imported-symbol CRC and vermagic checks passed. The
  builtin image contained the checked lifetime, attach and feed functions.
- All 80 captured-source model scenarios passed with these exact helper bytes
  using native GCC 16.2.1 and `-std=c11 -Wall -Wextra -Werror -O0`: 27 LGDT
  opt-in, 6 unstarted-worker, 12 frontend-state, 13 core/parent, 10 target-lifecycle
  and 12 frontend-publication scenarios. Inputs, snapshots and helpers remained
  unchanged. The final model receipt SHA-256 is
  `22207d0fb708d33145e4fe797a3aed624bb05c049ac365bdec5ca07c4676c601`.
- All five patches passed strict current-base checkpatch at 80 columns with
  zero errors, warnings or checks. Absent sign-off and unverified Fixes tags
  were exempted for these unsigned RFC drafts.

Builds reused cached outputs from the same pinned source, configurations and
toolchain. All six affected source inputs were restored with fresh mtimes
before rebuilding the baseline. This is an incremental compile/link result;
a clean-from-empty full build is not claimed. The three resolved final
configurations are included in `configs/`. `BUILDING.md` describes offline
final-configuration reproduction and disk-backed storage requirements.
Retained artifact hashes identify observed outputs; compiled binaries and
private receipts/logs are not included.

The publication regression previously demonstrated two clean behavioral
failures with ten passing controls: worker exit inside launch before the
creator receives its task identity, and natural exit between a stop guard
and evaluation of its task argument. Both schedules pass in the final run.
Compiler/setup errors are separate from behavioral failures. Helper
predecessor hashes remain in `MANIFEST.json`; SPDX comments and two generic
docstrings are the only helper packaging changes.

These models capture selected source functions but replace kernel scheduling,
locks, task internals, wait queues, allocation/freeing and device I/O with
fixtures. They do not prove kernel memory ordering, every interleaving,
lockdep/KASAN cleanliness, module unload, shutdown completion, physical USB
disconnect safety, RF lock or A/V streaming. No device access, module loading,
deployment or hardware validation occurred in these checks.

## Reproduction

Use an existing Python 3.11+ installation and native GCC-compatible C11
compiler on Linux. Keep `repro-tests/` and `publication-tests/` together.
Apply the series to a clean checkout of the exact pinned base, then run:

```sh
python3 /path/to/package/repro-tests/run_tests.py \
  --source-dir /path/to/linux \
  --build-dir /path/to/new-model-run \
  --cc /usr/bin/gcc
```

The output directory must not exist and must be outside the source tree and
both test packages. Use disk-backed workspace and compiler temporary storage.
The runner copies its source inputs, records commands/compiler identity and
input/helper hashes, and checks that the originals and snapshots stayed
unchanged. A complete run must include all six suites and all 80 scenarios.
Exit 0 means all selected suites passed; 1 means a clean behavioral assertion
failed; 2 means setup, compilation, timeout, identity or contract validation
failed. Consult the package READMEs for individual suite boundaries.

The runner records local absolute paths and the execution hostname in its
new private outputs. Review and sanitize those outputs separately before any
future publication; they are not part of this package.

## Attribution and upstream relationship

Patch 1 reconstructs Guangshuo Li's already submitted MFE registration-failure
cleanup against this pinned base. It is not presented as newly authored
lifetime work. Restore the original author identity and certification from
the original submission before including it in a sent series:
<https://lkml.rescloud.iu.edu/hypermail/linux/kernel/2611.2/01806.html>.

The core synchronization repair overlaps YuanZhe Liu's ioctl-drain v4 and
thread-resurrection v3 proposals. The stopped-before-thread-function case and
its return-value handling were established from the v4 proposal. Reconcile
this lifecycle-lock/retained-task alternative with the original authors:
<https://lkml.rescloud.iu.edu/hypermail/linux/kernel/2610.3/05035.html> and
<https://lkml.rescloud.iu.edu/2610.3/04957.html>.

The private final-storage hook also needs comparison with the proposal to
avoid accesses to a removed adapter:
<https://lkml.iu.edu/hypermail/linux/kernel/2612.0/12612.html>.
These links record the retained review context; current upstream acceptance
and overlap have not been refreshed for this staging step.

Human authorship, DCO certification, recipient metadata, introducing/Fixes
commits, current media baseline and maintainer review remain outstanding.
No `Signed-off-by`, `Tested-by` or `Reviewed-by` certification was invented.
Test-local SPDX identifiers describe the authored regression helpers; they
do not assert ownership of the Linux source captured when the tests run.
