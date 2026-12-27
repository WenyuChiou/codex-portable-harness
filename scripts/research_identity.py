"""Read-only checks for the managed Research Hub before pip and before use."""
from __future__ import annotations

import base64
import csv
import hashlib
import os
import re
from importlib.metadata import PathDistribution
from pathlib import Path

import notebooklm_compat
from bootstrap import _reject_symlinks
from common import load_json, sha256

MODULES = (
    "__init__.py", "cli.py", "cli_entry.py", "cli_workflow.py", "workflow_runtime.py",
    "skills_data/research-workflow-orchestrator/SKILL.md",
    "skills_data/research-workflow-orchestrator/references/tool-adapters.md",
    "skills_data/research-workflow-orchestrator/references/workflow-contract.md",
)
REPO = "WenyuChiou/research-hub"


def windows_path_fits(home: Path, longest: int) -> bool:
    # Git long paths do not relax the Python build backend's path budget.
    return len(str(home / "tmp").encode("utf-16-le")) // 2 + 80 + longest < 248


def site_path(home: Path) -> Path:
    return home / "research-runtime" / ("Lib" if os.name == "nt" else "lib/python3.12") / "site-packages"


def _distribution(home: Path, site: Path, name: str, version: str) -> Path:
    stem = name.replace("-", "_")
    matches = list(site.glob(stem + "-*.dist-info"))
    expected = site / f"{stem}-{version}.dist-info"
    if matches != [expected]:
        raise ValueError(f"missing, stale or duplicate {name} distribution")
    metadata = expected / "METADATA"
    _reject_symlinks(metadata, home)
    if not metadata.is_file():
        raise ValueError(f"missing {name} metadata")
    dist = PathDistribution(expected)
    if dist.metadata.get_all("Name") != [name] or dist.metadata.get_all("Version") != [version]:
        raise ValueError(f"unexpected {name} metadata")
    return expected


def _required(home: Path, path: Path) -> None:
    _reject_symlinks(path, home)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"missing research runtime file: {path.name}")


def _recorded(home: Path, info: Path, *paths: Path) -> None:
    """Compare only named local payloads. Never follow paths from RECORD."""
    _required(home, info / "RECORD")
    with (info / "RECORD").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    for path in paths:
        _required(home, path)
        key = Path(os.path.relpath(path, info.parent)).as_posix()
        matched = [row for row in rows if row and row[0] == key]
        expected = base64.urlsafe_b64encode(bytes.fromhex(sha256(path))).decode().rstrip("=")
        if len(matched) != 1 or len(matched[0]) != 3 or matched[0][1] != "sha256=" + expected:
            raise ValueError(f"unverified installed payload: {path.name}")


def _posix_launcher_bound(raw: bytes, target: bytes) -> bool:
    # Match distlib's literal preamble only. Never parse or run shell input.
    if not target.startswith(b"/") or re.search(rb"[\x00-\x1f\x7f]", target):
        return False
    if b" " not in target and raw.startswith(b"#!" + target + b"\n"):
        return True

    # A long path is emitted bare. Spaces trigger double quotes, which
    # still allow substitution. The same line is a Python triple-quoted string.
    if b" " in target:
        if any(token in target for token in (b'"', b"$", b"`", b"\\", b"'''")):
            return False
        argument = b'"' + target + b'"'
    elif re.fullmatch(rb"[/A-Za-z0-9_@%+=:,.\x80-\xff-]+", target):
        argument = target
    else:
        return False
    return raw.startswith(b"#!/bin/sh\n'''exec' " + argument + b' "$0" "$@"\n' + b"' '''\n")


def _launchers(home: Path, info: Path) -> None:
    runtime = home / "research-runtime"
    marker = runtime / "pyvenv.cfg"
    python = runtime / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    cli = python.with_name("research-hub.exe" if os.name == "nt" else "research-hub")
    _required(home, marker)
    _required(home, python)
    config = marker.read_text(encoding="utf-8")
    if (not re.search(r"(?m)^version = 3\.12\.\d+$", config)
            or not re.search(r"(?m)^include-system-site-packages = false$", config)):
        raise ValueError("expected an isolated Python 3.12 virtual environment")
    _recorded(home, info, cli)
    # pip's Windows launcher embeds its interpreter before the zipped script.
    # A copied launcher may have a valid RECORD but still invoke another venv.
    target = str(python).encode("utf-8")
    raw = cli.read_bytes()
    if os.name == "nt":
        bound = any(b"#!" + arg + b"\nPK" in raw for arg in (target, b'"' + target + b'"'))
    else:
        bound = _posix_launcher_bound(raw, target)
    if not bound:
        raise ValueError("Research Hub launcher targets another interpreter")


def _verify_hub(home: Path, site: Path, spec: dict, commit: str) -> None:
    info = _distribution(home, site, "research-hub-pipeline", spec["research_version"])
    for name in ("direct_url.json", "entry_points.txt"):
        _reject_symlinks(info / name, home)
    origin = load_json(info / "direct_url.json")
    vcs = origin.get("vcs_info")
    if (origin.get("url") != f"https://github.com/{REPO}.git"
            or not isinstance(vcs, dict) or vcs.get("vcs") != "git"
            or vcs.get("commit_id") != commit or vcs.get("requested_revision") != commit
            or any(key in origin for key in ("dir_info", "archive_info", "subdirectory"))):
        raise ValueError("Research Hub origin does not match the exact Git pin")
    entries = [e.value for e in PathDistribution(info).entry_points
               if e.group == "console_scripts" and e.name == "research-hub"]
    if entries != ["research_hub.cli_entry:main"]:
        raise ValueError("unexpected Research Hub console entry")
    for name in MODULES:
        path = site / "research_hub" / name
        _reject_symlinks(path, home)
        if not path.is_file() or sha256(path) != spec["research_module_sha256"][name]:
            raise ValueError(f"Research Hub source mismatch: {name}")
    auth = site / "research_hub/notebooklm/auth.py"
    _reject_symlinks(auth, home)
    if not auth.is_file() or sha256(auth) != spec["notebooklm_upstream_sha256"]:
        raise ValueError("unknown NotebookLM SDK adapter bytes")
    _launchers(home, info)
    _recorded(home, _distribution(home, site, "notebooklm-py", "0.8.7"),
              site / "notebooklm/__init__.py", site / "notebooklm/notebooklm_cli.py")
    _recorded(home, _distribution(home, site, "patchright", "1.64.2"), site / "patchright/__init__.py")
    _recorded(home, _distribution(home, site, "filelock", "4.7.0"), site / "filelock/__init__.py")


def _check_legacy_auth(home: Path, spec: dict) -> None:
    """Guard existing bytes before pip has a chance to replace them."""
    target = site_path(home) / "research_hub/notebooklm/auth.py"
    original = home / "machine-setup/compatibility/notebooklm-auth.upstream.py"
    manifest = original.with_suffix(".json")
    for path in (target, original, manifest):
        _reject_symlinks(path, home)
    upstream = spec["notebooklm_upstream_sha256"]
    if original.exists() and sha256(original) != upstream:
        raise ValueError("preserve the modified NotebookLM rollback copy")
    if manifest.exists():
        known = load_json(manifest)
        if not original.is_file() or known.get("upstream_sha256") != upstream:
            raise ValueError("missing or mismatched NotebookLM rollback copy")
        patched = notebooklm_compat.patched_source(original.read_bytes().decode("utf-8"))
        verified = hashlib.sha256(patched.encode("utf-8")).hexdigest()
        if known.get("patched_sha256") != verified:
            raise ValueError("unverified NotebookLM patch record")
        if target.is_file() and sha256(target) == verified:
            return
    if not target.exists() or sha256(target) == upstream:
        return
    relative = spec.get("notebooklm_legacy_patches", {}).get(sha256(target))
    if relative:
        old = home / relative
        _reject_symlinks(old, home)
        if old.is_file() and sha256(old) == upstream:
            return
    raise ValueError("unknown NotebookLM auth.py drift before installation")


def check(home: Path, spec: dict, *, installed: bool = False) -> dict:
    """Never migrate an older environment in place or rewrite the SDK adapter."""
    mode = spec.get("notebooklm_mode", "legacy")
    longest = spec.get("research_source_max_path")
    if type(longest) is not int or longest <= 0:
        raise ValueError("missing research source path bound")
    fits = windows_path_fits(home, longest)
    if mode == "legacy" and spec.get("research_version") == "1.2.0":
        _check_legacy_auth(home, spec)
        return {"state": "legacy", "windows_path_fits": fits}
    if mode != "sdk" or spec.get("research_distribution") != "research-hub-pipeline":
        raise ValueError("unsupported research profile or NotebookLM mode")
    entries = [s for s in spec.get("sources", []) if s.get("repo", "").endswith("/research-hub")]
    if len(entries) != 1 or entries[0]["repo"] != REPO:
        raise ValueError("expected one canonical Research Hub source")
    commit = entries[0].get("commit")
    hashes = spec.get("research_module_sha256")
    if (not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{40}", commit)
            or not isinstance(hashes, dict) or set(hashes) != set(MODULES)
            or not all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h)
                       for h in [*hashes.values(), spec.get("notebooklm_upstream_sha256")])
            or spec.get("research_version") != "1.16.0" or longest < 115):
        raise ValueError("incomplete SDK profile pins")
    site = site_path(home)
    _reject_symlinks(site, home)
    for path in (home / "machine-setup/compatibility",
                 home / "research-runtime/compatibility-backups"):
        _reject_symlinks(path, home)
        if path.exists():
            raise ValueError("preserve legacy compatibility backups and use a separate clean CODEX_HOME")
    runtime = home / "research-runtime"
    if runtime.exists() or installed:
        _verify_hub(home, site, spec, commit)
        state = "matched"
    else:
        state = "fresh"
    return {"state": state, "commit": commit, "windows_path_fits": fits}
