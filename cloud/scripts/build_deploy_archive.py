"""Build the Lambda deploy archive so identical inputs give identical bytes.

Terraform hashes the archive, so a changed timestamp or entry order would show
up as a code change on every build. Entries are sorted and written with a fixed
time and mode, and bytecode is left out.
"""

import argparse
import zipfile
from pathlib import Path

FIXED_TIME = (1980, 1, 1, 0, 0, 0)
FILE_ATTR = 0o644 << 16


def is_bytecode(name: str) -> bool:
    return "__pycache__" in name.split("/") or name.endswith(".pyc")


def build_archive(
    site_dir: Path, placeholder_zip: Path, src_pkg_dir: Path, out: Path
) -> list[str]:
    """Write the archive to out and return the stub modules it had to add."""
    package = src_pkg_dir.name
    entries: dict[str, bytes] = {}
    for path in site_dir.rglob("*"):
        if path.is_file():
            entries[path.relative_to(site_dir).as_posix()] = path.read_bytes()

    stubs: set[str] = set()
    with zipfile.ZipFile(placeholder_zip) as zf:
        for name in zf.namelist():
            parts = name.split("/")
            if len(parts) < 3 or parts[0] != package or name.endswith("/"):
                continue
            if (src_pkg_dir / parts[1]).is_dir():
                continue
            entries.setdefault(name, zf.read(name))
            stubs.add(parts[1])

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(n for n in entries if not is_bytecode(n)):
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = FILE_ATTR
            zf.writestr(info, entries[name])
    return sorted(stubs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--placeholder", type=Path, required=True)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    stubs = build_archive(args.site, args.placeholder, args.src, args.out)
    print(f"wrote {args.out}; stub modules added: {', '.join(stubs) or 'none'}")


if __name__ == "__main__":
    main()
