#!/usr/bin/env python3

"""fridge_mqtt.py

Monitors a given Alpicool compatible fridge and sends
status updates to an MQTT broker
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

from ble_fridge import FridgeData
from ble_fridge.runner import run

logger = logging.getLogger(__name__)


class FridgeMQTT:
    """Class to manage MQTT communication for a fridge"""

    previous_data: FridgeData | None = None
    addr: str
    mqttc: mqtt.Client

    _offline_timer: asyncio.TimerHandle | None = None

    def __init__(self, addr: str, mqttc: mqtt.Client):
        self.addr = addr
        self.mqttc = mqttc
        self.previous_data = None
        self._offline_timer = None

    def publish_data(self, data: FridgeData):
        """Publish the current fridge status to the MQTT broker"""

        if self._offline_timer is not None:
            self._offline_timer.cancel()
            self._offline_timer = None

        if self.previous_data is None:
            self.mqttc.publish(f"fridge/{self.addr}/online", "true", retain=True)

        info = data.to_dict()
        info["timestamp"] = (
            datetime.now(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        self.mqttc.publish(f"fridge/{self.addr}/state", json.dumps(info), retain=True)

        self.previous_data = data
        loop = asyncio.get_event_loop()
        self._offline_timer = loop.call_later(30, self.publish_offline)

    def publish_offline(self):
        """Publish offline status to the MQTT broker"""

        if self._offline_timer is not None:
            self._offline_timer.cancel()
            self._offline_timer = None

        self.mqttc.publish(f"fridge/{self.addr}/online", "false", retain=True)
        self.previous_data = None


def positive_int(value: str) -> int:
    """Parse a positive integer command-line value."""

    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return parsed


def main():
    """fridge_mqtt.py entry point when run as a script"""
    # pylint: disable=R0801
    parser = argparse.ArgumentParser(
        prog="fridge_mqtt.py",
        description="Fridge monitor for Alpicool / Brass Monkey fridges",
        add_help=False,
    )

    parser.add_argument("address", help="Bluetooth address of fridge")
    parser.add_argument(
        "-?", "--help", action="help", help="Show this help message and exit"
    )
    parser.add_argument(
        "-b",
        "--bind",
        action="store_true",
        help="Press settings button on fridge to confirm fridge selection",
    )
    parser.add_argument(
        "-l",
        "--loop",
        action="store_true",
        help="Poll at regular intervals (default: query once)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Write command and notification frames to the console",
    )
    parser.add_argument(
        "-L",
        "--log-level",
        type=str.upper,
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default="WARNING",
        help="Set log level (default: WARNING)",
    )
    parser.add_argument(
        "-t",
        "--pollinterval",
        type=positive_int,
        default=10,
        help="Poll interval in seconds (default: 10)",
    )
    parser.add_argument(
        "-f",
        "--fridge-type",
        type=str,
        default="autodetect",
        help=(
            "Fridge type: autodetect (default), "
            "alpicool/brassmonkey/maentum/festivalplugins, or iceco/kings"
        ),
        metavar="TYPE",
        choices=[
            "autodetect",
            "alpicool",
            "brassmonkey",
            "maentum",
            "festivalplugins",
            "iceco",
            "kings",
        ],
    )
    parser.add_argument(
        "-h", "--mqtt-host", required=True, type=str, help="MQTT host name / ip address"
    )
    parser.add_argument(
        "-T",
        "--mqtt-transport",
        type=str,
        choices=["tcp", "websockets"],
        default="tcp",
        help="MQTT transport",
    )
    parser.add_argument("-p", "--mqtt-port", type=int, default=1883, help="MQTT port")

    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    mqtt_transport = args.mqtt_transport
    mqtt_host = args.mqtt_host

    mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport=mqtt_transport)

    def on_connect(_client, _userdata, _flags, reason_code, _properties):
        if reason_code != 0:
            logger.error("MQTT connection failed: %s", reason_code)
        else:
            logger.info("Connected to MQTT broker %s:%d", mqtt_host, args.mqtt_port)

    def on_disconnect(_client, _userdata, _disconnect_flags, reason_code, _properties):
        logger.warning("Disconnected from MQTT broker: %s", reason_code)

    mqttc.on_connect = on_connect
    mqttc.on_disconnect = on_disconnect

    mqttc.connect_async(mqtt_host, args.mqtt_port, 60)
    mqttc.loop_start()
    fridge_mqtt = FridgeMQTT(args.address, mqttc)

    try:
        asyncio.run(
            run(
                args.address,
                args.bind,
                args.loop,
                args.pollinterval,
                args.verbose,
                fridge_mqtt.publish_data,
                args.fridge_type,
                fridge_mqtt.publish_offline,
            )
        )
    except KeyboardInterrupt:
        sys.stderr.write("Exiting\n")
    finally:
        fridge_mqtt.publish_offline()
        mqttc.disconnect()
        mqttc.loop_stop()


if __name__ == "__main__":
    main()
