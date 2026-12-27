#!/usr/bin/env python3

"""fridge_mqtt.py

Monitors a given Alpicool compatible fridge and sends
status updates to an MQTT broker
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

import paho.mqtt.client as mqtt

from ble_fridge import FridgeData
from ble_fridge.runner import run


class FridgeMQTT:
    """Class to manage MQTT communication for a fridge"""

    previous_data: FridgeData | None = None
    addr: str
    mqttc: mqtt.Client

    _offline_timer: asyncio.TimerHandle | None = None

    def __init__(self, addr: str, mqttc: mqtt.Client):
        self.addr = addr
        self.mqttc = mqttc

    def publish_data(self, data: FridgeData):
        """Publish the current fridge status to the MQTT broker"""

        if self._offline_timer is not None:
            self._offline_timer.cancel()
            self._offline_timer = None

        if self.previous_data is None:
            self.mqttc.publish(f"fridge/{self.addr}/online", True)

        if self.previous_data is None or data != self.previous_data:
            info = data.to_dict()

            self.mqttc.publish(f"fridge/{self.addr}/state", info)

        self.previous_data = data
        loop = asyncio.get_event_loop()
        self._offline_timer = loop.call_later(30, self.publish_offline)

    def publish_offline(self):
        """Publish offline status to the MQTT broker"""

        self.mqttc.publish(f"fridge/{self.addr}/online", False)
        self.previous_data = None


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
        "-t",
        "--pollinterval",
        type=int,
        default=10,
        help="Poll interval in seconds (default: 10)",
    )
    parser.add_argument(
        "-f",
        "--fridge-type",
        type=str,
        default="autodetect",
        help="Fridge type: autodetect (default), alpicool/brassmonkey, or iceco/kings",
        metavar="TYPE",
        choices=["autodetect", "alpicool", "brassmonkey", "iceco", "kings"],
    )
    host_group = parser.add_mutually_exclusive_group(required=True)
    host_group.add_argument(
        "-h", "--mqtt-host", type=str, help="MQTT host name / ip address"
    )
    host_group.add_argument("-s", "--mqtt-socket", type=str, help="MQTT unix socket path")
    parser.add_argument(
        "-T",
        "--mqtt-transport",
        type=str,
        choices=["tcp", "websockets", "unix"],
        default="tcp",
        help="MQTT transport",
    )
    parser.add_argument("-p", "--mqtt-port", type=int, default=1883, help="MQTT port")

    args = parser.parse_args()

    logging.basicConfig()

    mqtt_transport = args.mqtt_transport
    mqtt_host = args.mqtt_host

    if args.mqtt_socket is not None:
        mqtt_transport = "unix"
        mqtt_host = args.mqtt_socket

    mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport=mqtt_transport)

    mqttc.connect(mqtt_host, args.mqtt_port, 60)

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
        mqttc.loop_stop()


if __name__ == "__main__":
    main()
