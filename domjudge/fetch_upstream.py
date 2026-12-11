"""Restore and verify the complete pinned release without changing upstream files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tarfile
import urllib.request
from pathlib import Path

VERSION = "9.0.1"
NAME = "domjudge-" + VERSION
SHA256 = "3d46b31c296581833ac9f8e9b249d929fc28710e834b1cec68723791a2dceb97"
URL = "https://www.domjudge.org/releases/" + NAME + ".tar.gz"


def verify_tree(archive, tree):
    regular = 0
    for member in archive.getmembers():
        path = tree.parent / member.name
        if member.isfile():
            expected = archive.extractfile(member)
            if not path.is_file() or path.stat().st_size != member.size:
                raise ValueError("missing or changed upstream file: " + member.name)
            with path.open("rb") as actual:
                if hashlib.file_digest(expected, "sha256").digest() != hashlib.file_digest(actual, "sha256").digest():
                    raise ValueError("changed upstream file: " + member.name)
            regular += 1
        elif member.issym() and (not path.is_symlink() or os.readlink(path) != member.linkname):
            raise ValueError("changed upstream symbolic link: " + member.name)
    return regular


def restore(directory, *, verify_only=False):
    directory = Path(directory).absolute()
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / (NAME + ".tar.gz")
    if not archive.exists():
        if verify_only:
            raise FileNotFoundError(archive)
        partial = archive.with_name(archive.name + ".part")
        with urllib.request.urlopen(URL, timeout=60) as source, partial.open("wb") as output:
            while data := source.read(1024 * 1024):
                output.write(data)
        if hashlib.file_digest(partial.open("rb"), "sha256").hexdigest() != SHA256:
            raise ValueError("download checksum differs from pinned official release; partial file preserved")
        partial.rename(archive)
    if hashlib.file_digest(archive.open("rb"), "sha256").hexdigest() != SHA256:
        raise ValueError("official release archive checksum mismatch")
    checksum = directory / (archive.name + ".sha256sum")
    expected = SHA256 + "  " + archive.name + "\n"
    if checksum.exists() and checksum.read_text().split()[:2] != expected.split():
        raise ValueError("existing checksum file conflicts with pinned release")
    if not checksum.exists() and not verify_only:
        checksum.write_text(expected)
    tree = directory / NAME
    with tarfile.open(archive) as source:
        if not tree.exists():
            if verify_only:
                raise FileNotFoundError(tree)
            probe = directory / ".domjudge-filename-probe\\test"
            try:
                probe.touch(exist_ok=False)
            except OSError:
                storage = Path.home() / ".local/share/algoos/domjudge-upstream"
                storage.mkdir(parents=True, exist_ok=True)
            else:
                probe.unlink()
                storage = directory
            target = storage / NAME
            if not target.exists():
                if not all(member.name.split("/")[0] == NAME for member in source.getmembers()):
                    raise ValueError("unexpected archive root")
                source.extractall(storage, filter="data")
            if target != tree:
                tree.symlink_to(target, target_is_directory=True)
        count = verify_tree(source, tree)
    receipt = {
        "version": VERSION,
        "source_url": URL,
        "archive_sha256": SHA256,
        "verified_regular_files": count,
        "upstream_modified": False,
        "layout": "linux_storage_link" if tree.is_symlink() else "in_checkout",
    }
    if not verify_only:
        stored = {key: value for key, value in receipt.items() if key != "layout"}
        (directory / "source-manifest.json").write_text(json.dumps(stored, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path(__file__).parent / "upstream")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(json.dumps(restore(args.directory, verify_only=args.verify), indent=2))


if __name__ == "__main__":
    main()
