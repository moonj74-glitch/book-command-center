"""Preserve explicit Checker options and run only a pinned compatible package for them."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from .security import bounded_read, contained, local_path

OPTION_KEYS = ("epub_leave_out", "approved_headers_footers")
# SHA-256 of the sorted relative Python-file/SHA-256 inventory of each Checker build that passed
# tests/test_checker_handoff.py itself (set BCC_TEST_CHECKER to its source). Add a build only after that.
VERIFIED_CHECKERS = {
    "11656c206a448320ded3eac286baae5e4ab85e6114adf4f2f5c4f56b0ae488ec": "1.8.0 (Dec 18)",
    "57139c67615aa131e5e501c8c3349fd7999e289562fd4eec8b269dd8a7e088c8": "1.9.0 (Dec 23, commit 5ea160f)",
    "0554f49ac50095ef23a7d448b4284c7714bfc682c362b5780eab7de6d2f04494": "1.9.1 (Dec 24, commit 6116673)",
    "e100dcd1d097716e5aecbc9e3f6d70aa46f5a5a5fd8d60c7a8bbeb473a72d204": "1.9.2 (Dec 26, commit cece965)",
}
MARKER = "BCC_CHECKER_HANDOFF: "


def validate_options(options):
    if not isinstance(options, dict) or any(k not in OPTION_KEYS for k in options):
        raise ValueError("Invalid Publishing Checker options. Save the explicit options again.")
    for key, values in options.items():
        if (not isinstance(values, list) or len(values) > 200
                or any(not isinstance(v, str) or not v.strip() or any(ord(c) < 32 for c in v) for v in values)):
            raise ValueError(f"{key} needs a list of up to 200 nonblank lines.")
        if len(set(values)) != len(values):
            raise ValueError(f"{key} contains a repeated line.")
    return options


def book_options(con, code):
    row = con.execute("SELECT checker_options FROM books WHERE code=?", (code,)).fetchone()
    if row is None:
        raise ValueError("No such book.")
    if row["checker_options"] is None:
        return {}
    try:
        return validate_options(json.loads(row["checker_options"]))
    except (TypeError, ValueError) as exc:
        raise ValueError("Stored Publishing Checker options are invalid. Review and save them again.") from exc


def form_options(fields):
    # An enabled empty list is meaningful, particularly for no approved header/footer words.
    return validate_options({
        key: [line.strip() for line in fields.get(key, "").splitlines() if line.strip()]
        for key in OPTION_KEYS if fields.get(key + "_enabled") == "1"
    })


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _fingerprint(files):
    return _sha(json.dumps({k: _sha(v) for k, v in files.items()}, sort_keys=True).encode())


def pinned_package(cfg):
    root = local_path(cfg.get("publishing_checker_dir") or "")
    package = contained(root, root / "publishing_checker")
    if not package.is_dir():
        raise ValueError("Choose a verified Publishing Checker source folder, not a ZIP or missing folder.")
    files = {}
    for path in sorted(package.rglob("*.py")):
        path = contained(package, path)
        files[path.relative_to(root).as_posix()] = bounded_read(path)
    if "publishing_checker/__init__.py" not in files or "publishing_checker/manifest.py" not in files:
        raise ValueError("The selected Publishing Checker package is incomplete.")
    fingerprint = _fingerprint(files)
    expected = cfg.get("publishing_checker_sha256")
    if expected is None:
        accepted = set(VERIFIED_CHECKERS)
    elif isinstance(expected, str) and re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        accepted = {expected.lower()}
    else:
        raise ValueError("publishing_checker_sha256 must be a verified 64-character SHA-256 fingerprint.")
    if fingerprint not in accepted:
        # Git on Windows can write the same files with Windows line ends. The code is the same, so it is the same build.
        files = {k: v.replace(b"\r\n", b"\n") for k, v in files.items()}
        if _fingerprint(files) in accepted:
            fingerprint = _fingerprint(files)
    if fingerprint not in accepted:
        raise ValueError(f"The selected Publishing Checker is not the pinned compatible build "
                         f"(found {fingerprint}). Choose the verified source folder and matching fingerprint. "
                         "A version number alone is insufficient.")
    return root, fingerprint, files


def freeze_manifest(cfg, path, options):
    vault = Path(cfg["_data"]) / "vault"
    path = contained(vault, path)
    raw = bounded_read(path)
    data = json.loads(raw)
    saved_options = {key: data[key] for key in OPTION_KEYS if key in data}
    if saved_options != options:
        raise ValueError("The generated manifest does not contain the exact requested Checker options.")
    # Keep relative chapter paths valid by retaining the manifest beside the generated one.
    target = contained(vault, path.with_name(f"publishing-checker-manifest-{uuid.uuid4().hex}.json"))
    with target.open("xb") as stream:
        stream.write(raw)
    return target, _sha(raw)


_CHILD = r"""
import hashlib, json, sys
from pathlib import Path
root, manifest, expected_hash, manuscript, report = sys.argv[1:]
root = Path(root)
manifest = Path(manifest)
sys.path.insert(0, str(root))
import publishing_checker as app
from publishing_checker.manifest import load_manifest
if not Path(app.__file__).is_relative_to(root):
    raise SystemExit("BCC Checker refused an unexpected module origin.")
try:
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("The manifest changed before preflight.")
    data = json.loads(raw)
    options = {k:data[k] for k in ("epub_leave_out","approved_headers_footers") if k in data}
    parsed, findings = load_manifest(str(manifest))
    errors = [f.message for f in findings if f.severity == "ERROR"]
    if parsed is None or errors or any(getattr(parsed,k,None) != v for k,v in options.items()):
        raise ValueError("; ".join(errors) or "Checker did not retain the exact requested options.")
except (OSError, ValueError, TypeError) as exc:
    print("BCC Checker preflight refused: " + str(exc), file=sys.stderr)
    raise SystemExit(3)
print("BCC_CHECKER_HANDOFF: " + json.dumps({"version":app.__version__,
      "manifest_sha256":expected_hash,"options":options}), flush=True)
from publishing_checker.cli import main
raise SystemExit(main([str(manifest), manuscript, "--save-report", report]))
"""


def run_pinned(package, path, manifest_sha256, options, manuscript, report):
    root, fingerprint, files = package
    # Execute an exact private copy, excluding cached bytecode and any other package on sys.path.
    with tempfile.TemporaryDirectory(prefix="checker-code-", dir=str(report.parent)) as tmp:
        snapshot = Path(tmp)
        for relative, content in files.items():
            target = snapshot / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", _CHILD, str(snapshot),
             str(path), manifest_sha256, str(manuscript), str(report)],
            cwd=snapshot, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    receipts = [line[len(MARKER):] for line in proc.stdout.splitlines() if line.startswith(MARKER)]
    if len(receipts) != 1:
        raise ValueError(f"Checker handoff was not verified. {proc.stderr[-800:].strip()}")
    receipt = json.loads(receipts[0])
    if receipt.get("options") != options or receipt.get("manifest_sha256") != manifest_sha256:
        raise ValueError("Checker did not confirm the exact options and manifest.")
    if _sha(bounded_read(path)) != manifest_sha256:
        raise ValueError("The run manifest changed while the check was in progress.")
    if proc.returncode in (0, 1):
        saved_report = bounded_read(report).decode("utf-8", errors="replace")
        hashes = re.findall(r"(?m)^    SHA-256 ([0-9a-fA-F]{64})\r?$", saved_report)
        if not hashes or hashes[0].lower() != manifest_sha256:
            raise ValueError("The saved Checker report does not identify the verified run manifest.")
    receipt.update(checker_dir=str(root), checker_sha256=fingerprint)
    return proc, receipt