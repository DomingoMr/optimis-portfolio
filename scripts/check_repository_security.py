#!/usr/bin/env python3
"""Read-only source/history scan; output metadata only, never matched values.

Exit 0: no findings in the selected scope. Exit 1: findings. Exit 2: scan failure.
History means commits reachable from local refs; this is not a remote-host audit.
CSV/PDF/database/env/private-key artifacts are identified without reading their
contents. Only the two approved synthetic CSV fixtures are hashed for acceptance.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
MAX_SOURCE_BYTES = 2_000_000
# Exact hashes of deliberately fabricated fixtures, not a blanket examples exemption.
SYNTHETIC_CSV_HASHES = {
    "examples/trabajadores.csv": "11609f46b9be1995161c44f754fe1a4880ca5301de4c39cc77be0c82b85fc47c",
    "examples/usuarios.csv": "88809e8abd136c243fc98a3ac3fe9ba69530eec717e4d75e7b664f4ac910dcbd",
}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".ttf", ".woff", ".woff2"}
SECRET_NAME = r"(?:[A-Za-z_][A-Za-z_0-9]*_)?(?:PASSWORD|PASSWD|SECRET|SECRET_?KEY|API_?KEY|ACCESS_?TOKEN|AUTH_?TOKEN|CLIENT_?SECRET|PRIVATE_?KEY|TOKEN)"
QUOTED_ASSIGNMENT = re.compile(
    rf"\b(?:{SECRET_NAME})\b[\"']?[ \t]*[:=][ \t]*[\"'](?P<value>[^\"'\r\n]+)[\"']", re.IGNORECASE)
BARE_ASSIGNMENT = re.compile(
    rf"^[ \t]*[\"']?(?:{SECRET_NAME})[\"']?[ \t]*[:=][ \t]*(?P<value>[^\s#,'\"{{}}\[\]()]{{1,}})[ \t]*(?:#.*)?$",
    re.IGNORECASE | re.MULTILINE)
CREDENTIAL_URI = re.compile(
    r"\b(?:postgres(?:ql)?(?:\+[a-z0-9_]+)?|mysql(?:\+[a-z0-9_]+)?|mongodb(?:\+srv)?|redis|amqps?|smtps?)://"
    r"[^\s:/@\"'<>]+:(?P<value>[^\s@\"'<>]+)@", re.IGNORECASE)
TOKEN_RULES = (
    ("PRIVATE_KEY_MATERIAL", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----")),
    ("GITHUB_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b|\bgithub_pat_[A-Za-z0-9_]{80,255}\b")),
    ("AWS_ACCESS_KEY_ID", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("OPENAI_API_KEY", re.compile(r"\bsk-(?:(?:proj|svcacct)-)?[A-Za-z0-9_-]{20,}\b")),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[A-Za-z0-9_-]{35}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("BEARER_JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)


@dataclass(frozen=True)
class Finding:
    path: str
    rule: str
    commit: str
    line: int


def git(root: Path, *args: str) -> bytes:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"}
    return subprocess.check_output(["git", "-C", str(root), *args], env=env, stderr=subprocess.DEVNULL)


def artifact_rule(path: str) -> str | None:
    name = PurePosixPath(path).name
    suffix = PurePosixPath(path).suffix.lower()
    if path.startswith((".local-validation/", ".venv/")):
        return "LOCAL_STATE_ARTIFACT"
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "ENVIRONMENT_FILE"
    if suffix in {".pem", ".key", ".p12", ".pfx"}:
        return "PRIVATE_KEY_FILE"
    if suffix in {".zip", ".tar", ".gz", ".7z", ".rar"}:
        return "ARCHIVE_REQUIRES_REVIEW"
    if suffix in {".pyc", ".pyo"} or "__pycache__" in PurePosixPath(path).parts:
        return "COMPILED_ARTIFACT"
    if suffix in {".csv", ".pdf", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db", ".dump"}:
        return "HISTORICAL_DATA_ARTIFACT"
    if path.startswith("app/data/") and suffix == ".json":
        return "RUNTIME_ASSIGNMENT_DATA"
    return None


def placeholder(value: str, path: str) -> bool:
    """Narrow documentation placeholders and clearly labelled synthetic test values."""
    value = value.strip()
    if re.fullmatch(r"\$\{[^{}]+\}|\{[A-Za-z_][A-Za-z_0-9]*(?:[^{}]*)?\}", value):
        return True
    documentation = path.endswith((".md", ".example"))
    if documentation and (value in {"password", "contraseña", "your_password", "tu_api_key", "CAMBIAR_PASSWORD", "CHANGE_ME", "REPLACE_ME"}
                          or re.fullmatch(r"<[^<>]+>", value)):
        return True
    if path.startswith("tests/") and re.match(r"(?:test|demo|synthetic|fixture|unit[-_]test)[-_]", value, re.IGNORECASE):
        return True
    return False


def scan_source(path: str, raw: bytes, commit: str = "WORKTREE") -> list[Finding]:
    if len(raw) > MAX_SOURCE_BYTES:
        return [Finding(path, "SOURCE_SIZE_LIMIT", commit, 0)]
    if b"\x00" in raw:
        return [Finding(path, "UNCLASSIFIED_BINARY", commit, 0)]
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [Finding(path, "SOURCE_ENCODING_UNSUPPORTED", commit, 0)]
    findings = set()
    for rule, pattern in TOKEN_RULES:
        for match in pattern.finditer(source):
            findings.add(Finding(path, rule, commit, source.count("\n", 0, match.start()) + 1))
    for rule, pattern in (("EMBEDDED_CREDENTIAL_URI", CREDENTIAL_URI),
                          ("SECRET_LITERAL_ASSIGNMENT", QUOTED_ASSIGNMENT),
                          ("SECRET_LITERAL_ASSIGNMENT", BARE_ASSIGNMENT)):
        for match in pattern.finditer(source):
            if not placeholder(match.group("value"), path):
                findings.add(Finding(path, rule, commit, source.count("\n", 0, match.start()) + 1))
    return sorted(findings, key=lambda item: (item.path, item.line, item.rule))


def scan_entry(path: str, reader, commit: str, *, symlink=False, source_size=None) -> list[Finding]:
    if symlink:
        return [Finding(path, "SYMLINK_REQUIRES_REVIEW", commit, 0)]
    rule = artifact_rule(path)
    if rule:
        # Do not parse or scan historical data/private files, including real .env.
        # These exact two synthetic inputs may be hashed without reading rows.
        if path in SYNTHETIC_CSV_HASHES and hashlib.sha256(reader()).hexdigest() == SYNTHETIC_CSV_HASHES[path]:
            return []
        return [Finding(path, rule, commit, 0)]
    if PurePosixPath(path).suffix.lower() in BINARY_SUFFIXES:
        return []
    if source_size is not None and source_size() > MAX_SOURCE_BYTES:
        return [Finding(path, "SOURCE_SIZE_LIMIT", commit, 0)]
    return scan_source(path, reader(), commit)


def read_limited(file: Path) -> bytes:
    with file.open("rb") as handle:
        return handle.read(MAX_SOURCE_BYTES + 1)


def scan_worktree(root: Path) -> list[Finding]:
    paths = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\x00")
    findings = []
    for raw_path in sorted(set(filter(None, paths))):
        path = os.fsdecode(raw_path)
        file = root / path
        if not file.exists() and not file.is_symlink():
            continue  # Unstaged deletion is absent from the tree, not from history.
        if not file.is_file() and not file.is_symlink():
            findings.append(Finding(path, "UNCLASSIFIED_ENTRY", "WORKTREE", 0))
            continue
        findings.extend(scan_entry(path, lambda file=file: read_limited(file), "WORKTREE",
                                   symlink=file.is_symlink(), source_size=lambda file=file: file.stat().st_size))
    return findings


def scan_history(root: Path) -> list[Finding]:
    commits = git(root, "rev-list", "--all").decode("ascii").splitlines()
    if not commits:
        return []
    findings = []
    seen = set()
    for commit in commits:
        # A commit message may also contain credentials. Authors/emails are not emitted.
        message = git(root, "show", "-s", "--format=%B", commit)
        findings.extend(scan_source("<commit-message>", message, commit))
        for record in filter(None, git(root, "ls-tree", "-rz", "--full-tree", commit).split(b"\x00")):
            metadata, raw_path = record.split(b"\t", 1)
            mode, kind, object_id = metadata.decode("ascii").split()
            path = os.fsdecode(raw_path)
            identity = (path, object_id)
            if identity in seen:
                continue
            seen.add(identity)
            if kind != "blob":
                findings.append(Finding(path, "NON_BLOB_ENTRY_REQUIRES_REVIEW", commit, 0))
                continue
            findings.extend(scan_entry(path, lambda oid=object_id: git(root, "cat-file", "blob", oid),
                                       commit, symlink=mode == "120000",
                                       source_size=lambda oid=object_id: int(git(root, "cat-file", "-s", oid))))
    return findings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("worktree", "history", "all"), default="worktree")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        findings = []
        if args.scope in {"worktree", "all"}:
            findings.extend(scan_worktree(args.root.resolve()))
        if args.scope in {"history", "all"}:
            findings.extend(scan_history(args.root.resolve()))
    except (OSError, ValueError, subprocess.SubprocessError):
        # Never stringify an exception: subprocess or decoding errors may include source.
        print(json.dumps([asdict(Finding("<scanner>", "SCAN_FAILED", "UNKNOWN", 0))]))
        return 2
    print(json.dumps([asdict(item) for item in findings], indent=2, ensure_ascii=True))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
