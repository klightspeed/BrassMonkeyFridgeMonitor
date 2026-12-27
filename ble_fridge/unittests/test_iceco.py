from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import asdict, replace
from typing import Callable

from bleak.backends.characteristic import BleakGATTCharacteristic

from .. import iceco
from ..fridge_base import (
    FridgeBatterySaver,
    FridgeConnectionSettings,
    FridgeData,
    FridgeRunMode,
    FridgeTemperatureUnit,
    FridgeUnitData,
)
from .test_base import (
    MockDeviceInformation,
    MockFridgeService,
    MockPnpId,
    create_mock_bleak_client,
)

fridge_settings = FridgeConnectionSettings(
    service_uuid16=iceco.SERVICE_UUID16,
    service_uuid128=iceco.SERVICE_UUID128,
    command_uuid16=iceco.COMMAND_UUID16,
    command_uuid128=iceco.COMMAND_UUID128,
    notify_uuid16=iceco.NOTIFY_UUID16,
    notify_uuid128=iceco.NOTIFY_UUID128,
)


device_information = MockDeviceInformation(
    manufacturer_name="ICECO",
    model_number="kings",
    pnp_id=MockPnpId(
        vendor_id_source=1, vendor_id=0x0415, product_id=0x0308, product_version=7
    ),
)


class MockIcecoFridgeService(MockFridgeService):
    _notify_characteristic: BleakGATTCharacteristic | None = None
    _notify_callback: (
        Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]] | None
    ) = None
    _notify_timer: asyncio.TimerHandle | None = None
    _fridge_data: FridgeData
    _prev_fridge_data: bytes | None = None
    _fridge_power_state: bool = True
    _notify_semaphore: asyncio.Semaphore

    def __init__(self) -> None:
        self._notify_semaphore = asyncio.Semaphore(1)
        self._fridge_data = FridgeData(
            powered_on=True,
            temperature_unit=FridgeTemperatureUnit.Celsius,
            unit1=FridgeUnitData(current_temperature=2, target_temperature=2, on=True),
            unit2=FridgeUnitData(current_temperature=2, target_temperature=2, on=False),
            battery_saver=FridgeBatterySaver.Low,
            voltage=14.7,
            run_mode=FridgeRunMode.Max,
        )

    def set_fridge_power_state(self, powered_on: bool) -> None:
        self._fridge_power_state = powered_on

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
            assert new_fridge_data.unit2 is not None
            assert not new_fridge_data.unit1.off
            assert isinstance(new_fridge_data.temperature_unit, FridgeTemperatureUnit)
            assert isinstance(new_fridge_data.unit1.current_temperature, int)
            assert isinstance(new_fridge_data.unit2.current_temperature, int)
            assert isinstance(new_fridge_data.unit1.target_temperature, int)
            assert isinstance(new_fridge_data.unit2.target_temperature, int)
            assert isinstance(new_fridge_data.unit1.off, bool)
            assert isinstance(new_fridge_data.unit2.off, bool)
            assert isinstance(new_fridge_data.powered_on, bool)
            assert isinstance(new_fridge_data.battery_saver, FridgeBatterySaver)
            assert isinstance(new_fridge_data.battery_voltage, (int, float))
            assert isinstance(new_fridge_data.run_mode, FridgeRunMode)

            self._fridge_data = new_fridge_data

            loop = asyncio.get_running_loop()
            loop.call_soon_threadsafe(loop.create_task, self.notify_if_changed())

    def _get_fridge_data(self) -> bytes:
        opcode = 0
        data = self._fridge_data

        temp_format = (
            "%+03d" if data.temperature_unit == FridgeTemperatureUnit.Celsius else "%03d"
        )

        fields = [
            "2" if not data.unit2.off else "1",
            str(int(data.powered_on)),
            str(iceco.temp_unit_rev_map[data.temperature_unit]),
            temp_format % data.unit1.current_temperature,
            temp_format % data.unit2.current_temperature if not data.unit2.off else "000",
            f"{data.unit1.target_temperature:+03d}",
            f"{data.unit2.target_temperature:+03d}" if not data.unit2.off else "000",
            str(iceco.batt_saver_rev_map[data.battery_saver]),
            str(int(data.battery_voltage * 10)),
            str(iceco.run_mode_rev_map[data.run_mode]),
        ]

        return (f"/S{opcode:02X}/11/" + ",".join(fields) + "\n").encode("ascii")

    async def set_fridge_power(self, powered_on: bool) -> None:
        if powered_on != self._fridge_power_state:
            await self.update_fridge_data(powered_on=powered_on)

            delay = 0.5 if powered_on else 3

            loop = asyncio.get_running_loop()
            loop.call_later(delay, lambda: self.set_fridge_power_state(powered_on))

    async def notify_immediate(self, data: bytes) -> None:
        async with self._notify_semaphore:
            if self._notify_characteristic and self._notify_callback:
                await self._notify_callback(self._notify_characteristic, data)

    async def notify_if_changed(self) -> None:
        async with self._notify_semaphore:
            new_data = self._get_fridge_data()

            if new_data == self._prev_fridge_data:
                return

            self._prev_fridge_data = new_data

            if self._notify_characteristic and self._notify_callback:
                await self._notify_callback(self._notify_characteristic, new_data)

    async def notify_periodic(self) -> None:
        async with self._notify_semaphore:
            new_data = self._get_fridge_data()
            self._prev_fridge_data = new_data

            if self._notify_characteristic and self._notify_callback:
                await self._notify_callback(self._notify_characteristic, new_data)

            loop = asyncio.get_running_loop()
            loop.call_later(15, lambda: asyncio.create_task(self.notify_periodic()))

    def _extract_fields(self, data: bytearray) -> tuple[int, list[int] | None]:
        """Extract the fields from a packet"""
        assert isinstance(data, (bytes, bytearray)), "Data must be bytes or bytearray"
        assert data.startswith(b"/S"), "Data must start with /S"
        assert data.endswith(b"\n"), "Data must end with newline"
        assert all(b in b"/0123456789+-," for b in data[2:-1])

        text = data[2:-1].decode("ascii")

        parts = text.split("/")

        assert len(parts) in (2, 3), "Packet must have 2 or 3 parts separated by /"
        assert parts[1] == "1", "Second part of the packet must be '1'"

        opcode = int(parts[0], base=16)

        if len(parts) == 2:
            return (opcode, None)

        fields = parts[2].split(",")

        fields = [int(f) for f in fields]

        return (opcode, fields)

    async def write(self, characteristic: BleakGATTCharacteristic, data: bytes) -> None:
        """
        Write data to the specified characteristic.

        :param characteristic: The GATT characteristic to write to.
        :param data: The data to write.
        """
        opcode, fields = self._extract_fields(bytearray(data))

        if opcode == 0xF2 and fields is None:
            return

        assert fields is not None
        assert len(fields) == 1

        operand = fields[0]

        if opcode == 0x00 and operand == -1:
            data = self._last_fridge_data

            if data is not None:
                loop = asyncio.get_running_loop()
                loop.call_soon(asyncio.create_task, self.notify_immediate(data))

            return

        if opcode == 0x01:
            await self.set_fridge_power(bool(operand))
            return

        if not self._fridge_power_state:
            return

        if opcode == 0x03:
            await self.update_fridge_data(unit1_target_temperature=operand)
        elif opcode == 0x04:
            await self.update_fridge_data(battery_saver=iceco.batt_saver_map[operand])
        elif opcode == 0x05:
            await self.update_fridge_data(unit2_target_temperature=operand)
        elif opcode == 0x06:
            await self.update_fridge_data(run_mode=iceco.run_mode_map[operand])
        elif opcode == 0x07:
            await self.update_fridge_data(
                temperature_unit=iceco.temperature_unit_map[operand]
            )

        return

    async def start_notify(
        self,
        characteristic: BleakGATTCharacteristic,
        callback: Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]],
    ) -> None:
        """
        Enable notifications for the specified characteristic.

        :param characteristic: The GATT characteristic to set notifications for.
        :param callback: The callback to invoke when notifications are received.
        """
        async with self._notify_semaphore:
            loop = asyncio.get_running_loop()
            self._notify_characteristic = characteristic
            self._notify_callback = callback
            self._notify_timer = loop.call_later(
                15, lambda: asyncio.create_task(self.notify_periodic())
            )

    async def stop_notify(self, characteristic: BleakGATTCharacteristic) -> None:
        """
        Disable notifications for the specified characteristic.

        :param characteristic: The GATT characteristic to stop notifications for.
        """
        async with self._notify_semaphore:
            if self._notify_timer is not None:
                self._notify_timer.cancel()
                self._notify_timer = None
            self._notify_callback = None
            self._notify_characteristic = None

    async def read(self, characteristic: BleakGATTCharacteristic) -> bytes:
        """
        Read data from the specified characteristic.

        :param characteristic: The GATT characteristic to read from.
        :return: The data read from the characteristic.
        """
        return b""


def create_mock_iceco_client():
    return create_mock_bleak_client(
        ble_device_or_address="12:34:56:78:9A:BC",
        settings=fridge_settings,
        device_name="kings",
        device_information=device_information,
        fridge_service_mock=MockIcecoFridgeService(),
    )
