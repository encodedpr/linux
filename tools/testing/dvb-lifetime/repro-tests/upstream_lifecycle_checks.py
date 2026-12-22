# SPDX-License-Identifier: GPL-2.0-only
"""Upstream target lifecycle variant with explicit LGDT opt-in and demod[2].

Captures the same actual functions as the retained original lifecycle suite.
The fixture sets refcounted_frontend=true and configures the target's first demod
slot; its second demod slot is NULL. No original harness or source is modified.
Reference, semaphore, and transfer operations remain guarded bookkeeping.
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


def function(source, name):
    """Extract exactly one whole definition, ignoring braces in comments/literals."""
    pattern = re.compile(
        r"^(?:static\s+)?(?:inline\s+)?(?:int|void)\s+" + re.escape(name)
        + r"\s*\([^;{]*\)\s*\{", re.MULTILINE)
    definitions = list(pattern.finditer(source))
    if len(definitions) != 1:
        raise ValueError(f"Expected one definition of {name}, found {len(definitions)}")
    start = definitions[0].start()
    opening = definitions[0].end() - 1
    # Replacing non-code with spaces preserves offsets for the brace scanner.
    masked = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                    lambda match: " " * len(match.group()), source,
                    flags=re.DOTALL)
    depth = 0
    for offset in range(opening, len(source)):
        if masked[offset] == "{":
            depth += 1
        elif masked[offset] == "}":
            depth -= 1
            if depth == 0:
                return source[start:offset + 1]
    raise ValueError(f"Unterminated definition of {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--emit-only", action="store_true")
    args = parser.parse_args()
    sources = {name: (args.source_dir / name).read_bytes()
               for name in ("lgdt3306a.c", "em28xx-dvb.c", "dvb_frontend.c")}
    snippets = []
    candidate = 'static void lgdt3306a_free_state' in sources['lgdt3306a.c'].decode()
    if candidate:
        for filename, names in (
            ('lgdt3306a.c', ('lgdt3306a_free_state', 'lgdt3306a_release_i2c')),
            ('em28xx-dvb.c', ('em28xx_dvb_free', 'em28xx_dvb_frontend_free',
                              'em28xx_dvb_unregister_adapter')),
        ):
            for name in names:
                snippets.append((name, function(sources[filename].decode(), name)))
    for filename, names in (
        ("lgdt3306a.c", ("lgdt3306a_remove",)),
        ("dvb_frontend.c", ("dvb_unregister_frontend",)),
        ("em28xx-dvb.c", ("em28xx_start_feed", "prevent_sleep",
                          "em28xx_unregister_dvb", "em28xx_dvb_fini")),
    ):
        for name in names:
            captured = function(sources[filename].decode("utf-8"), name)
            snippets.append((name, captured))
    template = Path(__file__).with_name("upstream_lifecycle_harness.c.in").read_text("utf-8")
    marker = "/* CAPTURED_FUNCTIONS */"
    if template.count(marker) != 1:
        raise ValueError("Expected one captured-function insertion marker")
    generated = ('#define CANDIDATE 1\n' if candidate else '') + template.replace(
        marker, "\n\n".join(code for _, code in snippets))
    args.build_dir.mkdir(parents=True, exist_ok=False)
    harness = args.build_dir / "upstream_lifecycle_harness.c"
    harness.write_text(generated, encoding="utf-8", newline="\n")
    print(json.dumps({
        "stage": "capture", "source_dir": str(args.source_dir.resolve()),
        "source_sha256": {name: sha256(data) for name, data in sources.items()},
        "function_sha256": {name: sha256(code.encode()) for name, code in snippets},
        "generated_sha256": sha256(generated.encode()),
        "generated": str(harness.resolve()),
        "boundary": "guarded userspace stubs; no actual frees or device I/O",
    }), flush=True)
    if args.emit_only:
        return 0
    executable = args.build_dir / "upstream_lifecycle_harness"
    command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O0",
               str(harness), "-o", str(executable)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    print(json.dumps({"stage": "compile", "argv": command,
                      "returncode": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}), flush=True)
    if result.returncode:
        return 2
    cases = ("demod-zero", "demod-one", "demod-multiple", "adapter-zero",
             "adapter-one", "adapter-multiple", "feed-connected", "feed-disconnected",
             "core-idle", "core-inflight")
    failed = 0
    for case in cases:
        result = subprocess.run([str(executable.resolve()), case], capture_output=True,
                                text=True, timeout=5)
        print(json.dumps({"stage": "scenario", "scenario": case,
                          "returncode": result.returncode,
                          "stdout": result.stdout, "stderr": result.stderr}), flush=True)
        if result.returncode not in (0, 1):
            print(json.dumps({"stage": "invalid_result", "scenario": case,
                              "reason": "Only a clean assertion failure counts as Red"}), flush=True)
            return 2
        failed += result.returncode == 1
    print(json.dumps({"stage": "summary", "scenarios": len(cases),
                      "failed_assertions": failed}), flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"stage": "setup_error", "error": str(error)}), flush=True)
        sys.exit(2)
