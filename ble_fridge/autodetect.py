"""Autodetect fridge type based on BLE client"""

from __future__ import annotations

import asyncio
import logging

from bleak import BleakClient, BleakError
from bleak.backends.device import BLEDevice

from .alpicool import AlpicoolFridge
from .fridge_base import Fridge
from .iceco import IcecoFridge

logger = logging.getLogger(__name__)


async def autodetect_fridge_type(  # pylint: disable=too-many-branches
    client: BleakClient | BLEDevice | str,
    fridge_type: str = "autodetect",
    verbose: bool = False,
) -> Fridge:
    """
    Autodetect the type of fridge based on the BLE client
    and return an instance of the appropriate fridge class
    """

    if fridge_type in (
        "alpicool",
        "brassmonkey",
        "maentum",
        "festivalplugins",
    ):
        return AlpicoolFridge(client, verbose)
    if fridge_type in ("iceco", "kings"):
        return IcecoFridge(client, verbose)

    if not isinstance(client, BleakClient):
        client = BleakClient(client)

    try:
        for _ in range(2):
            try:
                await asyncio.wait_for(client.connect(), 20)
                break
            except BleakError as e:
                message = str(e)
                if message in (
                    "failed to discover services, device disconnected",
                    "Could not get GATT services: Unreachable",
                ):
                    logger.info("Retrying after connect failed with: %s", message)
                    continue
                raise
            except TimeoutError:
                continue
        else:
            await asyncio.wait_for(client.connect(), 20)

        if not client.is_connected:
            raise BleakError("BLE client is not connected")

        fridge = AlpicoolFridge(client, verbose)

        if await fridge.try_associate():
            return fridge

        fridge = IcecoFridge(client, verbose)

        if await fridge.try_associate():
            return fridge

        raise ValueError("Failed to autodetect fridge type")
    except Exception:  # pylint: disable=broad-exception-caught
        try:
            await client.disconnect()
        except Exception:  # pylint: disable=broad-exception-caught
            logger.debug("Failed to disconnect after autodetection error", exc_info=True)
        raise
