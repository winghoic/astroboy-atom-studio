#!/usr/bin/env python3
"""Exit ST7789V 8-color Idle Mode (IDMON 0x39) on ATOM's chest LCD (/dev/fb1).

Kodansha's factory fb_st7789v kernel module initializes the SPI ST7789V panel
without sending SWRESET (0x01) or IDMOFF (0x38), leaving the panel stuck in
8-color Idle Mode (1-bit per R/G/B channel, hard cutoff at 128).

This script briefly pauses Xorg so fbtft's SPI0 bus is idle, sends:
  - 0x38 (IDMOFF: Idle Mode OFF -> full 65,536-color 16-bit RGB565)
  - 0x13 (NORON:  Normal Display Mode ON)
  - 0x29 (DISPON: Display ON)
restores original SPI0 registers & GPIO lines, resumes Xorg, and refreshes /dev/fb1.
"""
import mmap
import os
import struct
import subprocess
import time

BCM2837_GPIO_BASE = 0x3F200000
BCM2837_SPI0_BASE = 0x3F204000
PIN_CE0 = 8
PIN_DC = 25


def fix_st7789v_color_mode():
    if not os.path.exists("/dev/fb1") or not os.path.exists("/dev/mem"):
        return False

    ok = False
    xorg_stopped = False
    fd = None
    gmap = None
    smap = None
    orig_cs = None
    orig_clk = None

    try:
        # Pause Xorg briefly so fbtft deferred-IO SPI transfers finish cleanly
        if subprocess.call(["killall", "-STOP", "Xorg"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL) == 0:
            xorg_stopped = True
            time.sleep(0.18)

        fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        gmap = mmap.mmap(fd, 4096, mmap.MAP_SHARED,
                         mmap.PROT_READ | mmap.PROT_WRITE,
                         offset=BCM2837_GPIO_BASE)
        smap = mmap.mmap(fd, 4096, mmap.MAP_SHARED,
                         mmap.PROT_READ | mmap.PROT_WRITE,
                         offset=BCM2837_SPI0_BASE)

        def gpio_set(pin):
            struct.pack_into("<I", gmap, 0x1C, 1 << pin)

        def gpio_clr(pin):
            struct.pack_into("<I", gmap, 0x28, 1 << pin)

        def spi_r(off):
            return struct.unpack_from("<I", smap, off)[0]

        def spi_w(off, val):
            struct.pack_into("<I", smap, off, val)

        orig_cs = spi_r(0x00)
        orig_clk = spi_r(0x08)

        # Wait briefly if SPI0 TA (bit 7) happens to be active
        t0 = time.time()
        while (spi_r(0x00) & 0x80) and (time.time() - t0 < 0.25):
            time.sleep(0.005)

        def spi_xfer(tx_bytes):
            spi_w(0x08, 64)          # ~4 MHz safe command clock
            spi_w(0x00, 0x000000B0)  # CLEAR TX/RX FIFOs + TA=1 (SPI Mode 0)
            for b in tx_bytes:
                while not (spi_r(0x00) & (1 << 18)):  # TXD
                    pass
                spi_w(0x04, b)
                while not (spi_r(0x00) & (1 << 17)):  # RXD
                    pass
                _ = spi_r(0x04)
            while not (spi_r(0x00) & (1 << 16)):      # DONE
                pass
            spi_w(0x00, orig_cs & ~0x80)              # TA=0

        def send_cmd(cmd):
            gpio_clr(PIN_CE0)
            gpio_clr(PIN_DC)
            spi_xfer([cmd])
            gpio_set(PIN_CE0)
            gpio_set(PIN_DC)

        # Wake panel if asleep, exit 8-color Idle Mode, and enforce normal full-color display
        send_cmd(0x11)  # SLPOUT
        time.sleep(0.02)
        send_cmd(0x38)  # IDMOFF
        send_cmd(0x13)  # NORON
        send_cmd(0x29)  # DISPON
        ok = True
    finally:
        if smap is not None:
            if orig_clk is not None:
                struct.pack_into("<I", smap, 0x08, orig_clk)
            if orig_cs is not None:
                struct.pack_into("<I", smap, 0x00, orig_cs)
            smap.close()
        if gmap is not None:
            struct.pack_into("<I", gmap, 0x1C, (1 << PIN_CE0) | (1 << PIN_DC))
            gmap.close()
        if fd is not None:
            os.close(fd)
        if xorg_stopped:
            subprocess.call(["killall", "-CONT", "Xorg"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)

    # Trigger one clean fb1 redraw so panel immediately renders full 65K color
    try:
        with open("/dev/fb1", "rb") as f:
            frame = f.read(153600)
        if len(frame) == 153600:
            with open("/dev/fb1", "wb") as f:
                f.write(frame)
    except Exception:
        pass
    return ok


if __name__ == "__main__":
    ok = fix_st7789v_color_mode()
    print("ST7789V IDMOFF applied:", ok)
