"""Entry point for the fridge BLE monitor script"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from .fridge_base import FridgeData
from .runner import run

logger = logging.getLogger(__name__)


def print_fridge_data(data: FridgeData):
    """Dump a JSON representation of the fridge data to standard output"""
    print(json.dumps(data.to_dict()))


def positive_int(value: str) -> int:
    """Parse a positive integer command-line value."""

    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return parsed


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
        metavar="SECONDS",
        help="Poll interval in seconds (default: 10)",
    )

    parser.add_argument(
        "-T",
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

    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        asyncio.run(
            run(
                args.address,
                args.bind,
                args.loop,
                args.pollinterval,
                args.verbose,
                print_fridge_data,
                args.fridge_type,
            )
        )
    except KeyboardInterrupt:
        sys.stderr.write("Exiting\n")


if __name__ == "__main__":
    main()
