"""Autodetect fridge type based on BLE client"""

import logging

from bleak import BleakClient, BleakError

from .alpicool import AlpicoolFridge
from .fridge_base import Fridge
from .iceco import IcecoFridge

logger = logging.getLogger(__name__)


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
        return AlpicoolFridge(client, verbose)
    if fridge_type in ("iceco", "kings"):
        return IcecoFridge(client, verbose)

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

    fridge = AlpicoolFridge(client, verbose)

    if await fridge.try_associate():
        return fridge

    fridge = IcecoFridge(client, verbose)

    if await fridge.try_associate():
        return fridge

    raise ValueError("Failed to autodetect fridge type")
