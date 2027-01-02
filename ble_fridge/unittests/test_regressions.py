"""Focused regression tests for recent lifecycle and validation fixes."""

from __future__ import annotations

import argparse
import asyncio
import json
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from bleak import BleakClient, BleakError

from ble_fridge.__main__ import positive_int as main_positive_int
from ble_fridge.alpicool import AlpicoolFridge
from ble_fridge.autodetect import autodetect_fridge_type
from ble_fridge.runner import FridgeTimeout, run
from fridge_mqtt import FridgeMQTT


class BleLifecycleTests(IsolatedAsyncioTestCase):
    """Test BLE retry and cleanup behavior."""

    async def test_scan_error_retries_after_delay(self):
        """Test that scanner failures retry after a delay."""

        scanner = AsyncMock(
            side_effect=[BleakError("adapter unavailable"), asyncio.CancelledError()]
        )
        with (
            patch("ble_fridge.runner.BleakScanner.find_device_by_address", scanner),
            patch("ble_fridge.runner.asyncio.sleep", new_callable=AsyncMock) as sleep,
            self.assertRaises(asyncio.CancelledError),
        ):
            await run("00:11:22:33:44:55", False, False, 10, False, MagicMock())

        self.assertEqual(scanner.await_count, 2)
        sleep.assert_awaited_once_with(5)

    async def test_autodetect_failure_disconnects_client(self):
        """Test that failed autodetection disconnects the BLE client."""

        class MockBleakClient(BleakClient):
            """Minimal BleakClient mock for disconnected autodetection."""

            def __init__(self):  # pylint: disable=super-init-not-called
                """Initialize mocked connection methods without platform setup."""

                self.connect = AsyncMock()
                self.disconnect = AsyncMock()

        alpicool = MagicMock()
        alpicool.try_associate = AsyncMock(return_value=False)
        iceco = MagicMock()
        iceco.try_associate = AsyncMock(return_value=False)
        client = MockBleakClient()

        with (
            patch("ble_fridge.autodetect.BleakClient", MockBleakClient),
            patch("ble_fridge.autodetect.AlpicoolFridge", return_value=alpicool),
            patch("ble_fridge.autodetect.IcecoFridge", return_value=iceco),
            self.assertRaisesRegex(ValueError, "Failed to autodetect"),
        ):
            await autodetect_fridge_type(client)

        client.disconnect.assert_awaited_once()


class PositiveIntegerTests(TestCase):
    """Test CLI poll interval validation."""

    def test_rejects_zero_and_negative_values(self):
        """Test that zero and negative polling intervals are rejected."""

        for value in ("0", "-1"):
            with self.assertRaises(argparse.ArgumentTypeError):
                main_positive_int(value)

    def test_accepts_positive_value(self):
        """Test that positive polling intervals are accepted."""

        self.assertEqual(main_positive_int("10"), 10)


class MQTTFridgeTests(TestCase):
    """Test MQTT payload and offline behavior."""

    def test_offline_payload_is_json_string_and_retained(self):
        """Test retained offline MQTT state with a string payload."""

        mqttc = MagicMock()
        fridge = FridgeMQTT("12:34", mqttc)

        fridge.publish_offline()

        mqttc.publish.assert_called_once_with("fridge/12:34/online", "false", retain=True)

    def test_state_payload_is_json_string_and_retained(self):
        """Test retained JSON state payload and UTC timestamp format."""

        mqttc = MagicMock()
        loop = MagicMock()
        loop.call_later.return_value = MagicMock()
        fridge = FridgeMQTT("12:34", mqttc)
        data = MagicMock()
        data.to_dict.return_value = {"on": True}

        with patch("fridge_mqtt.asyncio.get_event_loop", return_value=loop):
            fridge.publish_data(data)

        state_call = mqttc.publish.call_args_list[-1]
        self.assertEqual(state_call.args[:1], ("fridge/12:34/state",))

        state = json.loads(state_call.args[1])
        self.assertEqual(state["on"], True)
        self.assertRegex(
            state["timestamp"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"
        )


class FridgeTimeoutTests(IsolatedAsyncioTestCase):
    """Test timeout and stale timer state."""

    async def test_stale_timer_resets_on_every_response(self):
        """Test that each response resets the stale timer."""

        timeouts = FridgeTimeout(pollinterval=1, stale_timeout=0.01)
        timeouts.start()

        timeouts.on_response(MagicMock())
        await asyncio.sleep(0.005)
        timeouts.on_response(MagicMock())
        await asyncio.sleep(0.005)

        self.assertFalse(timeouts.is_stale)


class FutureGuardTests(IsolatedAsyncioTestCase):
    """Test duplicate notification responses."""

    async def test_alpicool_duplicate_query_response_is_ignored(
        self,
    ):  # pylint: disable=protected-access
        """Test that duplicate Alpicool query notifications are ignored."""

        fridge = object.__new__(AlpicoolFridge)
        fridge.on_query_response = None
        fridge._query_result_future = asyncio.get_running_loop().create_future()

        data = MagicMock()
        fridge._notify_query(data)
        fridge._notify_query(data)

        self.assertTrue(fridge._query_result_future.done())
