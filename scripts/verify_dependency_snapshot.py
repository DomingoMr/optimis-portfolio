#!/usr/bin/env python3
"""Verify the installed validation environment matches the reviewed exact pins.

This compares package identities and versions, not wheel hashes. Different wheel
builds on macOS and Linux still need their own runtime checks. Bootstrap tools
pip/setuptools/wheel are outside the runtime snapshot and audited separately.
"""

from __future__ import annotations

import importlib.metadata
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_TOOLS = {"pip", "setuptools", "wheel"}
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)$")


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def expected_versions(file: Path) -> dict[str, str]:
    expected = {}
    for number, line in enumerate(file.read_text().splitlines(), start=1):
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        match = PIN.fullmatch(value)
        if match is None:
            raise ValueError(f"Snapshot line {number} must contain a package with one exact version")
        name, version = canonical(match[1]), match[2]
        if name in expected:
            raise ValueError(f"Snapshot line {number} duplicates package {name}")
        expected[name] = version
    if not expected:
        raise ValueError("The dependency snapshot is empty")
    return expected


def main() -> int:
    expected = expected_versions(ROOT / "constraints-validated.txt")
    installed = {canonical(dist.metadata["Name"]): dist.version
                 for dist in importlib.metadata.distributions()}
    differences = []
    for name, version in sorted(expected.items()):
        if installed.get(name) != version:
            differences.append(f"{name}: expected {version}, installed {installed.get(name, 'MISSING')}")
    for name in sorted(installed.keys() - expected.keys() - BOOTSTRAP_TOOLS):
        differences.append(f"{name}: installed package is absent from the reviewed snapshot")
    if differences:
        print("Dependency snapshot mismatch:", file=sys.stderr)
        for item in differences:
            print(item, file=sys.stderr)
        return 1
    print(f"Reviewed dependency snapshot matches {len(expected)} installed packages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
