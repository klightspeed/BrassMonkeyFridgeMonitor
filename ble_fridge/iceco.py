"""
Iceco / Adventure Kings refrigerator BLE communication module
"""

from __future__ import annotations

import asyncio
import logging
from asyncio import Future

from bleak import BleakError
from bleak.backends.characteristic import BleakGATTCharacteristic

from .fridge_base import (
    Fridge,
    FridgeBatterySaver,
    FridgeConnectionSettings,
    FridgeData,
    FridgeRunMode,
    FridgeTemperatureUnit,
    FridgeUnitData,
)

ICECO_SERVICE_UUID16 = "fff0"
ICECO_SERVICE_UUID128 = "0000fff0-0000-1000-8000-00805f9b34fb"
ICECO_COMMAND_UUID16 = "fff1"
ICECO_COMMAND_UUID128 = "0000fff1-0000-1000-8000-00805f9b34fb"
ICECO_NOTIFY_UUID16 = "fff4"
ICECO_NOTIFY_UUID128 = "0000fff4-0000-1000-8000-00805f9b34fb"
MANUFACTURER_UUID128 = "00002a29-0000-1000-8000-00805f9b34fb"

logger = logging.getLogger(__name__)

temp_unit_map = {1: FridgeTemperatureUnit.Celsius, 2: FridgeTemperatureUnit.Fahrenheit}

batt_saver_map = {
    1: FridgeBatterySaver.Low,
    2: FridgeBatterySaver.Mid,
    3: FridgeBatterySaver.High,
}

run_mode_map = {1: FridgeRunMode.Eco, 2: FridgeRunMode.Max}

temp_unit_rev_map = {v: k for k, v in temp_unit_map.items()}
batt_saver_rev_map = {v: k for k, v in batt_saver_map.items()}
run_mode_rev_map = {v: k for k, v in run_mode_map.items()}


class IcecoFridge(Fridge):
    """Fridge communication class"""

    # pylint: disable=too-many-instance-attributes

    settings: FridgeConnectionSettings = FridgeConnectionSettings(
        service_uuid16=ICECO_SERVICE_UUID16,
        service_uuid128=ICECO_SERVICE_UUID128,
        command_uuid16=ICECO_COMMAND_UUID16,
        command_uuid128=ICECO_COMMAND_UUID128,
        notify_uuid16=ICECO_NOTIFY_UUID16,
        notify_uuid128=ICECO_NOTIFY_UUID128,
    )

    _query_result_future: Future[FridgeData] | None = None
    _set_unit1_result_future: Future[int] | None = None
    _set_unit2_result_future: Future[int] | None = None
    _set_temp_unit_result_future: Future[FridgeTemperatureUnit] | None = None
    _set_runmode_result_future: Future[FridgeRunMode] | None = None
    _set_batt_saver_result_future: Future[FridgeBatterySaver] | None = None
    _set_power_result_future: Future[bool] | None = None

    _set_unit1_value: int | None = None
    _set_unit2_value: int | None = None
    _set_power_value: bool | None = None
    _set_temp_unit_value: FridgeTemperatureUnit | None = None
    _set_runmode_value: FridgeRunMode | None = None
    _set_batt_saver_value: FridgeBatterySaver | None = None

    def _get_packet_data(self, data: bytes | bytearray) -> bytes:
        """Reassemble the packet data from fragments"""

        self._last_packet = None

        if len(data) <= 2:
            logger.warning(
                "Packet is too small: %d bytes", len(data), extra={"data": data.hex()}
            )
            return None

        if b"\n" not in data:
            self._last_packet = data
            return None

        parts = data.split(b"\n")

        if len(parts[-1]) > 0:
            self._last_packet = parts[-1]

        data = parts[-2]

        if not data.startswith(b"/S"):
            logger.warning(
                'Packet does not start with "/S": %s',
                data.hex(),
                extra={"data": data.hex()},
            )
            return None

        return data

    def _extract_fields(self, data: bytearray) -> tuple[str | None, list[int] | None]:
        """Extract the fields from a packet"""
        if not data.startswith(b"/S"):
            logger.warning(
                'Packet does not start with "/S": %s',
                data.hex(),
                extra={"data": data.hex()},
            )
            return (None, None)

        if not all(b in b"/S0123456789+-," for b in data):
            logger.warning(
                "Packet contains invalid characters: %s",
                data.hex(),
                extra={"data": data.hex()},
            )
            return (None, None)

        text = data[2:].decode("ascii")

        parts = text.split("/")

        if len(parts) != 3 or parts[0] != "00" or parts[1] != "11":
            logger.warning(
                "Packet has unexpected format: %s", text, extra={"data": data.hex()}
            )
            return (None, None)

        fields = parts[2].split(",")

        if len(fields) != 10:
            logger.warning(
                "Packet has unexpected number of fields: %s",
                text,
                extra={"data": data.hex()},
            )
            return (None, None)

        try:
            fields = [int(f) for f in fields]
        except ValueError:
            logger.warning(
                "Packet contains non-integer fields: %s",
                text,
                extra={"data": data.hex()},
            )
            return (None, None)

        return (text, fields)

    def _extract_fridge_data(self, text: str, fields: list[int]) -> FridgeData | None:
        """Extract fridge data from packet fields"""
        zones = fields[0]
        power = bool(fields[1])
        unit = temp_unit_map.get(fields[2], None)
        unit1_temp = fields[3]
        unit2_temp = fields[4]
        unit1_setpoint = fields[5]
        unit2_setpoint = fields[6]
        battsaver = batt_saver_map.get(fields[7], None)
        voltage = fields[8] / 10
        runmode = run_mode_map.get(fields[9], None)

        if power is None or unit is None or battsaver is None or runmode is None:
            logger.warning("Packet contains invalid enum values: %s", text)
            return None

        fridge_data = FridgeData(
            powered_on=power,
            run_mode=runmode,
            battery_saver=battsaver,
            temperature_unit=unit,
            battery_voltage=voltage,
            unit1=FridgeUnitData(
                current_temperature=unit1_temp,
                target_temperature=unit1_setpoint,
                off=False,
            ),
            unit2=FridgeUnitData(
                current_temperature=unit2_temp if zones == 2 else None,
                target_temperature=unit2_setpoint if zones == 2 else None,
                off=zones == 1,
            ),
        )

        return fridge_data

    def _notify_callback(self, sender: BleakGATTCharacteristic, data: bytearray):
        """Callback for BLE notify"""

        text, fields = self._extract_fields(data)

        if text is None or fields is None:
            return

        fridge_data = self._extract_fridge_data(text, fields)
        if fridge_data is None:
            return

        if self.on_query_response is not None:
            self.on_query_response(fridge_data)

        if (
            isinstance(self._query_result_future, Future)
            and not self._query_result_future.done()
        ):
            self._query_result_future.set_result(fridge_data)

        set_results = (
            (
                self._set_temp_unit_result_future,
                fridge_data.temperature_unit,
                self._set_temp_unit_value,
                "temperature_unit",
            ),
            (
                self._set_runmode_result_future,
                fridge_data.run_mode,
                self._set_runmode_value,
                "run_mode",
            ),
            (
                self._set_batt_saver_result_future,
                fridge_data.battery_saver,
                self._set_batt_saver_value,
                "battery_saver",
            ),
            (
                self._set_power_result_future,
                fridge_data.powered_on,
                self._set_power_value,
                "power",
            ),
            (
                self._set_unit1_result_future,
                fridge_data.unit1.target_temperature,
                self._set_unit1_value,
                "unit1",
            ),
            (
                self._set_unit2_result_future,
                (
                    fridge_data.unit2.target_temperature
                    if fridge_data.unit2 is not None
                    else None
                ),
                self._set_unit2_value,
                "unit2",
            ),
        )

        for future, value, desired, setting in set_results:
            if (
                isinstance(future, Future)
                and not future.done()
                and (desired is None or value == desired)
            ):
                future.set_result(value)
                if setting == "temperature_unit":
                    self._set_temp_unit_value = None
                elif setting == "run_mode":
                    self._set_runmode_value = None
                elif setting == "battery_saver":
                    self._set_batt_saver_value = None
                elif setting == "power":
                    self._set_power_value = None
                elif setting == "unit1":
                    self._set_unit1_value = None
                elif setting == "unit2":
                    self._set_unit2_value = None

    async def try_associate(self, autodetect: bool = True) -> bool:
        """
        Check if the given client is compatible with this fridge class
        and can be associated with it
        """

        if autodetect:
            try:
                mfg = await self.client.read_gatt_char(MANUFACTURER_UUID128)
            except BleakError:
                return False

            if mfg != b"ICECO":
                return False

        return await super().try_associate(autodetect)

    @property
    def needs_query(self) -> bool:
        """Indicate whether this fridge requires a query to get its data"""
        return False

    async def _send_command(self, opcode: int, *args: list[int]):
        """Send a command to the fridge"""
        cmd = f"/{opcode:02X}/1"
        if args:
            cmd += "/" + ",".join(f"{arg:03d}" for arg in args)
        cmd += "\n"
        await self.client.write_gatt_char(self.command_characteristic, cmd.encode())

    async def query(self) -> FridgeData:
        """Send a Query command and await its response"""
        loop = asyncio.get_event_loop()
        self._query_result_future = loop.create_future()
        await self._send_command(0xF2)
        await self._send_command(0x00, -1)
        return await self._query_result_future

    async def set_power(self, power: bool) -> bool:
        """Send a Set Power command"""
        loop = asyncio.get_event_loop()
        self._set_power_value = power
        self._set_power_result_future = loop.create_future()
        await self._send_command(0x01, int(power))
        return await self._set_power_result_future

    async def set_unit1_target_temperature(self, target_temperature: int) -> int:
        """Send a Set Unit 1 Target Temperature command"""
        loop = asyncio.get_event_loop()
        self._set_unit1_value = target_temperature
        self._set_unit1_result_future = loop.create_future()
        await self._send_command(0x03, target_temperature)
        return await self._set_unit1_result_future

    async def set_unit2_target_temperature(self, target_temperature: int) -> int:
        """Send a Set Unit 2 Target Temperature command"""
        loop = asyncio.get_event_loop()
        self._set_unit2_value = target_temperature
        self._set_unit2_result_future = loop.create_future()
        await self._send_command(0x05, target_temperature)
        return await self._set_unit2_result_future

    async def set_runmode(self, runmode: FridgeRunMode) -> FridgeRunMode:
        """Send a Set Runmode command"""
        value = run_mode_rev_map[runmode]
        loop = asyncio.get_event_loop()
        self._set_runmode_value = runmode
        self._set_runmode_result_future = loop.create_future()
        await self._send_command(0x06, value)
        return await self._set_runmode_result_future

    async def set_batt_saver(self, batt_saver: FridgeBatterySaver) -> FridgeBatterySaver:
        """Send a Set Battery Saver command"""
        value = batt_saver_rev_map[batt_saver]
        loop = asyncio.get_event_loop()
        self._set_batt_saver_value = batt_saver
        self._set_batt_saver_result_future = loop.create_future()
        await self._send_command(0x04, value)
        return await self._set_batt_saver_result_future

    async def set_temp_unit(
        self, temp_unit: FridgeTemperatureUnit
    ) -> FridgeTemperatureUnit:
        """Send a Set Temperature Unit command"""
        value = temp_unit_rev_map[temp_unit]
        loop = asyncio.get_event_loop()
        self._set_temp_unit_value = temp_unit
        self._set_temp_unit_result_future = loop.create_future()
        await self._send_command(0x07, value)
        return await self._set_temp_unit_result_future
