from __future__ import annotations

import struct
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from robot.servo_interface import JointCatalog, ServoDriver


class VaioSerialDriver(ServoDriver):
    """
    Hardware driver for Kodansha ATOM's VAIO mainboard discovered from the factory SD backup:

    1. STM32 MCU (/dev/ttyAMA0 @ 115200, controlled via /home/palro/STM32Tool):
       - `-61` : Servo Power ON
       - `-62` : Servo Power OFF (hardware Emergency Stop!)
       - `-12` / `-13` : Speaker ON / OFF
       - `-6` / `-bat_stat` / `-is_ac` : Battery & AC telemetry
       - `-53` FanControl, `-56` LedControl, `-51` TouchSensor

    2. XMOS USB Servo/Motion Controller (libusb + /home/share/palro/bin/tools/xmosStub_SettingMFA):
       - 18 servos numbered IDs 2..19 (Head: 2-3, Arms: 4-6 & 7-9, Legs: 10-19)
       - Motion keyframe records encode target angles as signed int16 LE in 0.1 deg units.

    Safety: Until `protocol_configured=True` (after cloning backup onto a spare SD card and
    verifying XMOS USB / xmosStub_SettingMFA live over SSH), `connect()` refuses to transmit
    servo motion packets.
    """

    def __init__(
        self,
        catalog: JointCatalog,
        port: str = "/dev/ttyAMA0",
        baudrate: int = 115200,
        stm32_tool_path: str = "/home/palro/STM32Tool",
        protocol_configured: bool = False,
    ) -> None:
        super().__init__(catalog)
        self.port = port
        self.baudrate = baudrate
        self.stm32_tool_path = Path(stm32_tool_path)
        self.protocol_configured = protocol_configured
        self._connected = False
        self._last_pose: Dict[str, float] = catalog.seated_pose()

    @property
    def driver_name(self) -> str:
        return "vaio"

    @property
    def supports_readback(self) -> bool:
        return False

    def _run_stm32(self, flag: str) -> Optional[str]:
        if not self.stm32_tool_path.exists():
            return None
        res = subprocess.run(
            [str(self.stm32_tool_path), flag],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return (res.stdout or "").strip()

    @staticmethod
    def encode_xmos_servo_record(
        servo_id: int,
        angle_deg: float,
        cw_margin: int = 2,
        ccw_margin: int = 2,
        cw_slope: int = 0x32,
        ccw_slope: int = 0x32,
        punch: int = 600,
        torque_pct: int = 80,
    ) -> bytes:
        """
        Encodes an 11-byte ATOM/XMOS keyframe servo record matching factory writeMotion.log:
        <B (servo_id) <h (angle * 10) <BBBB (margin/slope) <HH (punch, torque_pct).
        """
        tenths = max(-3000, min(3000, int(round(angle_deg * 10.0))))
        return struct.pack(
            "<BhBBBBHH",
            servo_id & 0xFF,
            tenths,
            cw_margin & 0xFF,
            ccw_margin & 0xFF,
            cw_slope & 0xFF,
            ccw_slope & 0xFF,
            punch & 0xFFFF,
            torque_pct & 0xFFFF,
        )

    def connect(self) -> None:
        if not self.protocol_configured:
            raise RuntimeError(
                "VaioSerialDriver is awaiting live XMOS USB/SSH calibration on your spare SD card. "
                "Keep ATOM_DRIVER=mock on Windows, or flash backup/atom_original_sd.img.gz to a spare SD card first."
            )
        self._run_stm32("-61")  # Servo Power ON
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def set_pose(self, joints: Dict[str, float]) -> None:
        if not self._connected:
            raise RuntimeError("VaioSerialDriver is not connected.")
        records: List[bytes] = []
        for name, deg in joints.items():
            spec = self.catalog.by_name.get(name)
            if spec:
                records.append(self.encode_xmos_servo_record(spec.servo_id, deg + spec.zero_offset))
                self._last_pose[name] = deg
        # Hook: transmit `records` via XMOS USB bridge once verified over SSH on spare SD card
        raise NotImplementedError(
            f"Prepared {len(records)} XMOS servo records; wire live XMOS USB transport on spare SD card."
        )

    def get_pose(self) -> Dict[str, float]:
        return dict(self._last_pose)

    def set_torque(self, enabled: bool, joint_names: Optional[List[str]] = None) -> None:
        if not self.protocol_configured:
            return
        self._run_stm32("-61" if enabled else "-62")

    def emergency_stop(self) -> None:
        # Hardware E-Stop cuts servo power relay on STM32 mainboard immediately
        self._run_stm32("-62")
        self._connected = False

    def status(self) -> Dict[str, object]:
        return {
            "driver": self.driver_name,
            "port": self.port,
            "baudrate": self.baudrate,
            "stm32_tool": str(self.stm32_tool_path),
            "connected": self._connected,
            "protocol_configured": self.protocol_configured,
            "supports_readback": self.supports_readback,
        }
