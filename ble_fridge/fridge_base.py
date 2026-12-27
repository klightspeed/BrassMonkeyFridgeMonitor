"""
Base classes and data structures for fridge communication over BLE.
"""

from __future__ import annotations

import logging
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

from bleak import BleakClient, BleakError
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice

logger = logging.getLogger(__name__)


class FridgeRunMode(int, Enum):
    """Fridge run mode"""

    # pylint: disable=invalid-name
    Max = 0
    Eco = 1


class FridgeBatterySaver(int, Enum):
    """Fridge low voltage cutout level"""

    # pylint: disable=invalid-name
    Low = 0
    Mid = 1
    High = 2


class FridgeTemperatureUnit(int, Enum):
    """Fridge temperature unit"""

    # pylint: disable=invalid-name
    Celsius = 0
    Fahrenheit = 1
    Farenheit = 1  # noqa: PIE796


@dataclass
class FridgeUnitData:
    """Data for a single fridge unit"""

    # pylint: disable=too-many-instance-attributes
    target_temperature: int | None
    current_temperature: int | None
    off: bool


@dataclass
class FridgeData:
    """Fridge data"""

    # pylint: disable=too-many-instance-attributes
    powered_on: bool
    run_mode: FridgeRunMode
    battery_saver: FridgeBatterySaver
    temperature_unit: FridgeTemperatureUnit
    battery_voltage: float
    unit1: FridgeUnitData
    unit2: FridgeUnitData | None

    def to_dict(self) -> dict:
        """Converts fridge data to json dict"""
        info = {
            "on": self.powered_on,
            "runMode": self.run_mode.name,
            "lowVoltageLevel": self.battery_saver.name,
            "batteryVoltage": self.battery_voltage,
            "temperatureUnit": self.temperature_unit.name,
            "units": {},
        }

        if self.unit1 is not None:
            info["units"]["1"] = {
                "temperature": self.unit1.current_temperature,
                "target": self.unit1.target_temperature,
            }

        if self.unit2 is not None:
            info["units"]["2"] = {
                "temperature": self.unit2.current_temperature,
                "target": self.unit2.target_temperature,
            }

        return info


@dataclass
class FridgeConnectionSettings:
    """Fridge connection settings"""

    service_uuid16: str
    service_uuid128: str
    command_uuid16: str
    command_uuid128: str
    notify_uuid16: str
    notify_uuid128: str


class Fridge(ABC):
    """Fridge communication class"""

    # pylint: disable=too-many-instance-attributes
    on_query_response: Callable[[FridgeData], Any] | None = None

    command_characteristic: BleakGATTCharacteristic | None = None
    notify_characteristic: BleakGATTCharacteristic | None = None
    client: BleakClient = None
    verbose: bool = False
    settings: FridgeConnectionSettings = None

    _last_packet: bytes | bytearray | None = None

    def __init__(self, client: BleakClient | BLEDevice | str, verbose: bool):
        if isinstance(client, BleakClient):
            self.client = client
        else:
            self.client = BleakClient(client)

        self.verbose = verbose

    async def connect(self):
        """Connect to the BLE fridge"""
        for _ in range(2):
            try:
                await self.client.connect()
                break
            except BleakError as e:
                if e.args[0] == "failed to discover services, device disconnected":
                    logger.info("Retrying after connect failed with: %s", e.args[0])
                    continue
                if e.args[0] == "Could not get GATT services: Unreachable":
                    logger.info("Retrying after connect failed with: %s", e.args[0])
                    continue
                raise
            except TimeoutError:
                continue
        else:
            await self.client.connect()

        if not await self.try_associate():
            await self.disconnect()
            raise ValueError("Required GATT characteristics not found")

        await self.client.start_notify(
            self.notify_characteristic, self._notify_callback_base
        )

    async def try_associate(self, autodetect: bool = True) -> bool:
        """
        Check if the given client is compatible with this fridge class
        and can be associated with it
        """
        _ = autodetect

        for c in self.client.services.characteristics.values():
            if c.service_uuid in (
                self.settings.service_uuid16,
                self.settings.service_uuid128,
            ):
                if c.uuid in (
                    self.settings.command_uuid16,
                    self.settings.command_uuid128,
                ):
                    self.command_characteristic = c
                elif c.uuid in (
                    self.settings.notify_uuid16,
                    self.settings.notify_uuid128,
                ):
                    self.notify_characteristic = c

        return (
            self.command_characteristic is not None
            and self.notify_characteristic is not None
        )

    async def disconnect(self):
        """Disconnect from the BLE fridge"""
        await self.client.disconnect()

    async def __aenter__(self):
        if (
            self.command_characteristic is None
            or self.notify_characteristic is None
            or not self.client.is_connected
        ):
            await self.connect()

        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        await self.disconnect()

    def _notify_callback_base(self, sender: BleakGATTCharacteristic, pkt: bytearray):
        """Callback for BLE notify"""

        if self.verbose:
            sys.stderr.write(f"Recv: {sender}: {pkt.hex()}\n")

        data = None

        if self._last_packet is not None:
            data = self._get_packet_data(self._last_packet + pkt)

            if data is None and self._last_packet is None:
                logger.warning("Failed to reassemble packet")

        if data is None and self._last_packet is None:
            data = self._get_packet_data(pkt)

        if data is None or len(data) < 2:
            return

        self._notify_callback(sender, data)

    @property
    @abstractmethod
    def needs_query(self) -> bool:
        """Indicate whether this fridge requires a query to get its data"""

    @abstractmethod
    def _get_packet_data(self, data: bytes | bytearray) -> bytes:
        """Extract the data from a packet"""

    @abstractmethod
    def _notify_callback(self, sender: BleakGATTCharacteristic, data: bytearray):
        """Callback for BLE notify"""

    @abstractmethod
    async def query(self) -> FridgeData:
        """Send a Query command and await its response"""

    @abstractmethod
    async def set_unit1_target_temperature(self, target_temperature: int) -> int:
        """Send a Set Unit 1 Target Temperature command and await its response"""

    @abstractmethod
    async def set_unit2_target_temperature(self, target_temperature: int) -> int:
        """Send a Set Unit 2 Target Temperature command and await its response"""
