# SPDX-License-Identifier: GPL-2.0-only
"""Bounded Red check for stopping a frontend worker before its threadfn runs.

Captures supplied frontend stop/start/unregister functions. A successful start
leaves its semaphore held for the new worker. The kthread_stop stub either models
a normal worker exit that returns that semaphore, or returns -EINTR without ever
running the worker function. No kernel thread or device is touched.

down() records a would-block observation and permits guarded continuation so the
test is bounded. That continuation is NOT evidence that real unregister would
complete. down_interruptible() records the same observation and returns -EINTR.
The meaningful assertions are that stopping returns the inherited lock, clears
the never-run thread pointer, wakes a modeled queued reader, and prevents any
would-block observation in later unregister/restart.

Run with an already installed compiler only. No dependency installs are needed.
Exit 1 is behavioral failure; exit 2 is setup/compile/timeout/unexpected termination
and must not be reported as behavioral Red. --expected-source-sha256 pins the
requested snapshot; use a new output directory for each candidate check.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def function(source, name):
    pattern = re.compile(r"^(?:static )?(?:void|int) " + re.escape(name)
                         + r"\([^;{]*\)\s*\{", re.MULTILINE)
    matches = list(pattern.finditer(source))
    if len(matches) != 1:
        raise ValueError(f"Expected one complete definition of {name}, got {len(matches)}")
    masked = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                    lambda match: " " * len(match.group()), source, flags=re.DOTALL)
    depth = 0
    for index in range(matches[0].end() - 1, len(source)):
        if masked[index] == "{":
            depth += 1
        elif masked[index] == "}":
            depth -= 1
            if not depth:
                return source[matches[0].start():index + 1]
    raise ValueError(f"Unterminated function {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cc", default="clang" if os.name == "nt" else "cc")
    parser.add_argument("--expected-source-sha256")
    parser.add_argument("--emit-only", action="store_true")
    args = parser.parse_args()
    source_path = args.source_dir / "dvb_frontend.c"
    source_bytes = source_path.read_bytes()
    source_hash = sha256(source_bytes)
    if args.expected_source_sha256 and source_hash != args.expected_source_sha256.lower():
        raise ValueError(f"Source identity differs from requested snapshot: {source_hash}")
    source = source_bytes.decode("utf-8")
    names = ("dvb_frontend_stop", "__dvb_frontend_start", "dvb_frontend_start",
             "dvb_unregister_frontend")
    captured = {name: function(source, name) for name in names}
    template = Path(__file__).with_name("frontend_unstarted_harness.c.in").read_text("utf-8")
    marker = "/* CAPTURED_FUNCTIONS */"
    if template.count(marker) != 1:
        raise ValueError("Expected exactly one insertion marker")
    generated = template.replace(marker, "\n\n".join(captured.values()))
    args.build_dir.mkdir(parents=True, exist_ok=False)
    harness = args.build_dir / "frontend_unstarted_harness.c"
    harness.write_text(generated, encoding="utf-8", newline="\n")
    print(json.dumps({"stage": "capture", "source": str(source_path.resolve()),
                      "source_sha256": source_hash,
                      "function_sha256": {name: sha256(code.encode()) for name, code in captured.items()},
                      "generated_sha256": sha256(generated.encode()),
                      "mode": "safe bookkeeping; inherited semaphore; no kernel/device access"}), flush=True)
    if args.emit_only:
        return 0
    executable = args.build_dir / ("frontend_unstarted_harness.exe" if os.name == "nt"
                                   else "frontend_unstarted_harness")
    command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O0"]
    if os.name == "nt":
        command.append("-fuse-ld=lld")
    command.extend([str(harness), "-o", str(executable)])
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    print(json.dumps({"stage": "compile", "argv": command, "returncode": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}), flush=True)
    if result.returncode:
        return 2
    cases = ("aborted-stop", "aborted-unregister", "aborted-restart",
             "entered-stop", "entered-unregister", "entered-restart")
    failed = 0
    for case in cases:
        result = subprocess.run([str(executable.resolve()), case], capture_output=True,
                                text=True, timeout=5)
        print(json.dumps({"stage": "scenario", "scenario": case,
                          "returncode": result.returncode, "stdout": result.stdout,
                          "stderr": result.stderr}), flush=True)
        if result.returncode not in (0, 1):
            print(json.dumps({"stage": "invalid_result", "reason": "Only clean assertions count as behavioral failure"}), flush=True)
            return 2
        failed += result.returncode == 1
    print(json.dumps({"stage": "summary", "scenarios": len(cases), "failed_assertions": failed}), flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"stage": "setup_error", "error": str(error)}), flush=True)
        sys.exit(2)
