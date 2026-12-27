"""BLE fridge module providing support for Alpicool and Iceco fridges."""

from .alpicool import (
    AlpicoolFridge,
    AlpicoolFridgeCommand,
    AlpicoolFridgeData,
    AlpicoolFridgeUnitData,
)
from .autodetect import autodetect_fridge_type
from .fridge_base import (
    Fridge,
    FridgeBatterySaver,
    FridgeConnectionSettings,
    FridgeData,
    FridgeRunMode,
    FridgeTemperatureUnit,
    FridgeUnitData,
)
from .iceco import IcecoFridge
from .runner import run

__all__ = [
    "AlpicoolFridge",
    "AlpicoolFridgeCommand",
    "AlpicoolFridgeData",
    "AlpicoolFridgeUnitData",
    "Fridge",
    "FridgeBatterySaver",
    "FridgeConnectionSettings",
    "FridgeData",
    "FridgeRunMode",
    "FridgeTemperatureUnit",
    "FridgeUnitData",
    "IcecoFridge",
    "autodetect_fridge_type",
    "run",
]
