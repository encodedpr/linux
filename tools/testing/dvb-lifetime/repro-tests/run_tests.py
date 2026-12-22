# SPDX-License-Identifier: GPL-2.0-only
"""Run captured-source userspace models; this does not run a Linux kernel."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys


SOURCE_FILES = {
    "dvb_frontend.c": "drivers/media/dvb-core/dvb_frontend.c",
    "dvb_frontend.h": "include/media/dvb_frontend.h",
    "lgdt3306a.c": "drivers/media/dvb-frontends/lgdt3306a.c",
    "lgdt3306a.h": "drivers/media/dvb-frontends/lgdt3306a.h",
    "em28xx-dvb.c": "drivers/media/usb/em28xx/em28xx-dvb.c",
}
SUITES = (
    ("lgdt-optin", "lgdt_optin_checks.py", 27),
    ("frontend-unstarted", "frontend_unstarted_checks.py", 6),
    ("frontend-state", "frontend_state_checks.py", 12),
    ("core-parent", "core_parent_checks.py", 13),
    ("target-lifecycle", "upstream_lifecycle_checks.py", 10),
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def contained(path, parent):
    return path == parent or parent in path.parents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True,
                        help="full Linux source tree or flat directory of the five source files")
    parser.add_argument("--build-dir", type=Path, required=True,
                        help="new output directory; existing paths are refused")
    parser.add_argument("--cc", default="gcc", help="installed native compiler executable")
    parser.add_argument("--publication-tests-dir", type=Path,
                        default=Path(__file__).resolve().parent.parent / "publication-tests")
    parser.add_argument("--skip-publication-tests", action="store_true",
                        help="run only the 68 earlier models; this is an incomplete worker-race check")
    args = parser.parse_args()
    package = Path(__file__).resolve().parent
    source = args.source_dir.resolve(strict=True)
    output = args.build_dir.resolve()
    if output.exists():
        raise ValueError("--build-dir must not already exist")
    if contained(output, source) or contained(output, package):
        raise ValueError("--build-dir must be outside the source and test package")
    compiler = shutil.which(args.cc)
    if not compiler:
        raise ValueError("Compiler not found; supply an existing native compiler with --cc")
    paths = {}
    for name, relative in SOURCE_FILES.items():
        path = source / relative if (source / relative).is_file() else source / name
        if not path.is_file():
            raise ValueError(f"Missing required input: {relative} (or flat {name})")
        paths[name] = path
    suites = [(name, package / script, count) for name, script, count in SUITES]
    if not args.skip_publication_tests:
        publication = args.publication_tests_dir.resolve(strict=True)
        if contained(output, publication):
            raise ValueError("--build-dir must be outside publication tests")
        suites.append(("frontend-publication", publication / "frontend_publication_checks.py", 12))
    for _, script, _ in suites:
        if not script.is_file():
            raise ValueError(f"Missing suite: {script}")
    helpers = {}
    for folder in {script.parent for _, script, _ in suites}:
        for path in sorted(folder.iterdir()):
            if path.is_file() and (path.suffix == ".py" or path.name.endswith(".c.in")):
                helpers[str(path)] = digest(path)
    before = {name: digest(path) for name, path in paths.items()}
    output.mkdir(parents=True, exist_ok=False)
    snapshot = output / "source"
    snapshot.mkdir()
    for name, path in paths.items():
        shutil.copyfile(path, snapshot / name)
        if digest(snapshot / name) != before[name]:
            raise ValueError(f"Source changed while copying {name}")
    temp = output / "tmp"
    temp.mkdir()
    env = os.environ.copy()
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(temp),
                "TMP": str(temp), "TEMP": str(temp)})
    version = subprocess.run([compiler, "--version"], capture_output=True, text=True,
                             env=env, cwd=output, timeout=15)
    (output / "compiler-version.log").write_text(version.stdout + version.stderr, encoding="utf-8")
    if version.returncode:
        raise ValueError("Compiler --version failed; see compiler-version.log")
    record = {
        "format_version": 1, "started_utc": utc_now(), "execution_host": socket.gethostname(),
        "scope": "guarded captured-source userspace models; no kernel scheduler or device operations",
        "source_directory": str(source), "source_sha256": before,
        "helper_sha256": helpers, "python": sys.version, "compiler": compiler,
        "compiler_version_log_sha256": digest(output / "compiler-version.log"),
        "publication_suite_included": not args.skip_publication_tests, "runs": [],
    }
    status = 0
    for name, script, expected in suites:
        command = [sys.executable, "-B", str(script), "--source-dir", str(snapshot),
                   "--build-dir", str(output / name), "--cc", compiler]
        log = output / (name + ".jsonl")
        started = utc_now()
        try:
            with log.open("w", encoding="utf-8") as stream:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                        env=env, cwd=output, timeout=240)
            returncode = result.returncode
        except subprocess.TimeoutExpired:
            returncode = 2
        entries = []
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
                if isinstance(entry, dict):
                    entries.append(entry)
            except json.JSONDecodeError:
                continue
        summaries = [entry for entry in entries if entry.get("stage") == "summary"]
        summary = summaries[0] if len(summaries) == 1 else None
        valid = (returncode in (0, 1) and summary is not None
                 and isinstance(summary.get("scenarios"), int) and summary["scenarios"] > 0
                 and isinstance(summary.get("failed_assertions"), int)
                 and 0 <= summary["failed_assertions"] <= summary["scenarios"]
                 and (expected is None or summary["scenarios"] == expected)
                 and (returncode == int(bool(summary["failed_assertions"]))))
        classification = "pass" if valid and returncode == 0 else "behavioral_failure" if valid else "setup_failure"
        status = max(status, returncode if valid else 2)
        run = {"name": name, "argv": command, "started_utc": started, "finished_utc": utc_now(),
               "returncode": returncode, "classification": classification, "summary": summary,
               "log": log.name, "log_sha256": digest(log)}
        record["runs"].append(run)
        print(json.dumps(run), flush=True)
    record["source_unchanged"] = all(digest(path) == before[name] for name, path in paths.items())
    record["snapshot_unchanged"] = all(digest(snapshot / name) == value for name, value in before.items())
    record["helpers_unchanged"] = all(digest(Path(path)) == value for path, value in helpers.items())
    if not all(record[key] for key in ("source_unchanged", "snapshot_unchanged", "helpers_unchanged")):
        status = 2
    record.update({"finished_utc": utc_now(), "exit_code": status,
                   "scenarios": sum(run["summary"]["scenarios"] for run in record["runs"] if run["summary"]),
                   "result": "pass" if status == 0 else "behavioral_failure" if status == 1 else "setup_failure"})
    (output / "RESULTS.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    outputs = {str(path.relative_to(output)): digest(path)
               for path in sorted(output.rglob("*")) if path.is_file()}
    (output / "SHA256SUMS").write_text("".join(f"{value}  {name}\n" for name, value in outputs.items()), encoding="utf-8")
    print(json.dumps({"stage": "package_summary", "exit_code": status,
                      "scenarios": record["scenarios"], "receipt": str(output / "RESULTS.json")}), flush=True)
    return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"stage": "setup_error", "error": str(error)}), flush=True)
        sys.exit(2)
