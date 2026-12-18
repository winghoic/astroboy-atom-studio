from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Optional

from robot.models import JointSpec


class JointCatalog:
    """Loads and indexes ATOM's 18 servo specifications from config/joints.json."""

    def __init__(self, joints: List[JointSpec]) -> None:
        self.joints: List[JointSpec] = joints
        self.by_name: Dict[str, JointSpec] = {j.name: j for j in joints}
        self.upper_names: List[str] = [j.name for j in joints if j.region == "upper"]
        self.lower_names: List[str] = [j.name for j in joints if j.region == "lower"]

    @classmethod
    def from_file(cls, path: Path) -> "JointCatalog":
        raw = json.loads(path.read_text(encoding="utf-8"))
        joints = [JointSpec(**item) for item in raw["joints"]]
        return cls(joints)

    def seated_pose(self) -> Dict[str, float]:
        return {j.name: j.seated_deg for j in self.joints}

    def neutral_pose(self) -> Dict[str, float]:
        return {j.name: j.neutral_deg for j in self.joints}


class ServoDriver(ABC):
    """Hardware abstraction interface for Mock simulator and real VAIO UART board."""

    def __init__(self, catalog: JointCatalog) -> None:
        self.catalog = catalog

    @property
    @abstractmethod
    def driver_name(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def supports_readback(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def connect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def disconnect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def set_pose(self, joints: Dict[str, float]) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_pose(self) -> Dict[str, float]:
        raise NotImplementedError

    @abstractmethod
    def set_torque(self, enabled: bool, joint_names: Optional[List[str]] = None) -> None:
        raise NotImplementedError

    @abstractmethod
    def emergency_stop(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def status(self) -> Dict[str, object]:
        raise NotImplementedError
