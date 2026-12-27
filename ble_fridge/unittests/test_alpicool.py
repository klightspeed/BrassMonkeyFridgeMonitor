from __future__ import annotations

import asyncio
import math
import struct
from collections.abc import Awaitable
from dataclasses import asdict, replace
from typing import Callable

from bleak.backends.characteristic import BleakGATTCharacteristic

from .. import alpicool, fridge_base
from ..alpicool import AlpicoolFridgeCommand, AlpicoolFridgeData, AlpicoolFridgeUnitData
from ..fridge_base import (
    FridgeBatterySaver,
    FridgeConnectionSettings,
    FridgeRunMode,
    FridgeTemperatureUnit,
)
from .test_base import create_mock_bleak_client

fridge_settings = FridgeConnectionSettings(
    service_uuid16=alpicool.SERVICE_UUID16,
    service_uuid128=alpicool.SERVICE_UUID128,
    command_uuid16=alpicool.COMMAND_UUID16,
    command_uuid128=alpicool.COMMAND_UUID128,
    notify_uuid16=alpicool.NOTIFY_UUID16,
    notify_uuid128=alpicool.NOTIFY_UUID128,
)


class MockAlpicoolFridgeService(fridge_base.MockFridgeService):
    _notify_characteristic: BleakGATTCharacteristic | None = None
    _notify_callback: (
        Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]] | None
    ) = None
    _fridge_data: AlpicoolFridgeData
    _notify_semaphore: asyncio.Semaphore
    _last_packet: bytes | bytearray | None = None
    _awaiting_bind: bool = False

    def __init__(self, is_dual_zone: bool) -> None:
        self._fridge_data = AlpicoolFridgeData(
            powered_on=True,
            controls_locked=False,
            temperature_unit=FridgeTemperatureUnit.Celsius,
            min_selectable_temperature=-20,
            max_selectable_temperature=20,
            unit1=AlpicoolFridgeUnitData(
                current_temperature=2,
                target_temperature=2,
                temperature_correction_hot=0,
                temperature_correction_mid=0,
                temperature_correction_cold=0,
                temperature_correction_halt=0,
                hysteresis=2,
                off=False,
            ),
            unit2=(
                AlpicoolFridgeUnitData(
                    current_temperature=2,
                    target_temperature=2,
                    temperature_correction_hot=0,
                    temperature_correction_mid=0,
                    temperature_correction_cold=0,
                    temperature_correction_halt=0,
                    hysteresis=2,
                    off=True,
                )
                if is_dual_zone
                else None
            ),
            battery_saver=FridgeBatterySaver.Low,
            battery_voltage=12.6,
            battery_charge_percent=100,
            running_status=0,
            run_mode=FridgeRunMode.Max,
            start_delay=0,
        )
        self._notify_semaphore = asyncio.Semaphore(0)

    async def update_fridge_data(self, **kwargs) -> None:
        async with self._notify_semaphore:
            assert self._fridge_data is not None
            assert self._fridge_data.unit1 is not None
            assert self._fridge_data.unit2 is not None

            current_data = asdict(self._fridge_data)
            current_unit1_data = asdict(self._fridge_data.unit1)
            current_unit2_data = asdict(self._fridge_data.unit2)
            del current_data["unit1"]
            del current_data["unit2"]

            current_data.update({"unit1_" + k: v for k, v in current_unit1_data.items()})
            current_data.update({"unit2_" + k: v for k, v in current_unit2_data.items()})

            updates = {}
            unit1_updates = {}
            unit2_updates = {}

            for key, val in kwargs.items():
                if val is not None:
                    if key.startswith("unit1"):
                        unit1_updates[key[len("unit1_") :]] = val
                    elif key.startswith("unit2"):
                        unit2_updates[key[len("unit2_") :]] = val
                    else:
                        updates[key] = val

            new_fridge_data = replace(
                self._fridge_data,
                **updates,
                unit1=replace(self._fridge_data.unit1, **unit1_updates),
                unit2=replace(self._fridge_data.unit2, **unit2_updates),
            )

            assert new_fridge_data.unit1 is not None
            assert isinstance(new_fridge_data.unit1, AlpicoolFridgeUnitData)
            assert isinstance(new_fridge_data.temperature_unit, FridgeTemperatureUnit)
            assert isinstance(new_fridge_data.unit1.current_temperature, int)
            assert isinstance(new_fridge_data.unit1.target_temperature, int)
            assert isinstance(new_fridge_data.unit1.temperature_correction_hot, int)
            assert isinstance(new_fridge_data.unit1.temperature_correction_mid, int)
            assert isinstance(new_fridge_data.unit1.temperature_correction_cold, int)
            assert isinstance(new_fridge_data.unit1.temperature_correction_halt, int)
            assert isinstance(new_fridge_data.unit1.hysteresis, int)
            assert isinstance(new_fridge_data.unit1.off, bool)
            assert isinstance(new_fridge_data.powered_on, bool)
            assert isinstance(new_fridge_data.battery_saver, FridgeBatterySaver)
            assert isinstance(new_fridge_data.voltage, (int, float))
            assert isinstance(new_fridge_data.run_mode, FridgeRunMode)
            assert isinstance(new_fridge_data.start_delay, int)

            if self._fridge_data.unit2 is not None:
                assert new_fridge_data.unit2 is not None
                assert isinstance(new_fridge_data.unit2, AlpicoolFridgeUnitData)
                assert isinstance(new_fridge_data.unit2.current_temperature, int)
                assert isinstance(new_fridge_data.unit2.target_temperature, int)
                assert isinstance(new_fridge_data.unit2.temperature_correction_hot, int)
                assert isinstance(new_fridge_data.unit2.temperature_correction_mid, int)
                assert isinstance(new_fridge_data.unit2.temperature_correction_cold, int)
                assert isinstance(new_fridge_data.unit2.temperature_correction_halt, int)
                assert isinstance(new_fridge_data.unit2.hysteresis, int)
                assert isinstance(new_fridge_data.unit2.off, bool)

            self._fridge_data = new_fridge_data

    async def acknowledge_bind(self) -> None:
        async with self._notify_semaphore:
            if self._awaiting_bind:
                self._awaiting_bind = False

    def _get_fridge_data(self, opcode: int) -> bytes:
        """Return the current fridge data as bytes"""
        fridge_data = self._fridge_data

        voltage_int = math.floor(fridge_data.voltage)
        voltage_frac = math.floor((fridge_data.voltage - voltage_int) * 10)

        data = struct.pack(
            ">??BBbbbbBBbbbbbBBB",
            (
                fridge_data.controls_locked,
                fridge_data.powered_on,
                fridge_data.run_mode,
                fridge_data.battery_saver,
                fridge_data.unit1.target_temperature,
                fridge_data.max_selectable_temperature,
                fridge_data.min_selectable_temperature,
                fridge_data.unit1.hysteresis,
                fridge_data.start_delay,
                fridge_data.temperature_unit,
                fridge_data.unit1.temperature_correction_hot,
                fridge_data.unit1.temperature_correction_mid,
                fridge_data.unit1.temperature_correction_cold,
                fridge_data.unit1.temperature_correction_halt,
                (
                    fridge_data.unit1.current_temperature
                    if not fridge_data.unit1.off
                    else -128
                ),
                voltage_int,
                voltage_frac,
            ),
        )

        if fridge_data.unit2 is not None:
            data += struct.pack(
                ">bxxbbbbbB",
                fridge_data.unit2.target_temperature,
                fridge_data.unit2.hysteresis,
                fridge_data.unit2.temperature_correction_hot,
                fridge_data.unit2.temperature_correction_mid,
                fridge_data.unit2.temperature_correction_cold,
                fridge_data.unit2.temperature_correction_halt,
                (
                    fridge_data.unit2.current_temperature
                    if not fridge_data.unit2.off
                    else -128
                ),
                fridge_data.running_status,
            )

        data = b"\xfe\xfe" + struct.pack("BB", len(data) + 3, opcode) + data
        data = data + struct.pack(">H", sum(int(v) for v in data))
        return data

    def _get_packet_data(self, data: bytes | bytearray) -> bytes:
        """Extract the data from a packet"""

        self._last_packet = None

        assert isinstance(data, (bytes, bytearray)), "Data must be bytes or bytearray"
        assert len(data) >= 3, "Data must be at least 3 bytes long"
        assert data[:2] == b"\xfe\xfe", "Invalid frame header"

        pktlen = struct.unpack_from("B", data, 2)[0]

        if pktlen > len(data) - 3:
            self._last_packet = data
            return None

        assert pktlen == len(data) - 3, "Packet length does not match data length"

        csum = struct.unpack_from(">H", data[-2:])[0]
        calcsum = sum(int(v) for v in data[:-2])

        assert csum in (calcsum, calcsum * 2), "Invalid checksum"

        return data[3:-2]

    async def _process_bind(self) -> None:
        self._awaiting_bind = True

    async def write(self, characteristic: BleakGATTCharacteristic, pkt: bytes) -> None:
        """
        Write data to the specified characteristic.

        :param characteristic: The GATT characteristic to write to.
        :param pkt: The packet to write.
        """
        data = None

        if self._last_packet is not None:
            data = self._get_packet_data(self._last_packet + pkt)

            assert (
                data is not None or self._last_packet is not None
            ), "Failed to reassemble packet"
        else:
            data = self._get_packet_data(pkt)

        if data is None:
            return

        assert len(data) >= 1, "Data must contain at least the command byte"

        cmd = struct.unpack_from("B", data, 0)[0]

        if cmd == AlpicoolFridgeCommand.Bind:
            await self._process_bind()
        elif cmd == AlpicoolFridgeCommand.Query:
            await self._process_query()
        elif cmd == AlpicoolFridgeCommand.Set:
            await self._process_set(data[1:])
        elif cmd == AlpicoolFridgeCommand.Reset:
            await self._process_reset()
        elif cmd == AlpicoolFridgeCommand.SetUnit1Target:
            await self._process_set_unit1_target_temperature(
                struct.unpack_from("b", data, 1)[0]
            )
        elif cmd == AlpicoolFridgeCommand.SetUnit2Target:
            await self._process_set_unit2_target_temperature(
                struct.unpack_from("b", data, 1)[0]
            )
        else:
            raise ValueError(f"Unknown command: {cmd}")

    async def start_notify(
        self,
        characteristic: BleakGATTCharacteristic,
        callback: Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]],
    ) -> None:
        """
        Enable or disable notifications for the specified characteristic.

        :param characteristic: The GATT characteristic to set notifications for.
        :param callback: The callback to invoke when notifications are received.
        """
        async with self._notify_semaphore:
            self._notify_characteristic = characteristic
            self._notify_callback = callback

    async def stop_notify(self, characteristic: BleakGATTCharacteristic) -> None:
        """
        Disable notifications for the specified characteristic.

        :param characteristic: The GATT characteristic to stop notifications for.
        """
        async with self._notify_semaphore:
            self._notify_characteristic = None
            self._notify_callback = None

    async def read(self, characteristic: BleakGATTCharacteristic) -> bytes:
        """
        Read data from the specified characteristic.

        :param characteristic: The GATT characteristic to read from.
        :return: The data read from the characteristic.
        """
        return b""


def create_mock_alpicool_client():
    return create_mock_bleak_client(
        ble_device_or_address="12:34:56:78:9A:BC",
        settings=fridge_settings,
        device_name="WT-0001",
        fridge_service_mock=MockAlpicoolFridgeService(),
    )
