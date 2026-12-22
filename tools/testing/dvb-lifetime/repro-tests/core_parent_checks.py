# SPDX-License-Identifier: GPL-2.0-only
"""Guarded contract checks for actual DVB lifetime hook and em28xx parent code.

Run on the Linux build host against source-candidate in a new --build-dir. This compiles the
actual set-lifetime/final-free/parent-free/register functions with stable fixture
storage and bookkept releases. No real frees, module operations, or device I/O.

The baseline has no new lifetime API. Its run emits an explicit skipped-contract
record instead of compiling a missing function or calling that a behavioral Red.
The saved original lifecycle Red remains the before-change behavioral evidence.

Core registration, open/base reference counts, backend release, and fops module
ownership are modeled boundaries. The actual adapter sets the fops owner in
dvbdev.c; this suite does not compile that registration machinery. It tests the
new ownership API without a self-module-pin workaround, not real module unload,
concurrent locking, full probe/unwind, media teardown, or USB driver behavior.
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


def extract(source, name, optional=False):
    pattern = re.compile(r"^(?:static )?(?:int|void) " + re.escape(name)
                         + r"\([^;{]*\)\s*\{", re.MULTILINE)
    matches = list(pattern.finditer(source))
    if not matches and optional:
        return None
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one definition of {name}, got {len(matches)}")
    masked = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                    lambda match: " " * len(match.group()), source, flags=re.DOTALL)
    depth = 0
    for position in range(matches[0].end() - 1, len(source)):
        if masked[position] == "{":
            depth += 1
        elif masked[position] == "}":
            depth -= 1
            if not depth:
                return source[matches[0].start():position + 1]
    raise ValueError(f"Unterminated function {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--emit-only", action="store_true")
    args = parser.parse_args()
    inputs = {name: (args.source_dir / name).read_bytes()
              for name in ("dvb_frontend.c", "em28xx-dvb.c")}
    core = inputs["dvb_frontend.c"].decode("utf-8")
    parent = inputs["em28xx-dvb.c"].decode("utf-8")
    snippets = {
        "dvb_frontend_set_lifetime": extract(core, "dvb_frontend_set_lifetime", optional=True),
        "__dvb_frontend_free": extract(core, "__dvb_frontend_free"),
        "em28xx_dvb_free": extract(parent, "em28xx_dvb_free", optional=True),
        "em28xx_dvb_frontend_free": extract(parent, "em28xx_dvb_frontend_free", optional=True),
        "em28xx_dvb_register_frontend": extract(parent, "em28xx_dvb_register_frontend", optional=True),
    }
    print(json.dumps({"stage": "capture", "source_dir": str(args.source_dir.resolve()),
                      "source_sha256": {name: sha256(data) for name, data in inputs.items()},
                      "function_sha256": {name: sha256(code.encode()) for name, code in snippets.items() if code}}), flush=True)
    optional_names = ("dvb_frontend_set_lifetime", "em28xx_dvb_free",
                      "em28xx_dvb_frontend_free", "em28xx_dvb_register_frontend")
    present = [bool(snippets[name]) for name in optional_names]
    if not any(present):
        print(json.dumps({"stage": "skipped_contract", "reason": "Baseline predates lifetime-hook API",
                          "scenarios_run": 0, "behavioral_red": "Use saved original lifecycle Red; missing API is not a failing behavioral test"}), flush=True)
        return 0
    if not all(present):
        raise ValueError("Partial lifetime-hook implementation requires harness review")
    template = Path(__file__).with_name("core_parent_harness.c.in").read_text("utf-8")
    marker = "/* CAPTURED_FUNCTIONS */"
    if template.count(marker) != 1:
        raise ValueError("Expected one captured-function marker")
    generated = template.replace(marker, "\n\n".join(snippets.values()))
    args.build_dir.mkdir(parents=True, exist_ok=False)
    harness = args.build_dir / "core_parent_harness.c"
    harness.write_text(generated, encoding="utf-8", newline="\n")
    print(json.dumps({"stage": "generated", "path": str(harness.resolve()),
                      "sha256": sha256(generated.encode())}), flush=True)
    if args.emit_only:
        return 0
    executable = args.build_dir / "core_parent_harness"
    command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O0",
               str(harness), "-o", str(executable)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    print(json.dumps({"stage": "compile", "argv": command, "returncode": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}), flush=True)
    if result.returncode:
        return 2
    cases = ("install-hook", "null-callback", "unregistered-hook", "duplicate-hook",
             "final-order-zero", "final-order-one", "final-order-multiple",
             "frontend-before-parent", "unregistered-free", "register-failure",
             "hook-install-failure", "untargeted-board", "independent-dual")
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
