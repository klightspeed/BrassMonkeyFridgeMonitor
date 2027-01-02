"""
Alpicool / Brass Monkey refrigerator BLE communication module
"""

from __future__ import annotations

import asyncio
import logging
import struct
import sys
from asyncio import Future
from dataclasses import dataclass
from enum import Enum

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

logger = logging.getLogger(__name__)


ALPICOOL_SERVICE_UUID16 = "1234"
ALPICOOL_SERVICE_UUID128 = "00001234-0000-1000-8000-00805f9b34fb"
ALPICOOL_COMMAND_UUID16 = "1235"
ALPICOOL_COMMAND_UUID128 = "00001235-0000-1000-8000-00805f9b34fb"
ALPICOOL_NOTIFY_UUID16 = "1236"
ALPICOOL_NOTIFY_UUID128 = "00001236-0000-1000-8000-00805f9b34fb"


temp_unit_map = {0: FridgeTemperatureUnit.Celsius, 1: FridgeTemperatureUnit.Fahrenheit}

batt_saver_map = {
    0: FridgeBatterySaver.Low,
    1: FridgeBatterySaver.Mid,
    2: FridgeBatterySaver.High,
}

run_mode_map = {0: FridgeRunMode.Eco, 1: FridgeRunMode.Max}

temp_unit_rev_map = {v: k for k, v in temp_unit_map.items()}
batt_saver_rev_map = {v: k for k, v in batt_saver_map.items()}
run_mode_rev_map = {v: k for k, v in run_mode_map.items()}

autodetect_name_prefixes = [
    "A1-",
    "MF-",
    "AK1-",
    "AK2-",
    "AK3-",
    "WT-",
    "K25",
    "BC",
    "Alpicool",
    "CF",
    "CX",
    "NX",
    "EK",
    "T36",
    "Brass",
]


class AlpicoolFridgeCommand(int, Enum):
    """Fridge command codes"""

    # pylint: disable=invalid-name
    Bind = 0
    Query = 1
    Set = 2
    Reset = 4
    SetUnit1Target = 5
    SetUnit2Target = 6


@dataclass
class AlpicoolFridgeUnitData(FridgeUnitData):
    """Data for a single fridge unit"""

    # pylint: disable=too-many-instance-attributes
    hysteresis: int
    temperature_correction_hot: int
    temperature_correction_mid: int
    temperature_correction_cold: int
    temperature_correction_halt: int


@dataclass
class AlpicoolFridgeData(FridgeData):
    """Fridge data"""

    # pylint: disable=too-many-instance-attributes
    controls_locked: bool
    max_selectable_temperature: int
    min_selectable_temperature: int
    start_delay: int
    battery_charge_percent: int
    running_status: int | None

    def to_dict(self) -> dict:
        """Converts fridge data to json dict"""
        info = super().to_dict()
        info["batteryChargePercent"] = self.battery_charge_percent

        return info


def decode_unit1_data(data: bytes | bytearray) -> AlpicoolFridgeUnitData:
    """Decode the data for unit 1 from packet data"""
    (
        target_temperature,
        hysteresis,
        temperature_correction_hot,
        temperature_correction_mid,
        temperature_correction_cold,
        temperature_correction_halt,
        current_temperature,
    ) = struct.unpack_from(">bxxbxxbbbbb", data, 4)

    off = current_temperature == -128  # 0x80: zone switched off at the panel
    return AlpicoolFridgeUnitData(
        target_temperature=target_temperature,
        hysteresis=hysteresis,
        temperature_correction_hot=temperature_correction_hot,
        temperature_correction_mid=temperature_correction_mid,
        temperature_correction_cold=temperature_correction_cold,
        temperature_correction_halt=temperature_correction_halt,
        current_temperature=None if off else current_temperature,
        off=off,
    )


def decode_unit2_data(
    data: bytes | bytearray,
) -> AlpicoolFridgeUnitData | None:
    """Decode the data for unit 2 from packet data"""
    if len(data) < 28:
        return None

    (
        target_temperature,
        hysteresis,
        temperature_correction_hot,
        temperature_correction_mid,
        temperature_correction_cold,
        temperature_correction_halt,
        current_temperature,
    ) = struct.unpack_from(">bxxbbbbbb", data, 18)

    off = current_temperature == -128  # 0x80: zone switched off at the panel
    return AlpicoolFridgeUnitData(
        target_temperature=target_temperature,
        hysteresis=hysteresis,
        temperature_correction_hot=temperature_correction_hot,
        temperature_correction_mid=temperature_correction_mid,
        temperature_correction_cold=temperature_correction_cold,
        temperature_correction_halt=temperature_correction_halt,
        current_temperature=None if off else current_temperature,
        off=off,
    )


def decode_fridge_data(data: bytes | bytearray) -> AlpicoolFridgeData:
    """Decode fridge data from packet data"""
    if len(data) < 18:
        raise ValueError("Packet too short")

    (
        controls_locked,
        powered_on,
        run_mode,
        battery_saver,
        max_selectable_temperature,
        min_selectable_temperature,
        start_delay,
        temperature_unit,
        battery_charge_percent,
        battery_voltage_int,
        battery_voltage_frac,
    ) = struct.unpack_from(">??BBxbbxBBxxxxxBBB", data, 0)

    running_status = None

    # Running status is at offset 0x1B (27), not 28, and unpack_from returns a
    # tuple. Decoded on a dual-zone 95L: 0 = idle/compressor off, 1 = cooling
    # Unit 1 (Left), 2 = cooling Unit 2 (Right). The single compressor alternates.
    if len(data) >= 28:
        running_status = struct.unpack_from("B", data, 27)[0]

    battery_voltage = battery_voltage_int + battery_voltage_frac / 10

    return AlpicoolFridgeData(
        controls_locked=controls_locked,
        powered_on=powered_on,
        run_mode=run_mode_map[run_mode],
        battery_saver=batt_saver_map[battery_saver],
        max_selectable_temperature=max_selectable_temperature,
        min_selectable_temperature=min_selectable_temperature,
        start_delay=start_delay,
        temperature_unit=temp_unit_map[temperature_unit],
        battery_charge_percent=battery_charge_percent,
        battery_voltage=battery_voltage,
        running_status=running_status,
        unit1=decode_unit1_data(data),
        unit2=decode_unit2_data(data),
    )


def create_packet(data: bytes | bytearray) -> bytes:
    """Create a packet for sending to a fridge"""
    pkt = b"\xfe\xfe" + struct.pack("B", len(data) + 2) + data
    pkt += struct.pack(">H", sum(int(v) for v in pkt))
    return pkt


def get_packet_data(data: bytes | bytearray) -> bytes:
    """Extract the data from a packet"""

    if len(data) <= 2:
        logger.warning(
            "Packet is too small: %d bytes", len(data), extra={"data": data.hex()}
        )
        return None

    if data[:2] != b"\xfe\xfe":
        logger.warning(
            "Invalid frame header: %s", data[:2].hex(), extra={"data": data.hex()}
        )
        return None

    pktlen = struct.unpack_from("B", data, 2)[0]

    if pktlen != len(data) - 3:
        logger.warning(
            "Content length does not match: %d != %d",
            len(data) - 3,
            pktlen,
            extra={"data": data.hex()},
        )
        return None

    csum = struct.unpack_from(">H", data[-2:])[0]
    calcsum = sum(int(v) for v in data[:-2])

    if csum not in (calcsum, calcsum * 2):
        logger.warning(
            "Invalid checksum: %04X != %04X", calcsum, csum, extra={"data": data.hex()}
        )
        return None

    return data[3:-2]


def encode_bind_command() -> bytes:
    """Encode a Bind command"""
    return create_packet(struct.pack("B", AlpicoolFridgeCommand.Bind))


def encode_query_command() -> bytes:
    """Encode a Query command"""
    return create_packet(struct.pack("B", AlpicoolFridgeCommand.Query))


def encode_set_command(data: AlpicoolFridgeData) -> bytes:
    """Encode a Set command"""
    # pylint: disable=no-else-return
    if data.unit2 is None:
        return create_packet(
            struct.pack(
                ">B??BBbbbbBBbbbb",
                AlpicoolFridgeCommand.Set,
                data.controls_locked,
                data.powered_on,
                data.run_mode,
                data.battery_saver,
                data.unit1.target_temperature,
                data.max_selectable_temperature,
                data.min_selectable_temperature,
                data.unit1.hysteresis,
                data.start_delay,
                data.temperature_unit,
                data.unit1.temperature_correction_hot,
                data.unit1.temperature_correction_mid,
                data.unit1.temperature_correction_cold,
                data.unit1.temperature_correction_halt,
            )
        )
    else:
        return create_packet(
            struct.pack(
                ">B??BBbbbbBBbbbbbxxbbbbbxxx",
                AlpicoolFridgeCommand.Set,
                data.controls_locked,
                data.powered_on,
                data.run_mode,
                data.battery_saver,
                data.unit1.target_temperature,
                data.max_selectable_temperature,
                data.min_selectable_temperature,
                data.unit1.hysteresis,
                data.start_delay,
                data.temperature_unit,
                data.unit1.temperature_correction_hot,
                data.unit1.temperature_correction_mid,
                data.unit1.temperature_correction_cold,
                data.unit1.temperature_correction_halt,
                data.unit2.target_temperature,
                data.unit2.hysteresis,
                data.unit2.temperature_correction_hot,
                data.unit2.temperature_correction_mid,
                data.unit2.temperature_correction_cold,
                data.unit2.temperature_correction_halt,
            )
        )


def encode_reset_command() -> bytes:
    """Encode a Reset command"""
    return create_packet(struct.pack("B", AlpicoolFridgeCommand.Reset))


def encode_set_unit1_target_command(temp: int) -> bytes:
    """Encode a Set Unit 1 Target Temperature command"""
    return create_packet(struct.pack("Bb", AlpicoolFridgeCommand.SetUnit1Target, temp))


def encode_set_unit2_target_command(temp: int) -> bytes:
    """Encode a Set Unit 2 Target Temperature command"""
    return create_packet(struct.pack("Bb", AlpicoolFridgeCommand.SetUnit2Target, temp))


class AlpicoolFridge(Fridge):
    """Fridge communication class"""

    # pylint: disable=too-many-instance-attributes

    settings: FridgeConnectionSettings = FridgeConnectionSettings(
        service_uuid16=ALPICOOL_SERVICE_UUID16,
        service_uuid128=ALPICOOL_SERVICE_UUID128,
        command_uuid16=ALPICOOL_COMMAND_UUID16,
        command_uuid128=ALPICOOL_COMMAND_UUID128,
        notify_uuid16=ALPICOOL_NOTIFY_UUID16,
        notify_uuid128=ALPICOOL_NOTIFY_UUID128,
    )

    _bind_result_future: Future[int] | None = None
    _query_result_future: Future[AlpicoolFridgeData] | None = None
    _set_result_future: Future[AlpicoolFridgeData] | None = None
    _reset_result_future: Future[AlpicoolFridgeData] | None = None
    _set_unit1_result_future: Future[int] | None = None
    _set_unit2_result_future: Future[int] | None = None

    def _get_packet_data(self, data: bytes | bytearray) -> bytes:
        """Reassemble the packet data from fragments"""

        self._last_packet = None

        if len(data) <= 2:
            logger.warning(
                "Packet is too small: %d bytes", len(data), extra={"data": data.hex()}
            )
            return None

        if data[:2] != b"\xfe\xfe":
            logger.warning(
                "Invalid frame header: %s", data[:2].hex(), extra={"data": data.hex()}
            )
            return None

        pktlen = struct.unpack_from("B", data, 2)[0]

        if pktlen > len(data) - 3:
            self._last_packet = data
            return None

        if pktlen != len(data) - 3:
            logger.warning(
                "Content length does not match: %d != %d",
                len(data) - 3,
                pktlen,
                extra={"data": data.hex()},
            )
            return None

        csum = struct.unpack_from(">H", data[-2:])[0]
        calcsum = sum(int(v) for v in data[:-2])

        if csum not in (calcsum, calcsum * 2):
            logger.warning(
                "Invalid checksum: %04X != %04X",
                calcsum,
                csum,
                extra={"data": data.hex()},
            )
            return None

        return data[3:-2]

    def _notify_callback(self, sender: BleakGATTCharacteristic, data: bytearray):
        """Callback for BLE notify"""

        if not data:
            return

        try:
            cmd = struct.unpack_from("B", data, 0)[0]

            if cmd == AlpicoolFridgeCommand.Bind:
                self._notify_bind(struct.unpack_from("B", data, 1)[0])
            elif cmd == AlpicoolFridgeCommand.Query:
                self._notify_query(decode_fridge_data(data[1:]))
            elif cmd == AlpicoolFridgeCommand.Set:
                self._notify_set(decode_fridge_data(data[1:]))
            elif cmd == AlpicoolFridgeCommand.Reset:
                self._notify_reset(decode_fridge_data(data[1:]))
            elif cmd == AlpicoolFridgeCommand.SetUnit1Target:
                self._notify_set_unit1_target_temperature(
                    struct.unpack_from("b", data, 1)[0]
                )
            elif cmd == AlpicoolFridgeCommand.SetUnit2Target:
                self._notify_set_unit2_target_temperature(
                    struct.unpack_from("b", data, 1)[0]
                )
            else:
                logger.warning("Unknown Alpicool response code: 0x%02X", cmd)
        except (KeyError, struct.error, ValueError) as error:
            logger.warning("Invalid Alpicool notification: %s", error)

    def _notify_bind(self, data: int):
        """Callback for Bind response"""
        if (
            isinstance(self._bind_result_future, Future)
            and not self._bind_result_future.done()
        ):
            self._bind_result_future.set_result(data)

    def _notify_query(self, data: AlpicoolFridgeData):
        """Callback for Query response"""
        logger.info("Alpicool query notification received")
        if self.on_query_response is not None:
            self.on_query_response(data)

        if (
            isinstance(self._query_result_future, Future)
            and not self._query_result_future.done()
        ):
            self._query_result_future.set_result(data)

    def _notify_set(self, data: AlpicoolFridgeData):
        """Callback for Set response"""
        if (
            isinstance(self._set_result_future, Future)
            and not self._set_result_future.done()
        ):
            self._set_result_future.set_result(data)

    def _notify_reset(self, data: AlpicoolFridgeData):
        """Callback for Reset response"""
        if (
            isinstance(self._reset_result_future, Future)
            and not self._reset_result_future.done()
        ):
            self._reset_result_future.set_result(data)

    def _notify_set_unit1_target_temperature(self, data: int):
        """Callback for Set Unit 1 Target Temperature response"""
        if (
            isinstance(self._set_unit1_result_future, Future)
            and not self._set_unit1_result_future.done()
        ):
            self._set_unit1_result_future.set_result(data)

    def _notify_set_unit2_target_temperature(self, data: int):
        """Callback for Set Unit 2 Target Temperature response"""
        if (
            isinstance(self._set_unit2_result_future, Future)
            and not self._set_unit2_result_future.done()
        ):
            self._set_unit2_result_future.set_result(data)

    async def _send_command(self, pkt: bytes):
        """Send a command to the BLE fridge"""

        if self.verbose:
            sys.stderr.write(f"Send: {pkt.hex()}\n")

        await self.client.write_gatt_char(
            self.command_characteristic, pkt, response=False
        )

    async def _send_bind_command(self):
        """Send a Bind command"""
        pkt = encode_bind_command()
        await self._send_command(pkt)

    async def _send_query_command(self):
        """Send a Query command"""
        pkt = encode_query_command()
        await self._send_command(pkt)
        logger.info("Alpicool query command sent; waiting for notification")

    async def _send_set_command(self, data: AlpicoolFridgeData):
        """Send a Set command"""
        pkt = encode_set_command(data)
        await self._send_command(pkt)

    async def _send_reset_command(self):
        """Send a Reset command"""
        pkt = encode_reset_command()
        await self._send_command(pkt)

    async def _send_set_unit1_target_temperature_command(self, target_temperature: int):
        """Send a Set Unit 1 Target Temperature command"""
        pkt = encode_set_unit1_target_command(target_temperature)
        await self._send_command(pkt)

    async def _send_set_unit2_target_temperature_command(self, target_temperature: int):
        """Send a Set Unit 2 Target Temperature command"""
        pkt = encode_set_unit2_target_command(target_temperature)
        await self._send_command(pkt)

    async def try_associate(self, autodetect: bool = True) -> bool:
        """
        Check if the given client is compatible with this fridge class
        and can be associated with it
        """
        if autodetect:
            device_name = self.client.name

            if device_name is None:
                return False

            if not any(
                device_name.startswith(prefix) for prefix in autodetect_name_prefixes
            ):
                return False

        return await super().try_associate(autodetect=autodetect)

    @property
    def needs_query(self) -> bool:
        """Indicate whether this fridge requires a query to get its data"""
        return True

    async def bind(self) -> int:
        """Send a Bind command and await its response"""
        loop = asyncio.get_event_loop()
        self._bind_result_future = loop.create_future()
        await self._send_bind_command()
        return await self._bind_result_future

    async def query(self) -> AlpicoolFridgeData:
        """Send a Query command and await its response"""
        loop = asyncio.get_event_loop()
        self._query_result_future = loop.create_future()
        await self._send_query_command()
        return await self._query_result_future

    async def set(self, data: AlpicoolFridgeData) -> AlpicoolFridgeData:
        """Send a Set command and await its response"""
        loop = asyncio.get_event_loop()
        self._set_result_future = loop.create_future()
        await self._send_set_command(data)
        return await self._set_result_future

    async def reset(self) -> AlpicoolFridgeData:
        """Send a Reset command and await its response"""
        loop = asyncio.get_event_loop()
        self._reset_result_future = loop.create_future()
        await self._send_reset_command()
        return await self._reset_result_future

    async def set_unit1_target_temperature(self, target_temperature: int) -> int:
        """Send a Set Unit 1 Target Temperature command and await its response"""
        loop = asyncio.get_event_loop()
        self._set_unit1_result_future = loop.create_future()
        await self._send_set_unit1_target_temperature_command(target_temperature)
        return await self._set_unit1_result_future

    async def set_unit2_target_temperature(self, target_temperature: int) -> int:
        """Send a Set Unit 2 Target Temperature command and await its response"""
        loop = asyncio.get_event_loop()
        self._set_unit2_result_future = loop.create_future()
        await self._send_set_unit2_target_temperature_command(target_temperature)
        return await self._set_unit2_result_future
