"""Runner for managing the fridge BLE connection and query loop"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

from bleak import BleakError, BleakScanner

from .autodetect import autodetect_fridge_type
from .fridge_base import Fridge, FridgeData

logger = logging.getLogger(__name__)


class FridgeTimeout:
    """Class to hold timeout and stale futures for the fridge loop"""

    pollinterval: int
    stale_timeout: int
    timeout_future: asyncio.Future | None = None
    stale_future: asyncio.Future | None = None
    timeout_timer: asyncio.TimerHandle | None = None
    stale_timer: asyncio.TimerHandle | None = None
    last_data: FridgeData | None = None

    def __init__(self, pollinterval: int, stale_timeout: int):
        self.pollinterval = pollinterval
        self.stale_timeout = stale_timeout

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.timeout_timer is not None:
            self.timeout_timer.cancel()
        if self.stale_timer is not None:
            self.stale_timer.cancel()

    def start(self):
        """Start the timeout and stale timers"""
        loop = asyncio.get_event_loop()
        if self.timeout_timer is not None:
            self.timeout_timer.cancel()
        if self.stale_timer is not None:
            self.stale_timer.cancel()
        self.timeout_future = loop.create_future()
        self.stale_future = loop.create_future()
        self.timeout_timer = loop.call_later(
            self.pollinterval + 10, lambda: self.timeout_future.set_result(True)
        )
        self.stale_timer = loop.call_later(
            self.stale_timeout, lambda: self.stale_future.set_result(True)
        )

    def on_response(self, data: FridgeData):
        """Handle a response from the fridge and reset timers accordingly"""
        loop = asyncio.get_event_loop()

        if self.timeout_timer is not None:
            self.timeout_timer.cancel()

        if self.timeout_future is None:
            self.timeout_future = loop.create_future()

        self.timeout_timer = loop.call_later(
            self.pollinterval + 10, lambda: self.timeout_future.set_result(True)
        )

        if data != self.last_data:
            if self.stale_timer is not None:
                self.stale_timer.cancel()

            if self.stale_future is None:
                self.stale_future = loop.create_future()

            self.stale_timer = loop.call_later(
                self.stale_timeout, lambda: self.stale_future.set_result(True)
            )

        self.last_data = data

    async def wait(self):
        """Wait for the timeout future to complete and reset it"""
        await self.timeout_future
        loop = asyncio.get_event_loop()
        self.timeout_future = loop.create_future()
        self.timeout_timer = loop.call_later(
            self.pollinterval + 10, lambda: self.timeout_future.set_result(True)
        )

    @property
    def is_stale(self):
        """Return True if the data is considered stale"""
        return self.stale_future.done()


async def run_fridge_loop(
    fridge: Fridge,
    bind: bool,
    poll: bool,
    pollinterval: int,
    stale_timeout: int,
    on_query_response: Callable[[FridgeData], None],
    on_timeout: Callable[[], None] | None,
):
    """Poll the fridge at regular intervals and handle timeouts and stale data"""

    timeouts = FridgeTimeout(pollinterval, stale_timeout)

    if bind and hasattr(fridge, "bind"):
        await asyncio.wait_for(fridge.bind(), 30)

    def handle_response(data: FridgeData):
        timeouts.on_response(data)
        on_query_response(data)

    timeouts.start()

    fridge.on_query_response = handle_response

    try:
        await asyncio.wait_for(fridge.query(), 5)
    except TimeoutError:
        pass

    while poll:
        if not fridge.needs_query:
            await timeouts.wait()
        else:
            await asyncio.sleep(pollinterval)

        try:
            await asyncio.wait_for(fridge.query(), 5)
        except TimeoutError:
            if on_timeout is not None:
                on_timeout()

        if timeouts.is_stale:
            return


async def run(
    addr: str,
    bind: bool,
    poll: bool,
    pollinterval: int,
    verbose: bool,
    on_query_response: Callable[[FridgeData], None],
    fridge_type: str = "autodetect",
    on_timeout: Callable[[], None] | None = None,
    stale_timeout: int = 120,
):
    """Run the write-notify loop"""

    if stale_timeout is None:
        stale_timeout = max(pollinterval * 4 + 10, 120)

    while True:
        fridge_dev = await BleakScanner.find_device_by_address(addr)

        if fridge_dev is None:
            logger.info("Fridge BLE device not found")
            await asyncio.sleep(5)
            continue

        logger.info("Fridge BLE device found - attempting to connect")

        try:
            async with autodetect_fridge_type(fridge_dev, fridge_type, verbose) as fridge:
                await run_fridge_loop(
                    fridge,
                    bind,
                    poll,
                    pollinterval,
                    stale_timeout,
                    on_query_response,
                    on_timeout,
                )

            if not poll:
                return

        except BleakError:
            logger.info("Failed to connect to fridge")
