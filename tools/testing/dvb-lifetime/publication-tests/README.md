# Frontend worker publication regression suite

`frontend_publication_checks.py` captures actual frontend stop, internal start, start wrapper, unregister, and worker final-exit code from the supplied `dvb_frontend.c`. The C template models task identities and independent worker-base, creator-owner, and temporary stop references. Fixture bytes stay allocated throughout; task arguments are compared against known identity addresses and never dereferenced.

The deterministic schedules cover a worker entering and exiting inside launch/wake before the creator receives its result, and a natural exit after the stop guard but before its task argument is evaluated. The fixture supports both the previous run-based implementation and the proposed create/retain/publish/wake protocol with a separate `thread_task` owner. It asserts observable identity/reference/state safety without requiring the baseline to use a particular creation API.

## Observed Red

The retained authoritative Red run and its detailed record are not included in this package. On the Linux build host, GCC compiled the captured prior-built source with `-std=c11 -Wall -Wextra -Werror -O0` and returned 0 with no diagnostics. The source SHA-256 was `bdd5ccf8b6b3e0a385ac6e7d9cb7dc5c0ab5df671b960ae7de6a4d3837ce1784`.

Exactly two of twelve scenarios failed explicit behavioral assertions:

- `exit-inside-launch`: the creator overwrites the completed worker's cleared running marker with a reclaimable identity; a later stop attempts to consume that invalid identity.
- `exit-between-stop-check-use`: natural exit clears the running marker between the guard and argument evaluation, producing an invalid join argument.

All ten controls passed: creation failure and retry; stop-before-threadfn; normal stop; natural exit before explicit stop; connected reopen; permanent unregister/no restart; removed-before-start; repeated stop; natural-exit interrupted reopen and retry; and natural-exit creation failure and retry.

Log SHA-256: `28a690a556ffcfd53e0f27ce8a41c38f04f57b407e49b03bfe747af8ab5589d4`.

Record SHA-256: `0f54f04c2201ffa2edde7e0a6d0b23fed11a7a7969281508ba8addcab4a72bdd`.

An earlier equivalent Red run is retained separately. The final template marks the run-based stub inline so it will not cause an unused-function setup failure when the corrected source uses create/wake directly. Red was rerun after that fixture-only declaration change; results stayed two failing target cases and ten passing controls.

## Reuse

```text
python3 frontend_publication_checks.py --source-dir <directory-containing-dvb_frontend.c> --build-dir <new-output-directory> --cc gcc
```

Source and output paths are required arguments; the runner has no project-specific path defaults. Optional `--expected-source-sha256` pins a source identity. The JSON summary has `stage=summary`, `scenarios=12`, and `failed_assertions`. Exit 0 means all checks passed, 1 means clean behavioral failures, and 2 means setup/compiler/timeout/unexpected-termination failure. Green is recorded below against the coordinator-supplied corrected source.

Script SHA-256 at the retained Red run:
`8b19d901fccb048796eedc062223fd6edcdcb986b06565ca89ce1fc6378a07fc`.

Template SHA-256 at the retained Red run: `ef357063f3364864a4c7e9d6db70411dc4b17a802e3d1701cd792d8ea915c211`.


## Observed Green

All 12 publication cases passed against final frontend source SHA-256
`1416e75ba13ca55487354d7166420ae67e7ad50b1778f8463f7a5c86c946ed81`
on Linux x86_64 with native GCC 16.2.1. Both previously failing schedules and
all ten controls passed. The full package passed all 80 scenarios with these
exact helper bytes. The root `VALIDATION.json` records final source/helper
and retained suite-log hashes. Private outputs are excluded. Inputs, snapshots
and helpers remained unchanged.

## Limits

The full tuning worker, kernel scheduler, atomic memory ordering, lockdep, reference implementation, and semaphore wait queues are modeled. Would-block observations are recorded without blocking. The worker final-exit tail and creator/stop/unregister functions are captured source, but the fixture's struct layout is a userspace model rather than kernel ABI verification. These checks establish the stated counterexamples and regression controls; they do not reproduce a kernel crash or prove all interleavings.

Staged copies add test-local SPDX identifiers without executable logic changes.
Their exact included hashes passed the final run; predecessor hashes are
preserved in the package-level manifest. No private outputs or compiled harnesses are included.
