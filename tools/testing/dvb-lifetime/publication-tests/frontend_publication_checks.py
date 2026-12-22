# SPDX-License-Identifier: GPL-2.0-only
"""Guarded frontend worker publication/task-ownership regressions.

Captures actual stop, internal start, start wrapper and unregister functions,
plus the actual worker's final-exit tail. Uses stable userspace task identities,
separate worker-base/creator-owner/transient-stop references, and deterministic
schedule hooks. No actual task, wait, free, invalid dereference or device exists.

Hooks cover worker entry/exit inside kthread_run/wake_up_process before creator
return, and natural exit after the stop guard but before its task argument is
evaluated. Stop validates identity/liveness without dereferencing its argument.
The same fixture supports run-based baseline and create/get/publish/wake ownership.

Boundary: kernel scheduling, task internals, memory ordering, lockdep and semaphore
wait queues are modeled. This detects specific ownership/state counterexamples;
it is not kernel race reproduction or proof of all concurrent executions.

Exit 0: all scenarios pass; 1: clean behavioral assertion failure; 2: setup,
compilation, timeout or unexpected termination (never behavioral Red).
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def mask(source):
    return re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                  lambda match: " " * len(match.group()), source, flags=re.DOTALL)


def block_end(source, opening):
    clean = mask(source)
    if clean[opening] != "{":
        raise ValueError("Expected opening code brace")
    depth = 0
    for index in range(opening, len(source)):
        if clean[index] == "{":
            depth += 1
        elif clean[index] == "}":
            depth -= 1
            if not depth:
                return index + 1
    raise ValueError("Unterminated captured block")


def function(source, name):
    pattern = re.compile(r"^(?:static )?(?:int|void) " + re.escape(name)
                         + r"\([^;{]*\)\s*\{", re.MULTILINE)
    definitions = list(pattern.finditer(source))
    if len(definitions) != 1:
        raise ValueError(f"Expected exactly one definition of {name}, got {len(definitions)}")
    match = definitions[0]
    return source[match.start():block_end(source, match.end() - 1)]


def exit_tail(worker):
    matches = list(re.finditer(r"if\s*\(dvb_powerdown_on_sleep\)\s*\{", mask(worker)))
    if len(matches) != 1:
        raise ValueError("Expected one worker powerdown block before final exit protocol")
    tail = worker[block_end(worker, matches[0].end() - 1):worker.rfind("\n}")]
    if "return 0;" not in tail or "semheld" not in tail or "thread" not in tail:
        raise ValueError("Unexpected worker final-exit layout")
    return tail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--expected-source-sha256")
    parser.add_argument("--emit-only", action="store_true")
    args = parser.parse_args()
    path = args.source_dir / "dvb_frontend.c"
    original = path.read_bytes()
    digest = sha256(original)
    if args.expected_source_sha256 and digest != args.expected_source_sha256.lower():
        raise ValueError(f"Requested source identity differs: {digest}")
    source = original.decode("utf-8")
    captures = {name: function(source, name) for name in
                ("dvb_frontend_stop", "__dvb_frontend_start",
                 "dvb_frontend_start", "dvb_unregister_frontend")}
    tail = exit_tail(function(source, "dvb_frontend_thread"))
    template = Path(__file__).with_name("frontend_publication_harness.c.in").read_text("utf-8")
    for marker, code in (("/* CAPTURED_WORKER_EXIT */", tail),
                         ("/* CAPTURED_FUNCTIONS */", "\n\n".join(captures.values()))):
        if template.count(marker) != 1:
            raise ValueError(f"Expected one insertion marker {marker}")
        template = template.replace(marker, code)
    args.build_dir.mkdir(parents=True, exist_ok=False)
    harness = args.build_dir / "frontend_publication_harness.c"
    harness.write_text(template, encoding="utf-8", newline="\n")
    print(json.dumps({"stage": "capture", "source": str(path.resolve()),
                      "source_sha256": digest,
                      "function_sha256": {name: sha256(code.encode()) for name, code in captures.items()},
                      "worker_exit_sha256": sha256(tail.encode()),
                      "generated_sha256": sha256(template.encode()),
                      "model": "stable task identities; deterministic schedules; no actual frees or dereferences"}), flush=True)
    if args.emit_only:
        return 0
    executable = args.build_dir / "frontend_publication_harness"
    command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O0",
               str(harness), "-o", str(executable)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    print(json.dumps({"stage": "compile", "argv": command, "returncode": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}), flush=True)
    if result.returncode:
        return 2
    cases = ("exit-inside-launch", "exit-between-stop-check-use", "creation-failure",
             "stop-before-threadfn", "normal-stop", "natural-exit-before-stop",
             "connected-reopen", "permanent-remove-no-restart", "removed-before-start",
             "repeated-stop", "natural-exit-interrupted-reopen", "natural-exit-create-failure")
    failures = 0
    for case in cases:
        result = subprocess.run([str(executable.resolve()), case], capture_output=True,
                                text=True, timeout=5)
        print(json.dumps({"stage": "scenario", "scenario": case,
                          "returncode": result.returncode, "stdout": result.stdout,
                          "stderr": result.stderr}), flush=True)
        if result.returncode not in (0, 1):
            print(json.dumps({"stage": "invalid_result", "reason": "Only clean assertions count as behavioral failure"}), flush=True)
            return 2
        failures += result.returncode == 1
    print(json.dumps({"stage": "summary", "scenarios": len(cases),
                      "failed_assertions": failures}), flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"stage": "setup_error", "error": str(error)}), flush=True)
        sys.exit(2)
