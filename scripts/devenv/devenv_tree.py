"""What a scripts/devenv folder holds, so data.sh send can prove a box runs the same tools as the laptop, and
devenv.sh that the container runs the same tools as the checkout called.

  python3 -I devenv_tree.py list <dir>          one line per entry under <dir>, sorted: kind, path, detail
  python3 -I devenv_tree.py diff <a> <b> [<a name> <b name>]
                                                compare two listings (files); print each path that differs, exit 1.
                                                The names (default: "the laptop's", "the box's") say whose copy is whose

data.sh send runs `list` on the laptop's copy, and pipes this same file over SSH to run `list` on the box's (the box's
own copy of this file is never used). Two folders are the same only when every entry matches: each folder, each
file's bytes and executable bit, each symlink's target, any other kind of entry by its kind. Two exceptions, each
written by a program on its own and read by none of the tools: a real `__pycache__` folder (Python reads a .pyc there
only while it matches its source), and a regular file named `.DS_Store` (macOS Finder's).
A folder holding any symlink is refused outright (`list` exits 3, naming it): the same link text can lead to different
files in two copies, and scripts/devenv holds none. Paths are JSON strings, so a name holding a tab or a newline cannot pass for two entries.
Standard library only: it runs on the laptop and on the box.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys


def entries(root: str) -> list[str]:
    out = []

    def walk(rel: str) -> None:
        with os.scandir(os.path.join(root, rel) if rel else root) as it:
            for e in it:
                path = f"{rel}/{e.name}" if rel else e.name
                st = os.lstat(e.path)
                if stat.S_ISDIR(st.st_mode):
                    if e.name == "__pycache__":
                        continue
                    out.append(f"dir\t{json.dumps(path)}\t-")
                    walk(path)
                elif stat.S_ISLNK(st.st_mode):
                    out.append(f"link\t{json.dumps(path)}\t{json.dumps(os.readlink(e.path))}")
                elif stat.S_ISREG(st.st_mode):
                    if e.name == ".DS_Store":
                        continue
                    h = hashlib.sha256()
                    with open(e.path, "rb") as f:
                        for chunk in iter(lambda: f.read(1 << 16), b""):
                            h.update(chunk)
                    x = "x" if st.st_mode & 0o111 else "-"
                    out.append(f"file\t{json.dumps(path)}\t{h.hexdigest()} {x}")
                else:
                    out.append(f"other\t{json.dumps(path)}\t{stat.S_IFMT(st.st_mode)}")

    walk("")
    return sorted(out)


class BadListing(Exception):
    pass


def by_path(lines: list[str]) -> dict[str, str]:
    got = {}
    for line in lines:
        try:
            kind, path, detail = line.split("\t")
            got[json.loads(path)] = f"{kind} {detail}"
        except ValueError:
            raise BadListing(line[:200]) from None
    return got


def read_listing(path: str) -> list[str]:
    with open(path) as f:
        return [line for line in f.read().split("\n") if line]


def differences(first: list[str], second: list[str], names: tuple[str, str]) -> list[str]:
    """Each path whose entry differs between two listings, saying which copy (names[0] or names[1]) holds it alone."""
    a, b = by_path(first), by_path(second)
    out = []
    for path in sorted(set(a) | set(b)):
        if path not in b:
            out.append(f"only in {names[0]} copy: {path}")
        elif path not in a:
            out.append(f"only in {names[1]} copy: {path}")
        elif a[path] != b[path]:
            out.append(f"differs: {path}")
    return out


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "list":
        if not os.path.isdir(argv[1]):
            print(f"no folder {argv[1]}", file=sys.stderr)
            return 2
        listed = entries(argv[1])
        links = [json.loads(line.split("\t")[1]) for line in listed if line.startswith("link\t")]
        if links:
            print(f"a symlink is not allowed in {argv[1]} (two copies could lead to different files): "
                  f"{', '.join(links)}", file=sys.stderr)
            return 3
        print("\n".join(listed))
        return 0
    if len(argv) in (3, 5) and argv[0] == "diff":
        names = (argv[3], argv[4]) if len(argv) == 5 else ("the laptop's", "the box's")
        try:
            found = differences(read_listing(argv[1]), read_listing(argv[2]), names)
        except BadListing as e:
            print(f"a listing holds a line that is not an entry: {e}", file=sys.stderr)
            return 2
        print("\n".join(found))
        return 1 if found else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
