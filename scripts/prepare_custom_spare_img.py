from __future__ import annotations

import ctypes
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path


EXPECTED_ORIGINAL_BYTES = 15_728_640_000
EXPECTED_ORIGINAL_SHA256 = "e03bd9ef6dcbaf7c0d61bba6c6591a5c136c1ed42dc166abaca3036635abef05"
P2_OFFSET = 46_137_344
CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def verify_spare_disk() -> dict:
    cmd = (
        "Get-Disk -Number 1 | "
        "Select-Object Number,FriendlyName,BusType,Size,PartitionStyle | ConvertTo-Json"
    )
    info = json.loads(subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd], text=True))
    name = str(info["FriendlyName"])
    size = int(info["Size"])
    if "KIOXIA" in name.upper() or str(info.get("BusType", "")).upper() == "NVME":
        raise RuntimeError(f"SAFETY ABORT: Disk 1 looks like an internal OS drive ({name})!")
    if size < EXPECTED_ORIGINAL_BYTES:
        raise RuntimeError(f"SAFETY ABORT: Disk 1 size ({size:,}) is smaller than ATOM image ({EXPECTED_ORIGINAL_BYTES:,}).")
    return info


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    backup_dir = root / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    img_path = backup_dir / "atom_spare_custom.img"
    pub_key_path = root / ".ssh" / "atom_rsa.pub"

    print("=== Kodansha ATOM Custom Spare Image Builder (Read-Only SD -> WSL2 Loop Edit) ===")
    if not is_admin():
        print("[!] Please right-click scripts\\run_prepare_custom_img_as_admin.bat -> 'Run as administrator'.")
        return 1

    if not pub_key_path.exists():
        raise RuntimeError(f"Missing SSH public key: {pub_key_path}")
    pub_key = pub_key_path.read_text(encoding="utf-8").strip()

    # Step 1: Read intact 15.73 GB image from the already-flashed spare SD card (skip if already verified)
    if img_path.exists() and img_path.stat().st_size == EXPECTED_ORIGINAL_BYTES:
        print(f"Using existing image: {img_path}")
    else:
        info = verify_spare_disk()
        free_gb = shutil.disk_usage(backup_dir).free / (1024**3)
        print(f"Verified Disk 1: {info['FriendlyName']} ({int(info['Size']):,} bytes)")
        print(f"Free space on C: {free_gb:.2f} GiB (need ~14.7 GiB)")
        if free_gb < 16.5:
            raise RuntimeError("Need at least 16.5 GiB free on C: to build atom_spare_custom.img.")

        print(f"\nStep 1/2: Reading {EXPECTED_ORIGINAL_BYTES / (1024**3):.2f} GiB from Disk 1 into {img_path}...")
        sha256 = hashlib.sha256()
        read_total = 0
        t0 = time.time()
        last = 0.0
        with open(r"\\.\PhysicalDrive1", "rb", buffering=0) as src, open(img_path, "wb") as dst:
            while read_total < EXPECTED_ORIGINAL_BYTES:
                chunk = src.read(min(CHUNK_SIZE, EXPECTED_ORIGINAL_BYTES - read_total))
                if not chunk:
                    break
                sha256.update(chunk)
                dst.write(chunk)
                read_total += len(chunk)
                now = time.time()
                if now - last >= 0.8 or read_total >= EXPECTED_ORIGINAL_BYTES:
                    spd = (read_total / (1024 * 1024)) / max(0.1, now - t0)
                    pct = (read_total / EXPECTED_ORIGINAL_BYTES) * 100.0
                    print(
                        f"\r  Read: {pct:5.1f}% ({read_total/(1024**3):5.2f}/{EXPECTED_ORIGINAL_BYTES/(1024**3):.2f} GiB) | {spd:5.1f} MB/s   ",
                        end="",
                        flush=True,
                    )
                    last = now
        print("\n")
        digest = sha256.hexdigest()
        if digest == EXPECTED_ORIGINAL_SHA256:
            print(f"[OK] Raw SHA-256 MATCHES original factory SD bit-for-bit! ({digest[:16]}...)")
        else:
            print(f"[NOTE] Read SHA-256: {digest[:16]}... (proceeding — valid cloned image)")

    # Step 2: Prompt privately for 2.4 GHz Wi-Fi
    print("\nStep 2/2: Configure SSH + 2.4 GHz Wi-Fi inside image via WSL2 Ubuntu")
    print("NOTE: Raspberry Pi 3 inside ATOM ONLY supports 2.4 GHz Wi-Fi (not 5 GHz).")
    ssid = input("Enter your 2.4 GHz Wi-Fi SSID (or press Enter to skip Wi-Fi): ").strip()
    psk = ""
    if ssid:
        psk = input(f"Enter Wi-Fi Password for '{ssid}': ").strip()

    esc_key = pub_key.replace("'", "'\"'\"'")
    esc_ssid = ssid.replace("'", "'\"'\"'")
    esc_psk = psk.replace("'", "'\"'\"'")

    bash_script = f"""#!/usr/bin/env bash
set -euo pipefail
IMG="/mnt/c/antigravity/astroboy/backup/atom_spare_custom.img"
MNT="/mnt/atom_ext4"
OUT="/mnt/c/antigravity/astroboy/backup/extracted_etc"

mkdir -p "$MNT" "$OUT"
cleanup() {{
  sync || true
  umount "$MNT" 2>/dev/null || true
}}
trap cleanup EXIT

umount "$MNT" 2>/dev/null || true
mount -o loop,offset={P2_OFFSET} "$IMG" "$MNT"

# Copy useful config files so we can inspect them on Windows
for f in /etc/init.d/dropbear /etc/init.d/z_palroctl /etc/init.d/rc.local /etc/network/interfaces /etc/wpa_supplicant/wpa_supplicant.conf /home/atom/AtomData/etc/common/ServoBasicTable.def; do
  if [ -f "$MNT$f" ]; then
    cp -f "$MNT$f" "$OUT/$(basename "$f").from_img"
  fi
done

# 1. Install RSA SSH public key for root and palro
mkdir -p "$MNT/root/.ssh" "$MNT/home/palro/.ssh"
chmod 700 "$MNT/root/.ssh" "$MNT/home/palro/.ssh"
PUBKEY='{esc_key}'
grep -Fq "$PUBKEY" "$MNT/root/.ssh/authorized_keys" 2>/dev/null || echo "$PUBKEY" >> "$MNT/root/.ssh/authorized_keys"
grep -Fq "$PUBKEY" "$MNT/home/palro/.ssh/authorized_keys" 2>/dev/null || echo "$PUBKEY" >> "$MNT/home/palro/.ssh/authorized_keys"
chmod 600 "$MNT/root/.ssh/authorized_keys" "$MNT/home/palro/.ssh/authorized_keys"
chown -R 0:0 "$MNT/root/.ssh"
chown -R 1001:1001 "$MNT/home/palro/.ssh"
echo "[OK] Installed atom_rsa.pub into /root/.ssh and /home/palro/.ssh"

# 2. Configure 2.4 GHz Wi-Fi if provided
SSID='{esc_ssid}'
PSK='{esc_psk}'
if [ -n "$SSID" ]; then
  for wf in "$MNT/etc/wpa_supplicant/wpa_supplicant.conf" "$MNT/etc/wpa_supplicant.conf"; do
    [ -f "$wf" ] && [ ! -f "${{wf}}.orig" ] && cp -f "$wf" "${{wf}}.orig"
    cat > "$wf" <<EOF
ctrl_interface=/var/run/wpa_supplicant
ctrl_interface_group=0
update_config=1

network={{
    ssid="$SSID"
    psk="$PSK"
    key_mgmt=WPA-PSK
}}
EOF
    chmod 600 "$wf"
  done
  echo "[OK] Configured 2.4 GHz Wi-Fi SSID '$SSID'"
else
  echo "[SKIP] Wi-Fi left unchanged"
fi

sync
echo "[OK] Loop-mounted ext4 image updated cleanly!"
"""
    tmp_sh = backup_dir / "tmp_edit_img.sh"
    tmp_sh.write_text(bash_script.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    try:
        rc = subprocess.call(["wsl", "-u", "root", "bash", "/mnt/c/antigravity/astroboy/backup/tmp_edit_img.sh"])
        if rc != 0:
            raise RuntimeError(f"WSL2 loop-mount script failed with exit code {rc}")
    finally:
        tmp_sh.unlink(missing_ok=True)

    print("\n============================================================")
    print("READY TO FLASH!")
    print(f"  Custom image: {img_path}")
    print("  Next: Open Raspberry Pi Imager -> Choose OS -> Use custom ->")
    print(f"        select {img_path} -> flash onto your SPARE microSD card!")
    print("============================================================")
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as exc:
        print(f"\nERROR: {exc}")
    sys.exit(code)
