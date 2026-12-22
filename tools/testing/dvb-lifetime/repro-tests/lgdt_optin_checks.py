# SPDX-License-Identifier: GPL-2.0-only
"""Guarded LGDT opt-in contract checks using actual probe/release/remove source.

Copies the established ownership harness boundaries into a separate suite. Existing
ownership cases opt in with refcounted_frontend=true. Explicit false cases require
legacy I2C release-NULL/free-on-remove behavior, no callback module pin, and correct
probe-failure cleanup. This is safe stable-storage bookkeeping, not real I2C,
module unloading, a full kernel lifecycle, or a concurrent execution proof.

Run original generic r3 first as Red, then the coordinator's opt-in port as Green
in a new build directory. Both CONFIG_MEDIA_ATTACH modes are compiled.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def digest(data):
    return hashlib.sha256(data).hexdigest()


def extract(source, name, optional=False):
    pattern = re.compile(r"^static (?:int|void) " + re.escape(name)
                         + r"\([^;{]*\)\s*\{", re.MULTILINE)
    matches = list(pattern.finditer(source))
    if optional and not matches:
        return None
    if len(matches) != 1:
        raise ValueError(f"Expected one function definition: {name}, got {len(matches)}")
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
    raise ValueError(f"Unterminated function: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--emit-only", action="store_true")
    args = parser.parse_args()
    source_bytes = (args.source_dir / "lgdt3306a.c").read_bytes()
    source = source_bytes.decode("utf-8")
    names = ("lgdt3306a_release", "lgdt3306a_free_state", "lgdt3306a_release_i2c",
             "lgdt3306a_probe", "lgdt3306a_remove")
    snippets = {name: extract(source, name, optional=name in names[1:3]) for name in names}
    if bool(snippets[names[1]]) != bool(snippets[names[2]]):
        raise ValueError("Partial I2C ownership implementation requires harness review")
    callbacks = bool(snippets[names[1]])
    template = Path(__file__).with_name("lgdt_optin_harness.c.in").read_text("utf-8")
    marker = "/* CAPTURED_FUNCTIONS */"
    if template.count(marker) != 1:
        raise ValueError("Expected one source insertion marker")
    generated = template.replace(marker, "\n\n".join(code for code in snippets.values() if code))
    args.build_dir.mkdir(parents=True, exist_ok=False)
    harness = args.build_dir / "lgdt_optin_harness.c"
    harness.write_text(generated, encoding="utf-8", newline="\n")
    print(json.dumps({"stage": "capture", "source": str((args.source_dir / "lgdt3306a.c").resolve()),
                      "source_sha256": digest(source_bytes), "i2c_ownership_callbacks": callbacks,
                      "function_sha256": {name: digest(code.encode()) for name, code in snippets.items() if code},
                      "generated_sha256": digest(generated.encode())}), flush=True)
    if args.emit_only:
        return 0
    failures = 0
    scenarios = 0
    for media_attach in (True, False):
        mode = "attach-enabled" if media_attach else "attach-disabled"
        executable = args.build_dir / ("lgdt_optin_" + mode)
        command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O0"]
        if media_attach:
            command.append("-DCONFIG_MEDIA_ATTACH=1")
        command.extend([str(harness), "-o", str(executable)])
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        print(json.dumps({"stage": "compile", "mode": mode, "argv": command,
                          "returncode": result.returncode, "stdout": result.stdout,
                          "stderr": result.stderr}), flush=True)
        if result.returncode:
            return 2
        cases = ["remove-close-zero", "remove-close-one", "remove-close-multiple",
                 "close-remove-one", "close-remove-multiple", "legacy-release",
                 "mux-alloc-failure", "mux-add-failure"]
        cases.extend(["legacy-i2c-no-module-pin", "legacy-i2c-remove",
                      "legacy-i2c-pin-unavailable", "legacy-i2c-mux-alloc-failure",
                      "legacy-i2c-mux-add-failure"])
        if media_attach and callbacks:
            cases.append("module-pin-failure")
        for case in cases:
            result = subprocess.run([str(executable.resolve()), case], capture_output=True,
                                    text=True, timeout=5)
            print(json.dumps({"stage": "scenario", "mode": mode, "scenario": case,
                              "returncode": result.returncode, "stdout": result.stdout,
                              "stderr": result.stderr}), flush=True)
            if result.returncode not in (0, 1):
                print(json.dumps({"stage": "invalid_result", "reason": "Only clean assertions count as behavioral failure"}), flush=True)
                return 2
            failures += result.returncode == 1
            scenarios += 1
    print(json.dumps({"stage": "summary", "scenarios": scenarios, "failed_assertions": failures}), flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"stage": "setup_error", "error": str(error)}), flush=True)
        sys.exit(2)
