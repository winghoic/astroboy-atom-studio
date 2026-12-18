from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inspect_ext4_backup import StreamingExt4


def main() -> None:
    gz = Path(r"c:\antigravity\astroboy\backup\atom_original_sd.img.gz")
    out_dir = Path(r"c:\antigravity\astroboy\backup\extracted_etc")
    out_dir.mkdir(parents=True, exist_ok=True)

    fs = StreamingExt4(gz)
    # We already know /etc is ino=571263! Read /etc dir directly (1 sweep!)
    etc_inodes = fs.read_inodes([571263])
    etc_raw = fs.read_files(etc_inodes)[571263]
    etc_entries = {name: (ino, ft) for name, ino, ft in fs.parse_dir(etc_raw)}

    want_dirs = ["init.d", "rc5.d", "rc2.d", "ssh", "dropbear", "network", "wpa_supplicant"]
    want_files = ["passwd", "rc.local", "inittab", "hostname", "hosts", "wpa_supplicant.conf"]

    dir_inos = {d: etc_entries[d][0] for d in want_dirs if d in etc_entries}
    file_inos = {f: etc_entries[f][0] for f in want_files if f in etc_entries}
    print("Found in /etc dirs:", list(dir_inos.keys()), flush=True)
    print("Found in /etc files:", list(file_inos.keys()), flush=True)

    all_inos = list(dir_inos.values()) + list(file_inos.values())
    metas = fs.read_inodes(all_inos)
    contents = fs.read_files(metas)

    for f, ino in file_inos.items():
        if ino in contents:
            (out_dir / f).write_bytes(contents[ino])
            print(f"\n=== /etc/{f} ({len(contents[ino])} bytes) ===", flush=True)
            print(contents[ino].decode("utf-8", "replace")[:2000], flush=True)

    for d, ino in dir_inos.items():
        if ino in contents:
            entries = sorted(n for n, _, _ in fs.parse_dir(contents[ino]) if n not in (".", ".."))
            print(f"\n=== /etc/{d} ({len(entries)} entries) ===", flush=True)
            print("  " + ", ".join(entries), flush=True)
            (out_dir / f"dir_{d}.txt").write_text("\n".join(entries) + "\n", encoding="utf-8")

    print("\nDONE!", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
