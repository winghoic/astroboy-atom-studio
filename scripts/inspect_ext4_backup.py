from __future__ import annotations

import gzip
import os
import struct
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple


P2_OFFSET = 46_137_344  # Partition 2 start offset in atom_original_sd.img.gz
BLOCK_SIZE = 4096
BPG = 32768
IPG = 8160
INODE_SIZE = 256
DESC_SIZE = 32
NUM_GROUPS = 114  # ceil(3716096 / 32768)


class StreamingExt4:
    """Read-only, zero-decompression-disk-space ext3/ext4 reader over a .img.gz backup."""

    def __init__(self, gz_path: Path) -> None:
        self.gz_path = gz_path
        self._block_cache: Dict[int, bytes] = {}
        self._inode_table_blocks: List[int] = []
        self._load_group_descriptors()

    def _load_group_descriptors(self) -> None:
        blocks = self.read_blocks([1])
        gdt = blocks[1]
        self._inode_table_blocks = []
        for g in range(NUM_GROUPS):
            _, _, inode_table = struct.unpack_from("<3I", gdt, g * DESC_SIZE)
            self._inode_table_blocks.append(inode_table)

    def read_blocks(self, block_nums: Iterable[int]) -> Dict[int, bytes]:
        needed = sorted({b for b in block_nums if b > 0 and b not in self._block_cache})
        if not needed:
            return {b: self._block_cache[b] for b in block_nums if b in self._block_cache}

        with gzip.open(self.gz_path, "rb") as f:
            pos = 0
            for b in needed:
                target = P2_OFFSET + b * BLOCK_SIZE
                delta = target - pos
                if delta > 0:
                    # Fast forward skip in chunks
                    while delta > 0:
                        step = min(delta, 4 * 1024 * 1024)
                        skipped = f.read(step)
                        if not skipped:
                            break
                        delta -= len(skipped)
                        pos += len(skipped)
                data = f.read(BLOCK_SIZE)
                pos += len(data)
                if len(data) == BLOCK_SIZE:
                    self._block_cache[b] = data

        return {b: self._block_cache[b] for b in block_nums if b in self._block_cache}

    def _inode_location(self, ino: int) -> Tuple[int, int]:
        idx = ino - 1
        grp = idx // IPG
        local = idx % IPG
        byte_off = local * INODE_SIZE
        blk = self._inode_table_blocks[grp] + (byte_off // BLOCK_SIZE)
        off_in_blk = byte_off % BLOCK_SIZE
        return blk, off_in_blk

    def read_inodes(self, inos: Iterable[int]) -> Dict[int, dict]:
        locs = {ino: self._inode_location(ino) for ino in set(inos) if ino > 0}
        self.read_blocks(blk for blk, _ in locs.values())
        result: Dict[int, dict] = {}
        for ino, (blk, off) in locs.items():
            raw = self._block_cache[blk][off : off + INODE_SIZE]
            mode, uid, size_lo = struct.unpack_from("<HHI", raw, 0)
            size_hi, = struct.unpack_from("<I", raw, 108)
            flags, = struct.unpack_from("<I", raw, 32)
            # 12 direct + 1 indirect + 1 double indirect + 1 triple indirect
            ptrs = struct.unpack_from("<15I", raw, 40)
            is_reg = (mode & 0xF000) == 0x8000
            size = size_lo | ((size_hi << 32) if is_reg else 0)
            result[ino] = {
                "ino": ino,
                "mode": mode,
                "type": mode & 0xF000,
                "size": size,
                "flags": flags,
                "ptrs": ptrs,
                "raw_block_field": raw[40:100],
            }
        return result

    def resolve_data_blocks(self, inodes: Dict[int, dict]) -> Dict[int, List[int]]:
        """Resolves direct, single-indirect, and double-indirect blocks in minimal sweeps."""
        # Collect single-indirect and double-indirect index blocks first
        ind_blocks: Set[int] = set()
        dind_blocks: Set[int] = set()
        for meta in inodes.values():
            if meta["flags"] & 0x80000:  # EXT4_EXTENTS_FL
                continue
            ptrs = meta["ptrs"]
            if ptrs[12]:
                ind_blocks.add(ptrs[12])
            if ptrs[13]:
                dind_blocks.add(ptrs[13])
        if ind_blocks or dind_blocks:
            self.read_blocks(ind_blocks | dind_blocks)

        # Second level for double-indirect
        dind_l2: Set[int] = set()
        for b in dind_blocks:
            raw = self._block_cache.get(b, b"")
            for x in struct.unpack_from(f"<{len(raw)//4}I", raw, 0):
                if x:
                    dind_l2.add(x)
        if dind_l2:
            self.read_blocks(dind_l2)

        out: Dict[int, List[int]] = {}
        for ino, meta in inodes.items():
            n_blocks = (meta["size"] + BLOCK_SIZE - 1) // BLOCK_SIZE
            if n_blocks == 0:
                out[ino] = []
                continue
            if meta["flags"] & 0x80000:
                # Extent tree leaf (depth 0)
                eh_magic, eh_entries, eh_max, eh_depth = struct.unpack_from("<4H", meta["raw_block_field"], 0)
                blks: List[int] = []
                if eh_magic == 0xF30A and eh_depth == 0:
                    for e in range(eh_entries):
                        ee_block, ee_len, ee_start_hi, ee_start_lo = struct.unpack_from(
                            "<IHHI", meta["raw_block_field"], 12 + e * 12
                        )
                        start = ee_start_lo | (ee_start_hi << 32)
                        length = ee_len & 0x7FFF
                        blks.extend(range(start, start + length))
                out[ino] = blks[:n_blocks]
                continue

            ptrs = meta["ptrs"]
            blks = [p for p in ptrs[:12]]
            if len(blks) < n_blocks and ptrs[12]:
                raw = self._block_cache.get(ptrs[12], b"")
                blks.extend(struct.unpack_from(f"<{len(raw)//4}I", raw, 0))
            if len(blks) < n_blocks and ptrs[13]:
                raw1 = self._block_cache.get(ptrs[13], b"")
                for l2_blk in struct.unpack_from(f"<{len(raw1)//4}I", raw1, 0):
                    if len(blks) >= n_blocks:
                        break
                    if not l2_blk:
                        blks.extend([0] * (BLOCK_SIZE // 4))
                    else:
                        raw2 = self._block_cache.get(l2_blk, b"")
                        blks.extend(struct.unpack_from(f"<{len(raw2)//4}I", raw2, 0))
            out[ino] = blks[:n_blocks]
        return out

    def read_files(self, inodes: Dict[int, dict]) -> Dict[int, bytes]:
        blk_map = self.resolve_data_blocks(inodes)
        all_blks: Set[int] = set()
        for blks in blk_map.values():
            all_blks.update(b for b in blks if b > 0)
        self.read_blocks(all_blks)
        result: Dict[int, bytes] = {}
        for ino, meta in inodes.items():
            # Fast symlink stored inline
            if meta["type"] == 0xA000 and meta["size"] < 60:
                result[ino] = meta["raw_block_field"][: meta["size"]]
                continue
            buf = bytearray()
            for b in blk_map[ino]:
                if b == 0:
                    buf.extend(b"\x00" * BLOCK_SIZE)
                else:
                    buf.extend(self._block_cache.get(b, b"\x00" * BLOCK_SIZE))
            result[ino] = bytes(buf[: meta["size"]])
        return result

    def parse_dir(self, data: bytes) -> List[Tuple[str, int, int]]:
        entries: List[Tuple[str, int, int]] = []
        off = 0
        n = len(data)
        while off + 8 <= n:
            ino, rec_len, name_len, file_type = struct.unpack_from("<IHBB", data, off)
            if rec_len == 0:
                break
            if ino != 0 and name_len > 0:
                name = data[off + 8 : off + 8 + name_len].decode("utf-8", "replace")
                entries.append((name, ino, file_type))
            off += rec_len
        return entries

    def list_paths(self, paths: List[str]) -> Dict[str, List[Tuple[str, int, int]]]:
        """Resolve multiple absolute paths in level-by-level sweeps."""
        # Start at root inode 2
        resolved: Dict[str, int] = {"/": 2}
        dir_cache: Dict[int, List[Tuple[str, int, int]]] = {}

        max_depth = max(len([p for p in path.strip("/").split("/") if p]) for path in paths)
        for depth in range(max_depth + 1):
            # Gather all parent dirs we need to read at this depth
            dirs_to_read: Set[int] = set()
            for path in paths:
                parts = [p for p in path.strip("/").split("/") if p]
                prefix = "/" + "/".join(parts[:depth]) if depth > 0 else "/"
                if prefix in resolved and resolved[prefix] not in dir_cache:
                    dirs_to_read.add(resolved[prefix])
            if not dirs_to_read:
                continue
            inodes = self.read_inodes(dirs_to_read)
            dir_inodes = {i: m for i, m in inodes.items() if m["type"] == 0x4000}
            contents = self.read_files(dir_inodes)
            for ino, raw in contents.items():
                dir_cache[ino] = self.parse_dir(raw)

            # Resolve next level children
            for path in paths:
                parts = [p for p in path.strip("/").split("/") if p]
                if depth < len(parts):
                    parent = "/" + "/".join(parts[:depth]) if depth > 0 else "/"
                    parent_ino = resolved.get(parent)
                    if parent_ino and parent_ino in dir_cache:
                        for name, child_ino, _ft in dir_cache[parent_ino]:
                            if name == parts[depth]:
                                child_path = "/" + "/".join(parts[: depth + 1])
                                resolved[child_path] = child_ino
                                break

        out: Dict[str, List[Tuple[str, int, int]]] = {}
        for path in paths:
            norm = "/" + "/".join([p for p in path.strip("/").split("/") if p])
            ino = resolved.get(norm)
            if ino and ino in dir_cache:
                out[norm] = dir_cache[ino]
            else:
                out[norm] = []
        return out


if __name__ == "__main__":
    gz = Path(r"c:\antigravity\astroboy\backup\atom_original_sd.img.gz")
    fs = StreamingExt4(gz)
    targets = sys.argv[1:] or ["/", "/home", "/home/palro", "/home/share", "/home/share/palro", "/etc/init.d"]
    res = fs.list_paths(targets)
    for path, entries in res.items():
        print(f"\n=== {path} ({len(entries)} entries) ===")
        for name, ino, ft in sorted(entries):
            if name in (".", ".."):
                continue
            tag = {1: "FILE", 2: "DIR ", 7: "LINK"}.get(ft, f"T{ft}  ")
            print(f"  [{tag}] {name} (ino={ino})")
