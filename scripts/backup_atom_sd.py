from __future__ import annotations

import ctypes
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


EXPECTED_DISK_NUM = 1
EXPECTED_SIZE_MIN = 14_000_000_000  # ~14 GB
EXPECTED_SIZE_MAX = 17_000_000_000  # ~17 GB (16 GB SD card)
CHUNK_SIZE = 4 * 1024 * 1024        # 4 MiB
MIN_FREE_BYTES = int(1.2 * 1024**3) # Stop safely if C: drops under 1.2 GiB


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def verify_target_disk(disk_num: int) -> dict:
    cmd = (
        f"Get-Disk -Number {disk_num} | "
        "Select-Object Number,FriendlyName,BusType,Size,PartitionStyle | ConvertTo-Json"
    )
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", cmd],
        text=True,
    )
    info = json.loads(out)
    size = int(info["Size"])
    name = str(info["FriendlyName"])
    if "KIOXIA" in name.upper() or "NVME" in str(info.get("BusType", "")).upper():
        raise RuntimeError(f"SAFETY ABORT: Disk {disk_num} looks like the internal OS drive ({name})!")
    if not (EXPECTED_SIZE_MIN <= size <= EXPECTED_SIZE_MAX):
        raise RuntimeError(
            f"SAFETY ABORT: Disk {disk_num} ({name}) size is {size:,} bytes, "
            f"not a ~16 GB ATOM microSD card."
        )
    return info


def main() -> int:
    project_root = Path(__file__).resolve().parent.parent
    backup_dir = project_root / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    out_gz = backup_dir / "atom_original_sd.img.gz"
    out_sha = backup_dir / "atom_original_sd.img.sha256"
    out_manifest = backup_dir / "backup_manifest.json"

    print("=== Kodansha ATOM Original microSD Read-Only Backup ===")
    if not is_admin():
        print("\n[!] Administrator permission is required by Windows to read \\\\.\\PhysicalDrive1.")
        print("    Please right-click scripts\\run_backup_as_admin.bat -> 'Run as administrator'.\n")
        return 1

    info = verify_target_disk(EXPECTED_DISK_NUM)
    total_bytes = int(info["Size"])
    print(f"Verified target: Disk {info['Number']} — {info['FriendlyName']}")
    print(f"Raw SD size:     {total_bytes / (1024**3):.2f} GiB ({total_bytes:,} bytes)")

    free_before = shutil.disk_usage(backup_dir).free
    print(f"Free space on C: {free_before / (1024**3):.2f} GiB")
    print(f"Output file:     {out_gz} (fast gzip compressed, 100% read-only on SD)\n")

    if out_gz.exists():
        print(f"[!] Existing backup found at {out_gz}. Overwriting in 3 seconds (Ctrl+C to cancel)...")
        time.sleep(3)

    device_path = rf"\\.\PhysicalDrive{EXPECTED_DISK_NUM}"
    sha256 = hashlib.sha256()
    bytes_read = 0
    started = time.time()
    last_print = 0.0

    with open(device_path, "rb", buffering=0) as src, gzip.open(
        out_gz, "wb", compresslevel=1
    ) as dst:
        while bytes_read < total_bytes:
            to_read = min(CHUNK_SIZE, total_bytes - bytes_read)
            chunk = src.read(to_read)
            if not chunk:
                break
            sha256.update(chunk)
            dst.write(chunk)
            bytes_read += len(chunk)

            now = time.time()
            if now - last_print >= 1.0 or bytes_read >= total_bytes:
                elapsed = max(0.1, now - started)
                speed_mb = (bytes_read / (1024 * 1024)) / elapsed
                pct = (bytes_read / total_bytes) * 100.0
                comp_mb = out_gz.stat().st_size / (1024 * 1024)
                free_now = shutil.disk_usage(backup_dir).free
                print(
                    f"\r  Progress: {pct:5.1f}% | Read: {bytes_read/(1024**3):5.2f}/{total_bytes/(1024**3):.2f} GiB "
                    f"| Compressed: {comp_mb:6.0f} MiB | Speed: {speed_mb:4.1f} MB/s | Free C: {free_now/(1024**3):.2f} GiB   ",
                    end="",
                    flush=True,
                )
                last_print = now
                if free_now < MIN_FREE_BYTES:
                    print("\n\n[!] SAFETY ABORT: Free space on C: dropped below 1.2 GiB!")
                    print("    Please free up space on C: or plug in an external USB drive.")
                    return 2

    print("\n")
    digest = sha256.hexdigest()
    comp_bytes = out_gz.stat().st_size
    elapsed_total = time.time() - started

    out_sha.write_text(f"{digest}  atom_original_sd.img\n", encoding="utf-8")
    manifest = {
        "disk": info,
        "bytes_read": bytes_read,
        "expected_bytes": total_bytes,
        "complete": bytes_read == total_bytes,
        "compressed_bytes": comp_bytes,
        "compression_ratio": round(comp_bytes / max(1, bytes_read), 4),
        "raw_sha256": digest,
        "elapsed_seconds": round(elapsed_total, 1),
        "output_file": str(out_gz),
    }
    out_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if bytes_read != total_bytes:
        print(f"[!] WARNING: Read {bytes_read:,} bytes, expected {total_bytes:,} bytes.")
        return 3

    print("BACKUP COMPLETE!")
    print(f"  Compressed size: {comp_bytes / (1024**3):.2f} GiB (from {total_bytes / (1024**3):.2f} GiB raw)")
    print(f"  Raw SHA-256:     {digest}")
    print(f"  Saved to:        {out_gz}")
    print(f"  Time taken:      {elapsed_total:.1f} s")
    print("\nYou can now safely eject the original microSD card and keep it untouched!")
    return 0


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    except Exception as exc:
        print(f"\nERROR: {exc}")
    sys.exit(rc)
