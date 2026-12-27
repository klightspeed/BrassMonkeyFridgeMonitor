from __future__ import annotations

import inspect
import struct
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Callable
from unittest.mock import AsyncMock, MagicMock, PropertyMock

from bleak import BleakClient, BleakError, BLEDevice
from bleak.backends.descriptor import BleakGATTDescriptor
from bleak.backends.service import (
    BleakGATTCharacteristic,
    BleakGATTService,
    BleakGATTServiceCollection,
)
from bleak.uuids import normalize_uuid_str

from ..fridge_base import FridgeConnectionSettings

UUID_GENERIC_ACCESS_PROFILE_SERVICE = normalize_uuid_str("1800")
UUID_GATT_DECL_CHARACTERISTIC = normalize_uuid_str("2803")
UUID_GATT_CONFIG_DESCRIPTOR = normalize_uuid_str("2902")
UUID_DEVICE_NAME_CHARACTERISTIC = normalize_uuid_str("2a00")
UUID_GENERIC_ATTRIBUTE_PROFILE_SERVICE = normalize_uuid_str("1801")
UUID_SERVICE_CHANGED_CHARACTERISTIC = normalize_uuid_str("2a05")
UUID_DEVICE_INFORMATION_SERVICE = normalize_uuid_str("180a")
UUID_MANUFACTURER_NAME_CHARACTERISTIC = normalize_uuid_str("2a29")
UUID_MODEL_NUMBER_CHARACTERISTIC = normalize_uuid_str("2a24")
UUID_SERIAL_NUMBER_CHARACTERISTIC = normalize_uuid_str("2a25")
UUID_HARDWARE_REVISION_CHARACTERISTIC = normalize_uuid_str("2a27")
UUID_FIRMWARE_REVISION_CHARACTERISTIC = normalize_uuid_str("2a26")
UUID_SOFTWARE_REVISION_CHARACTERISTIC = normalize_uuid_str("2a28")
UUID_REGULATORY_CERTIFICATION_DATA_LIST_CHARACTERISTIC = normalize_uuid_str("2a2a")
UUID_PNP_ID_CHARACTERISTIC = normalize_uuid_str("2a50")


@dataclass
class MockPnpID:
    vendor_id_source: int = 1
    vendor_id: int = 2
    product_id: int = 3
    product_version: int = 4


@dataclass
class MockDeviceInformation:
    manufacturer_name: str = "Mock Manufacturer"
    model_number: str = "Mock Model"
    serial_number: str = "Mock Serial"
    hardware_revision: str = "Mock Hardware"
    firmware_revision: str = "Mock Firmware"
    software_revision: str = "Mock Software"
    regulatory_certification_data_list: str = "Mock Regulatory Data"
    pnp_id: MockPnpID

    def get_characteristic_value(self, uuid: str) -> bytes | None:
        if uuid == UUID_MANUFACTURER_NAME_CHARACTERISTIC:
            return self.manufacturer_name.encode("utf-8")
        if uuid == UUID_MODEL_NUMBER_CHARACTERISTIC:
            return self.model_number.encode("utf-8")
        if uuid == UUID_SERIAL_NUMBER_CHARACTERISTIC:
            return self.serial_number.encode("utf-8")
        if uuid == UUID_HARDWARE_REVISION_CHARACTERISTIC:
            return self.hardware_revision.encode("utf-8")
        if uuid == UUID_FIRMWARE_REVISION_CHARACTERISTIC:
            return self.firmware_revision.encode("utf-8")
        if uuid == UUID_SOFTWARE_REVISION_CHARACTERISTIC:
            return self.software_revision.encode("utf-8")
        if uuid == UUID_REGULATORY_CERTIFICATION_DATA_LIST_CHARACTERISTIC:
            return self.regulatory_certification_data_list.encode("utf-8")
        if uuid == UUID_PNP_ID_CHARACTERISTIC:
            return struct.pack(
                "<BHHH",
                self.pnp_id.vendor_id_source,
                self.pnp_id.vendor_id,
                self.pnp_id.product_id,
                self.pnp_id.product_version,
            )
        return None


class MockFridgeService(ABC):
    @abstractmethod
    async def write(self, characteristic: BleakGATTCharacteristic, data: bytes) -> None:
        """
        Write data to the specified characteristic.

        :param characteristic: The GATT characteristic to write to.
        :param data: The data to write.
        """
        raise NotImplementedError()

    @abstractmethod
    async def start_notify(
        self,
        characteristic: BleakGATTCharacteristic,
        callback: Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]],
    ) -> None:
        """
        Enable or disable notifications for the specified characteristic.

        :param characteristic: The GATT characteristic to set notifications for.
        :param callback: The callback to invoke when notifications are received.
        """
        raise NotImplementedError()

    @abstractmethod
    async def stop_notify(self, characteristic: BleakGATTCharacteristic) -> None:
        """
        Disable notifications for the specified characteristic.

        :param characteristic: The GATT characteristic to stop notifications for.
        """
        raise NotImplementedError()

    @abstractmethod
    async def read(self, characteristic: BleakGATTCharacteristic) -> bytes:
        """
        Read data from the specified characteristic.

        :param characteristic: The GATT characteristic to read from.
        :return: The data read from the characteristic.
        """
        raise NotImplementedError()


def create_mock_gatt_services(
    settings: FridgeConnectionSettings,
    device_name: str,
    device_information: MockDeviceInformation | None = None,
    device_name_only: bool = False,
    config_extra_services: (
        Callable[[BleakGATTServiceCollection, int], None] | None
    ) = None,
    fridge_service_mock: MockFridgeService | None = None,
) -> BleakGATTServiceCollection:
    services = BleakGATTServiceCollection()

    # Alpicool / Brass Monkey:
    # - Handle 1: Generic Access Profile Service
    #   - Handle 2: GATT Characteristic Declaration: Device Name Characteristic (Read/Write)
    #     - Handle 3: Value: Device Name Characteristic
    # - Handle 4: Alpicool Fridge Service [0x1234]
    #   - Handle 5: GATT Characteristic Declaration: Alpicool Fridge TxD Characteristic [0x1235] (Write/Write Without Response)
    #     - Handle 6: Value: Alpicool Fridge TxD Characteristic
    #   - Handle 7: GATT Characteristic Declaration: Alpicool Fridge RxD Characteristic [0x1236] (Read/Notify)
    #     - Handle 8: Value: Alpicool Fridge RxD Characteristic
    #     - Handle 9: Client Characteristic Configuration Descriptor: Alpicool Fridge RxD Characteristic
    #
    # ICECO / Kings:
    # - Handle 1: Generic Access Profile Service
    #   - Handle 2: GATT Characteristic Declaration: Device Name Characteristic (Read/Write)
    #     - Handle 3: Value: Device Name Characteristic
    # - Handle 4: Generic Attribute Profile Service
    #   - Handle 5: GATT Characteristic Declaration: Service Changed Characteristic (Indicate)
    #     - Handle 6: Value: Service Changed Characteristic
    #   - Handle 7: Client Characteristic Configuration Descriptor: Service Changed Characteristic
    # - Handle 10: Device Information Service
    #   - Handle 11: GATT Characteristic Declaration: Manufacturer Name Characteristic (Read)
    #     - Handle 12: Value: Manufacturer Name Characteristic
    #   - Handle 13: GATT Characteristic Declaration: Model Number Characteristic (Read)
    #     - Handle 14: Value: Model Number Characteristic
    #   - Handle 15: GATT Characteristic Declaration: Serial Number Characteristic (Read)
    #     - Handle 16: Value: Serial Number Characteristic
    #   - Handle 17: GATT Characteristic Declaration: Hardware Revision Characteristic (Read)
    #     - Handle 18: Value: Hardware Revision Characteristic
    #   - Handle 19: GATT Characteristic Declaration: Firmware Revision Characteristic (Read)
    #     - Handle 20: Value: Firmware Revision Characteristic
    #   - Handle 21: GATT Characteristic Declaration: Software Revision Characteristic (Read)
    #     - Handle 22: Value: Software Revision Characteristic
    #   - Handle 23: GATT Characteristic Declaration: Regulatory Certification Data List Characteristic (Read)
    #     - Handle 24: Value: Regulatory Certification Data List Characteristic
    #   - Handle 25: GATT Characteristic Declaration: PnP ID Characteristic (Read)
    #     - Handle 26: Value: PnP ID Characteristic
    #  - Handle 64: Vendor Specific Service [0xfff0]
    #   - Handle 65: GATT Characteristic Declaration: Vendor Specific TxD Characteristic [0xfff1] (Write/Write Without Response)
    #     - Handle 66: Value: Vendor Specific TxD Characteristic
    #   - Handle 67: GATT Characteristic Declaration: Vendor Specific RxD Characteristic [0xfff4] (Read/Notify)
    #     - Handle 68: Value: Vendor Specific RxD Characteristic
    #     - Handle 69: Client Characteristic Configuration Descriptor: Vendor Specific RxD Characteristic
    access_service = BleakGATTService(None, 1, UUID_GENERIC_ACCESS_PROFILE_SERVICE)
    services.add_service(access_service)
    services.add_characteristic(
        BleakGATTCharacteristic(
            device_name.encode("utf-8"),
            3,
            UUID_DEVICE_NAME_CHARACTERISTIC,
            ["read", "write"],
            lambda: 20,
            access_service,
        )
    )

    if not device_name_only:
        attribute_service = BleakGATTService(
            None, 4, UUID_GENERIC_ATTRIBUTE_PROFILE_SERVICE
        )
        services.add_service(attribute_service)
        service_changed = BleakGATTCharacteristic(
            None,
            6,
            UUID_SERVICE_CHANGED_CHARACTERISTIC,
            ["indicate"],
            lambda: 20,
            attribute_service,
        )
        services.add_characteristic(service_changed)
        services.add_descriptor(
            BleakGATTDescriptor(None, 7, UUID_GATT_CONFIG_DESCRIPTOR, service_changed)
        )

    if device_information is not None:
        information_service = BleakGATTService(None, 10, UUID_DEVICE_INFORMATION_SERVICE)
        services.add_service(information_service)
        for handle, char_uuid in (
            (12, UUID_MANUFACTURER_NAME_CHARACTERISTIC),
            (14, UUID_MODEL_NUMBER_CHARACTERISTIC),
            (16, UUID_SERIAL_NUMBER_CHARACTERISTIC),
            (18, UUID_HARDWARE_REVISION_CHARACTERISTIC),
            (20, UUID_FIRMWARE_REVISION_CHARACTERISTIC),
            (22, UUID_SOFTWARE_REVISION_CHARACTERISTIC),
            (24, UUID_REGULATORY_CERTIFICATION_DATA_LIST_CHARACTERISTIC),
            (26, UUID_PNP_ID_CHARACTERISTIC),
        ):
            services.add_characteristic(
                BleakGATTCharacteristic(
                    device_information.get_characteristic_value(char_uuid),
                    handle,
                    char_uuid,
                    ["read"],
                    lambda: 20,
                    information_service,
                )
            )

    if device_name_only and device_information is None:
        first_user_handle = 4
    else:
        first_user_handle = 0x40

    if fridge_service_mock is not None:
        fridge_service = BleakGATTService(
            None, first_user_handle, settings.service_uuid128
        )
        services.add_service(fridge_service)
        fridge_txd = BleakGATTCharacteristic(
            fridge_service_mock,
            first_user_handle + 2,
            settings.command_uuid128,
            ["write", "write-without-response"],
            lambda: 20,
            fridge_service,
        )
        services.add_characteristic(fridge_txd)

        fridge_rxd = BleakGATTCharacteristic(
            fridge_service_mock,
            first_user_handle + 4,
            settings.notify_uuid128,
            ["read", "notify"],
            lambda: 20,
            fridge_service,
        )
        services.add_characteristic(fridge_rxd)

        first_user_handle += 6

    if config_extra_services:
        config_extra_services(services, first_user_handle)

    return services


async def read_gatt_characteristic(
    client: BleakClient, char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID
) -> bytes:
    if not client.is_connected:
        raise BleakError("Not connected")

    if isinstance(char_specifier, BleakGATTCharacteristic):
        characteristic = char_specifier
    else:
        characteristic = client.services.get_characteristic(char_specifier)

        if characteristic is None:
            raise BleakError(f"Characteristic {char_specifier} not found")

    if isinstance(characteristic.obj, MockFridgeService):
        return await characteristic.obj.read(characteristic)

    if "read" not in characteristic.properties:
        raise BleakError(f"Characteristic {characteristic.uuid} is not readable")

    if characteristic.obj is bytes:
        return characteristic.obj

    if (
        characteristic.obj is not None
        and hasattr(characteristic.obj, "read")
        and callable(characteristic.obj.read)
    ):
        if inspect.iscoroutinefunction(characteristic.obj.read):
            return await characteristic.obj.read(characteristic)
        return characteristic.obj.read(characteristic)

    if characteristic.obj is not None and hasattr(characteristic.obj, "value"):
        return characteristic.obj.value

    if characteristic.obj is not None and callable(characteristic.obj):
        if inspect.iscoroutinefunction(characteristic.obj):
            return await characteristic.obj(characteristic)
        return characteristic.obj(characteristic)

    raise BleakError(f"Characteristic {characteristic.uuid} could not be read")


async def write_gatt_characteristic(
    client: BleakClient,
    char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID,
    value: bytes,
) -> None:
    if not client.is_connected:
        raise BleakError("Not connected")

    if isinstance(char_specifier, BleakGATTCharacteristic):
        characteristic = char_specifier
    else:
        characteristic = client.services.get_characteristic(char_specifier)

        if characteristic is None:
            raise BleakError(f"Characteristic {char_specifier} not found")

    if (
        "write" not in characteristic.properties
        and "write-without-response" not in characteristic.properties
    ):
        raise BleakError(f"Characteristic {characteristic.uuid} is not writable")

    if (
        characteristic.obj is not None
        and hasattr(characteristic.obj, "write")
        and callable(characteristic.obj.write)
    ):
        if inspect.iscoroutinefunction(characteristic.obj.write):
            await characteristic.obj.write(characteristic, value)
        else:
            characteristic.obj.write(characteristic, value)
        return

    if characteristic.obj is not None and hasattr(characteristic.obj, "value"):
        characteristic.obj.value = value
        return

    if characteristic.obj is not None and callable(characteristic.obj):
        if inspect.iscoroutinefunction(characteristic.obj):
            await characteristic.obj(characteristic, value)
        else:
            characteristic.obj(characteristic, value)
        return

    characteristic.obj = value


async def start_notify(
    client: BleakClient,
    char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID,
    callback: Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]],
) -> None:
    if not client.is_connected:
        raise BleakError("Not connected")

    if isinstance(char_specifier, BleakGATTCharacteristic):
        characteristic = char_specifier
    else:
        characteristic = client.services.get_characteristic(char_specifier)

        if characteristic is None:
            raise BleakError(f"Characteristic {char_specifier} not found")

    if "notify" not in characteristic.properties:
        raise BleakError(
            f"Characteristic {characteristic.uuid} does not support notifications"
        )

    if characteristic.obj is not None and hasattr(characteristic.obj, "start_notify"):
        if inspect.iscoroutinefunction(characteristic.obj.start_notify):
            await characteristic.obj.start_notify(characteristic, callback)
        else:
            characteristic.obj.start_notify(characteristic, callback)
        return

    if characteristic.obj is not None and callable(characteristic.obj):
        if inspect.iscoroutinefunction(characteristic.obj):
            await characteristic.obj(characteristic, callback)
        else:
            characteristic.obj(characteristic, callback)
        return

    raise BleakError(
        f"Could not start notifications for characteristic {characteristic.uuid}"
    )


async def stop_notify(
    client: BleakClient,
    char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID,
) -> None:
    if not client.is_connected:
        raise BleakError("Not connected")

    if isinstance(char_specifier, BleakGATTCharacteristic):
        characteristic = char_specifier
    else:
        characteristic = client.services.get_characteristic(char_specifier)

        if characteristic is None:
            raise BleakError(f"Characteristic {char_specifier} not found")

    if "notify" not in characteristic.properties:
        raise BleakError(
            f"Characteristic {characteristic.uuid} does not support notifications"
        )

    if characteristic.obj is not None and hasattr(characteristic.obj, "stop_notify"):
        if inspect.iscoroutinefunction(characteristic.obj.stop_notify):
            await characteristic.obj.stop_notify(characteristic)
        else:
            characteristic.obj.stop_notify(characteristic)
        return

    if characteristic.obj is not None and callable(characteristic.obj):
        if inspect.iscoroutinefunction(characteristic.obj):
            await characteristic.obj(characteristic, None)
        else:
            characteristic.obj(characteristic, None)
        return

    raise BleakError(
        f"Could not stop notifications for characteristic {characteristic.uuid}"
    )


def create_mock_bleak_client(
    ble_device_or_address: BLEDevice | str,
    settings: FridgeConnectionSettings | None,
    device_name: str,
    device_information: MockDeviceInformation | None = None,
    device_name_only: bool = True,
    config_extra_services: (
        Callable[[BleakGATTServiceCollection, int], None] | None
    ) = None,
    fridge_service_mock: MockFridgeService | None = None,
):
    client = MagicMock(spec=BleakClient)
    client._address = (
        ble_device_or_address
        if isinstance(ble_device_or_address, str)
        else ble_device_or_address.address
    )
    client._name = device_name
    client._is_connected = False
    client._services = create_mock_gatt_services(
        settings,
        device_name=device_name,
        device_name_only=device_name_only,
        device_information=device_information,
        config_extra_services=config_extra_services,
        fridge_service_mock=fridge_service_mock,
    )

    async def mock_connect():
        client._is_connected = True

    async def mock_disconnect():
        client._is_connected = False

    async def mock_read_gatt_characteristic(
        char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID,
    ) -> bytes:
        return await read_gatt_characteristic(client, char_specifier)

    async def mock_write_gatt_characteristic(
        char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID, value: bytes
    ) -> None:
        await write_gatt_characteristic(client, char_specifier, value)

    async def mock_start_notify(
        char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID,
        callback: Callable[[BleakGATTCharacteristic, bytes], None | Awaitable[None]],
    ) -> None:
        await start_notify(client, char_specifier, callback)

    async def mock_stop_notify(
        char_specifier: BleakGATTCharacteristic | int | str | uuid.UUID,
    ) -> None:
        await stop_notify(client, char_specifier)

    client.services = PropertyMock(side_effect=lambda: client._services)
    client.address = PropertyMock(side_effect=lambda: client._address)
    client.name = PropertyMock(side_effect=lambda: client._name)
    client.is_connected = PropertyMock(side_effect=lambda: client._is_connected)
    client.connect = AsyncMock(side_effect=mock_connect)
    client.disconnect = AsyncMock(side_effect=mock_disconnect)
    client.read_gatt_char = AsyncMock(side_effect=mock_read_gatt_characteristic)
    client.write_gatt_char = AsyncMock(side_effect=mock_write_gatt_characteristic)
    client.start_notify = AsyncMock(side_effect=mock_start_notify)
    client.stop_notify = AsyncMock(side_effect=mock_stop_notify)
    return client
