from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inspect_ext4_backup import StreamingExt4


TARGETS = {
    # Key files from /home/palro
    "ServoBasicTable.def_bakaa": 359682,
    "STM32Tool": 359048,
    "DiagParam.ini": 359645,
    "Talk.sh": 359741,
    "Hyaku.sh": 359748,
    "test_helper_user.sh": 359665,
    "usb_camera_test.sh": 359673,
    "xwin_new.sh": 359640,
    "memo.txt": 359621,
    "env.dat": 359720,
    "set.dat": 359716,
    "writeMotion.log": 359615,
    "writeWalk.log": 359613,
    "walkConf": 359600,
    "PulseaudioVolCtrl": 359674,
    "user_inspection_1": 359625,
    "bashrc_palro": 359049,
    "asoundrc_palro": 359468,
    "profile_palro": 359465,
    # Symlinks & CSV from /home/share/palro
    "Resource.csv": 359593,
    "symlink_bin": 359594,
    "symlink_etc": 359786,
    "symlink_lib": 359595,
    "symlink_reset": 359596,
    # Root files
    "init_update_log.log": 2350,
    "root_serv": 484380,
    "root_status": 18,
}


def main() -> None:
    gz = Path(r"c:\antigravity\astroboy\backup\atom_original_sd.img.gz")
    out_dir = Path(r"c:\antigravity\astroboy\backup\extracted")
    out_dir.mkdir(parents=True, exist_ok=True)

    print("Loading group descriptors...", flush=True)
    fs = StreamingExt4(gz)

    print(f"Sweep 1: reading {len(TARGETS)} inodes...", flush=True)
    inodes = fs.read_inodes(TARGETS.values())
    for name, ino in TARGETS.items():
        m = inodes.get(ino)
        if m:
            print(f"  {name:28s} ino={ino} type=0x{m['type']:04x} size={m['size']}", flush=True)

    # Filter out huge files (> 5 MB) just in case
    small_inodes = {ino: m for ino, m in inodes.items() if m["size"] <= 5 * 1024 * 1024}
    print(f"Sweep 2: reading data blocks for {len(small_inodes)} files...", flush=True)
    contents = fs.read_files(small_inodes)

    for name, ino in TARGETS.items():
        if ino not in contents:
            continue
        data = contents[ino]
        dest = out_dir / name
        dest.write_bytes(data)
        print(f"  SAVED {dest.name} ({len(data)} bytes)", flush=True)

    print("EXTRACTION COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
