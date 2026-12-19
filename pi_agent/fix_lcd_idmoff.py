#!/usr/bin/env python3
"""Full ST7789V LCD Cold-Boot Init & 16-bit Full-Color Fix for ATOM (/dev/fb1).

Why this is needed on Kodansha ATOM:
1. The kernel loads fb_st7789v at t~4.4s while LCD panel power (STM32Tool -55 1 + GPIO22)
   is only enabled later in rc.local, so on cold boot the ST7789V panel can wake up
   completely uninitialized (dark backlit screen even though /dev/fb1 has pixels!).
2. Even when initialized, Kodansha's fb_st7789v never sends IDMOFF (0x38), which can
   leave the panel stuck in 8-color Idle Mode.

This script briefly pauses Xorg so fbtft's SPI0 bus is idle, sends the exact Kodansha
fb_st7789v.ko register initialization sequence PLUS IDMOFF (0x38) + NORON (0x13) + DISPON (0x29),
restores SPI0 registers & GPIO lines, resumes Xorg, and triggers a clean /dev/fb1 redraw.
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


def _dt_has_bgr():
    return os.path.exists("/proc/device-tree/soc/spi@7e204000/ksy_lcd1@0/bgr")


def fix_st7789v_color_mode():
    if not os.path.exists("/dev/fb1") or not os.path.exists("/dev/mem"):
        return False

    # Ensure LCD power/backlight is enabled before SPI init
    try:
        subprocess.call(["/usr/local/bin/gpio", "-g", "mode", "22", "out"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.call(["/usr/local/bin/gpio", "-g", "write", "22", "1"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    try:
        with open("/sys/class/gpio/gpio22/value", "w") as f:
            f.write("1\n")
    except Exception:
        pass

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
            time.sleep(0.20)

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

        def send_cmd(cmd, data=()):
            gpio_clr(PIN_CE0)
            gpio_clr(PIN_DC)
            spi_xfer([cmd])
            if data:
                gpio_set(PIN_DC)
                spi_xfer(list(data))
            gpio_set(PIN_CE0)
            gpio_set(PIN_DC)

        # Exact Kodansha fb_st7789v.ko init_display() + set_var(rotate=90) sequence
        send_cmd(0x11)                                  # SLPOUT
        time.sleep(0.13)
        send_cmd(0x3A, [0x05])                          # COLMOD: 16-bit RGB565
        send_cmd(0xB2, [0x08, 0x08, 0x00, 0x22, 0x22])  # PORCTRL
        send_cmd(0xB7, [0x35])                          # GCTRL
        send_cmd(0xC2, [0x01, 0xFF])                    # VDVVRHEN
        send_cmd(0xC3, [0x0B])                          # VRHS
        send_cmd(0xC4, [0x20])                          # VDVS
        send_cmd(0xBB, [0x20])                          # VCOMS
        send_cmd(0xC5, [0x20])                          # VCMOFSET
        send_cmd(0xD0, [0xA4, 0xA1])                    # PWCTRL1 (internal panel power!)
        send_cmd(0x21)                                  # INVON
        madctl = 0x60 | (0x08 if _dt_has_bgr() else 0x00)
        send_cmd(0x36, [madctl])                        # MADCTL (rotate=90)
        send_cmd(0x2A, [0x00, 0x00, 0x01, 0x3F])        # CASET: 0..319
        send_cmd(0x2B, [0x00, 0x00, 0x00, 0xEF])        # RASET: 0..239

        # Exit 8-color Idle Mode and enforce normal full-color display
        send_cmd(0x38)                                  # IDMOFF
        send_cmd(0x13)                                  # NORON
        send_cmd(0x29)                                  # DISPON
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
    print("ST7789V full init + IDMOFF applied:", ok, "bgr=", _dt_has_bgr())
