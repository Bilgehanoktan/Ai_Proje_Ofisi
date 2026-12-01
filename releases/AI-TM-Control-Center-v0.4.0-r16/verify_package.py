"""Verify the R16 release files against the bundled SHA-256 manifest."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys


def main():
    root = Path(__file__).resolve().parent
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    entries = manifest["files"]
    if manifest["version"] != "0.4.0-r16" or not entries:
        print("Manifest version or file list invalid", file=sys.stderr)
        return 1
    for name, expected in entries.items():
        relative = PurePosixPath(name)
        target = (root / name).resolve()
        if (relative.is_absolute() or ".." in relative.parts or not target.is_relative_to(root)
                or not re.fullmatch(r"[0-9a-f]{64}", expected) or not target.is_file()
                or hashlib.sha256(target.read_bytes()).hexdigest() != expected):
            print(f"SHA-256 FAIL: {name}", file=sys.stderr)
            return 1
    print(f"SHA-256 PASS: {len(entries)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
