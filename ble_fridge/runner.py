"""Runner for managing the fridge BLE connection and query loop"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

from bleak import BleakError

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
            self.pollinterval + 10,
            lambda: self._set_result_if_pending(self.timeout_future),
        )
        self.stale_timer = loop.call_later(
            self.stale_timeout,
            lambda: self._set_result_if_pending(self.stale_future),
        )

    def on_response(self, data: FridgeData):
        """Handle a response from the fridge and reset timers accordingly"""
        loop = asyncio.get_event_loop()

        if self.timeout_timer is not None:
            self.timeout_timer.cancel()

        if self.timeout_future is None or self.timeout_future.done():
            self.timeout_future = loop.create_future()

        self.timeout_timer = loop.call_later(
            self.pollinterval + 10,
            lambda: self._set_result_if_pending(self.timeout_future),
        )

        if self.stale_timer is not None:
            self.stale_timer.cancel()

        if self.stale_future is None:
            self.stale_future = loop.create_future()

        if not self.stale_future.done():
            self.stale_timer = loop.call_later(
                self.stale_timeout,
                lambda: self._set_result_if_pending(self.stale_future),
            )

        self.last_data = data

    @staticmethod
    def _set_result_if_pending(future: asyncio.Future | None):
        if future is not None and not future.done():
            future.set_result(True)

    async def wait(self):
        """Wait for the timeout future to complete and reset it"""
        await self.timeout_future
        loop = asyncio.get_event_loop()
        self.timeout_future = loop.create_future()
        self.timeout_timer = loop.call_later(
            self.pollinterval + 10,
            lambda: self._set_result_if_pending(self.timeout_future),
        )

    @property
    def is_stale(self):
        """Return True if the data is considered stale"""
        return self.stale_future is not None and self.stale_future.done()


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

    logger.info("Running initial fridge query")
    try:
        await asyncio.wait_for(fridge.query(), 5)
        logger.info("Initial fridge query completed")
    except TimeoutError:
        logger.warning("Initial fridge query timed out; reconnecting")
        return

    consecutive_timeouts = 0
    while poll:
        await asyncio.sleep(pollinterval)

        logger.info("Running periodic fridge query")
        try:
            await asyncio.wait_for(fridge.query(), 5)
            consecutive_timeouts = 0
            logger.info("Periodic fridge query completed and MQTT callback dispatched")
        except TimeoutError:
            consecutive_timeouts += 1
            logger.warning(
                "Periodic fridge query timed out (%d consecutive)",
                consecutive_timeouts,
            )
            if on_timeout is not None:
                on_timeout()
            if consecutive_timeouts >= 2:
                logger.warning("Too many query timeouts; reconnecting")
                return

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

    explicit_types = {
        "alpicool",
        "brassmonkey",
        "maentum",
        "festivalplugins",
        "iceco",
        "kings",
    }

    while True:
        if fridge_type in explicit_types:
            logger.info("Using direct BLE address %s", addr)
        else:
            logger.info("Using direct BLE address for autodetect %s", addr)

        fridge_dev = addr
        logger.info("Attempting BLE connection to %s", addr)

        try:
            async with await autodetect_fridge_type(
                fridge_dev, fridge_type, verbose
            ) as fridge:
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

            await asyncio.sleep(5)

        except TimeoutError:
            logger.warning("BLE connection timed out for %s", addr)
            await asyncio.sleep(5)
        except BleakError as e:
            logger.info("Failed to connect to fridge: %s", e)
            await asyncio.sleep(5)
