"""Entry point for the fridge BLE monitor script"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from bleak import BleakClient, BleakError, BleakScanner

from . import alpicool, iceco
from .fridge_base import Fridge, FridgeData

logger = logging.getLogger(__name__)


def print_fridge_data(data: FridgeData):
    """Dump a JSON representation of the fridge data to standard output"""
    print(json.dumps(data.to_dict()))


async def autodetect_fridge_type(
    client: BleakClient,
    fridge_type: str = "autodetect",
    verbose: bool = False,
) -> Fridge:
    """
    Autodetect the type of fridge based on the BLE client
    and return an instance of the appropriate fridge class
    """

    if fridge_type in ("alpicool", "brassmonkey"):
        return alpicool.AlpicoolFridge(client, verbose)
    if fridge_type in ("iceco", "kings"):
        return iceco.IcecoFridge(client, verbose)

    for _ in range(2):
        try:
            await client.connect()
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
        await client.connect()

    fridge = alpicool.AlpicoolFridge(client, verbose)

    if await fridge.try_associate():
        return fridge

    fridge = iceco.IcecoFridge(client, verbose)

    if await fridge.try_associate():
        return fridge

    raise ValueError("Failed to autodetect fridge type")


async def run(
    addr: str,
    bind: bool,
    poll: bool,
    pollinterval: int,
    verbose: bool,
    fridge_type: str = "alpicool",
):
    """Run the write-notify loop"""
    while True:
        fridge_dev = await BleakScanner.find_device_by_address(addr)

        if fridge_dev is None:
            logger.info("Fridge BLE device not found")
            continue

        logger.info("Fridge BLE device found - attempting to connect")

        try:
            async with autodetect_fridge_type(fridge_dev, fridge_type, verbose) as fridge:
                if bind and hasattr(fridge, "bind"):
                    await asyncio.wait_for(fridge.bind(), 30)

                fridge.on_query_response = print_fridge_data

                try:
                    await asyncio.wait_for(fridge.query(), 5)
                except TimeoutError:
                    pass

                if not fridge.needs_query and poll:
                    await asyncio.Future()

                while poll:
                    await asyncio.sleep(pollinterval)

                    try:
                        await asyncio.wait_for(fridge.query(), 5)
                    except TimeoutError:
                        pass

                return

        except BleakError:
            logger.info("Failed to connect to fridge")


def main():
    """fridge.py entry point when run as a script"""
    parser = argparse.ArgumentParser(
        prog="fridge.py",
        description="Fridge monitor for Alpicool / Brass Monkey fridges",
    )

    parser.add_argument("address", help="Bluetooth address of fridge")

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
        metavar="SECONDS",
        help="Poll interval in seconds (default: 10)",
    )

    parser.add_argument(
        "-T",
        "--fridge-type",
        type=str,
        default="autodetect",
        help="Fridge type: autodetect (default), alpicool/brassmonkey, or iceco/kings",
        metavar="TYPE",
        choices=["autodetect", "alpicool", "brassmonkey", "iceco", "kings"],
    )

    args = parser.parse_args()

    logging.basicConfig()

    try:
        asyncio.run(
            run(
                args.address,
                args.bind,
                args.loop,
                args.pollinterval,
                args.verbose,
                args.fridge_type,
            )
        )
    except KeyboardInterrupt:
        sys.stderr.write("Exiting\n")


if __name__ == "__main__":
    main()
