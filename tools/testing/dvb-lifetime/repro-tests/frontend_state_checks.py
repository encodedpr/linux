# SPDX-License-Identifier: GPL-2.0-only
"""Guarded worker-state, restart and compat-ioctl regression checks.

Compile on the Linux build host against source-before then source-candidate using distinct
--build-dir paths. Captures actual start, stop, unregister and compat-ioctl
functions, plus the actual worker exit branch and final thread/exit block. The
rest of the tuning worker, kernel scheduling, timers and locking are modeled.
No device operations, actual frees, threads, or invalid accesses are performed.

The worker snippets execute once through a bounded wrapper. kthread_stop runs
those snippets synchronously, and kthread_create records creation without running
the full tuning worker. This checks marker preservation and callback dispatch,
not scheduler concurrency, signal timing, ABI compat structure conversion,
hardware tuning, media teardown, or a complete kernel frontend lifecycle.

Exit 1 means clean behavioral assertions failed. Exit 2 means setup/compiler/
timeout/unexpected-termination failure, which is not behavioral Red.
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


def mask_noncode(source):
    return re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                  lambda match: " " * len(match.group()), source, flags=re.DOTALL)


def balanced_end(source, opening):
    masked = mask_noncode(source)
    if masked[opening] != "{":
        raise ValueError("Expected an opening code brace")
    depth = 0
    for offset in range(opening, len(source)):
        if masked[offset] == "{":
            depth += 1
        elif masked[offset] == "}":
            depth -= 1
            if not depth:
                return offset + 1
    raise ValueError("Unterminated captured code block")


def function(source, name):
    pattern = re.compile(r"^(?:static )?(?:int|void|long) " + re.escape(name)
                         + r"\([^;{]*\)\s*\{", re.MULTILINE)
    definitions = list(pattern.finditer(source))
    if len(definitions) != 1:
        raise ValueError(f"Expected one definition of {name}, found {len(definitions)}")
    match = definitions[0]
    return source[match.start():balanced_end(source, match.end() - 1)]


def worker_fragments(worker):
    pattern = re.compile(r"if\s*\(kthread_should_stop\(\)\s*\|\|\s*dvb_frontend_is_exiting\(fe\)\)\s*\{")
    matches = list(pattern.finditer(mask_noncode(worker)))
    if len(matches) != 1:
        raise ValueError("Expected one worker stop/exiting branch")
    match = matches[0]
    branch = worker[match.start():balanced_end(worker, match.end() - 1)]
    markers = ("\tfepriv->thread = NULL;", "\tWRITE_ONCE(fepriv->thread, NULL);")
    found = [marker for marker in markers if marker in worker]
    if len(found) != 1 or worker.count(found[0]) != 1:
        raise ValueError("Expected one worker final thread reset")
    marker = found[0]
    tail_marker = '\t/* Publish thread exit only after its final frontend accesses. */'
    tail = worker[worker.index(tail_marker if tail_marker in worker else marker):worker.rfind("\n}")]
    if "return 0;" not in tail or "mb();" not in tail or "if (semheld)" not in tail:
        raise ValueError("Unexpected worker final-exit layout")
    return branch, tail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--emit-only", action="store_true")
    args = parser.parse_args()
    source_path = args.source_dir / "dvb_frontend.c"
    source_bytes = source_path.read_bytes()
    source = source_bytes.decode("utf-8")
    worker = function(source, "dvb_frontend_thread")
    branch, tail = worker_fragments(worker)
    captures = {name: function(source, name) for name in
                ("dvb_frontend_stop", "dvb_frontend_start",
                 "dvb_unregister_frontend", "dvb_frontend_compat_ioctl")}
    if 'static int __dvb_frontend_start(' in source:
        captures = {'__dvb_frontend_start': function(source, '__dvb_frontend_start'), **captures}
    template = Path(__file__).with_name("frontend_state_harness.c.in").read_text("utf-8")
    replacements = {
        "/* CAPTURED_WORKER_EXIT_BRANCH */": branch,
        "/* CAPTURED_WORKER_EXIT_TAIL */": tail,
        "/* CAPTURED_FUNCTIONS */": "\n\n".join(captures.values()),
    }
    for marker, code in replacements.items():
        if template.count(marker) != 1:
            raise ValueError(f"Expected one insertion marker {marker}")
        template = template.replace(marker, code)
    args.build_dir.mkdir(parents=True, exist_ok=False)
    harness = args.build_dir / "frontend_state_harness.c"
    harness.write_text(template, encoding="utf-8", newline="\n")
    hashes = {name: sha256(code.encode()) for name, code in captures.items()}
    hashes.update({"worker_exit_branch": sha256(branch.encode()),
                   "worker_exit_tail": sha256(tail.encode())})
    print(json.dumps({"stage": "capture", "source": str(source_path.resolve()),
                      "source_sha256": sha256(source_bytes), "captured_sha256": hashes,
                      "generated_sha256": sha256(template.encode()),
                      "scope": "bounded exit snippets and real start/stop/unregister/compat dispatch; modeled scheduler"}), flush=True)
    if args.emit_only:
        return 0
    executable = args.build_dir / "frontend_state_harness"
    command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O0",
               str(harness), "-o", str(executable)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    print(json.dumps({"stage": "compile", "argv": command, "returncode": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}), flush=True)
    if result.returncode:
        return 2
    cases = ("worker-epilogue-without-sem", "worker-epilogue-drain", "start-unregister-interleaving", "removed-worker-self-exit", "unregister-prevents-restart",
             "removed-live-worker-restart", "connected-close-reopen",
             "compat-removed-get", "compat-removed-set", "compat-connected-get",
             "compat-connected-set", "compat-native-fallback")
    failed = 0
    for case in cases:
        result = subprocess.run([str(executable.resolve()), case], capture_output=True,
                                text=True, timeout=5)
        print(json.dumps({"stage": "scenario", "scenario": case,
                          "returncode": result.returncode, "stdout": result.stdout,
                          "stderr": result.stderr}), flush=True)
        if result.returncode not in (0, 1):
            print(json.dumps({"stage": "invalid_result", "reason": "Only clean assertion failure counts as behavioral failure"}), flush=True)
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
