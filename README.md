Fridge monitor for Alpicool / Brass Monkey fridges

I created this primarily to log the temperature of my fridge.

## Usage
positional arguments:

address
    : Bluetooth address of fridge

options:

-b, --bind
    : Press settings button on fridge to confirm fridge selection

-l, --loop
    : Poll at regular intervals (default: query once)

-t POLLINTERVAL, --pollinterval POLLINTERVAL
    : Poll interval in seconds (default: 10)

TODO: add a protocol option to specify refrigerator protocol, auto-detecting based on manufacturer / model

## Requirements

This script uses [bleak](https://github.com/hbldh/bleak) as its bluetooth library.

As this script uses bluetooth, you will need a working bluetooth adaptor.

Platform-specific requirements are:
* Python: At least Python 3.9 (required by bleak 1.1.1, and would require some type annotation and possibly other code changes to support older versions)
* MacOS: At least 10.11 (required by bleak 1.1.1, Python 3.9)
* Windows: At least Windows 10 1709 (required by bleak 1.1.1)
* Linux Bluetooth: At least BlueZ 5.55 (required by bleak 1.1.1)
* Ubuntu: Python 3.9+ and BlueZ 5.55+ are available in Ubuntu 22.04 (Jammy Jellyfish) and later
* Debian: Python 3.9+ and BlueZ 5.55+ are available in Debian 11 (Bullseye) and later
* Fedora: Python 3.9+ and BlueZ 5.55+ have been avaiable since Fedora 33

## Background

This script was put together after capturing the bluetooth traffic between the Alpicool CAR FRIDGE FREEZER android app and the refrigerator, then extracting the javascript from version 2.0.0 of that app to determine the exact packet structure (the current at the time 2.2.9 version has the javascript compiled into Hermes bytecode).

# Alpicool / Brass Monkey fridges

The app enables notifications on characteristic 0x1236 of GATT service 0x1234, and sends commands on characteristic 0x1235 of GATT service 0x1234

Note that there is no authentication

* Pairing to the device is not required
* When pairing no pin is required
* The "bind" command is a convenience function - i.e. the fridge still accepts commands even if the "bind" command has never been issued or acknowledged

Connecting to the BLE device locks out all other clients and disables BLE advertisements until the client disconnects (though it does seem to show up after a while on the next bluetooth address as a bluetooth headset `JR-bluetooth`)

My fridge has a bluetooth device name of `WT-0001`, and the app also looks for bluetooth device names starting with `A1-`, `AK1-`, `AK2-`, or `AK3-`

## Command and notification structure:

Header:

Offset  | Length  | Description
--------|---------|------------
0x00    | 2       | Frame header (FE FE)
0x02    | 1       | Data length

Data:

Offset  | Length  | Description
--------|---------|------------
0x03    | 1       | Command / Response code
0x04    | len - 3 | Command / Response data
len + 1 | 2       | Checksum (big-endian 16-bit sum over all bytes in the packet (including header) with checksum field set to 0)

This is almost certainly a bluetooth interface to a serial interface, with command packets -> TxD and notify packets -> RxD. This could also explain why some refrigerators have split notify packets.

## Command / Response codes:

Code | Name | Description
-----|------|------------
0x00 | bind | Bind (Fridge displays APP and sends a bind response after settings button is pressed)
0x01 | query | Query current parameters and status
0x02 | setOther | Set parameters
0x04 | reset | Reset parameters
0x05 | setLeft | Set Unit 1 (Left) target temperature (command and response data is the signed 8-bit integer temperature in the configured temperature units)
0x06 | setRight | Set Unit 2 (Right) target temperature (command and response data is the signed 8-bit integer temperature in the configured temperature units)

## Fridge Query Data structure:

This structure is sent by the refrigerator controller in response to a query and setOther commands.

All temperature values are signed 8-bit integers represented in the selected temperature unit

Offset | Name | Description
-------|------|------------
0x00   | locked | Fridge controls locked (0=Unlocked, 1=Locked)
0x01   | poweredOn | Fridge switched on (0=Off, 1=On)
0x02   | runMode | Variable-speed compressor speed / mode (0=Max = full speed, 1=Eco = reduced speed)
0x03   | batSaver | Low voltage cutout level (0=Low, 1=Mid, 2=High)
0x04   | leftTarget | Unit 1 (Left) target temperature
0x05   | tempMax | Maximum selectable temperature
0x06   | tempMin | Minimum selectable temperature
0x07   | leftRetDiff | Unit 1 (Left) hysteresis
0x08   | startDelay | Start Delay (minutes)
0x09   | unit | Temperature unit (0=Celsius, 1=Fahrenheit)
0x0A   | leftTCHot | Unit 1 (Left) temperature correction when at or above -6°C
0x0B   | leftTCMid | Unit 1 (Left) temperature correction when between -12°C and -6°C
0x0C   | leftTCCold | Unit 1 (Left) temperature correction when below -12°C
0x0D   | leftTCHalt | Unit 1 (Left) temperature correction when shut down
0x0E   | leftCurrent | Unit 1 (Left) current temperature
0x0F   | batPercent | Battery charge level in percent (likely voltage-based) (can be 0x7f if unknown)
0x10   | batVolInt | Integer portion of battery voltage in volts
0x11   | batVolDec | Decimal portion of battery voltage in tenths of a volt

For dual-zone fridges:

Offset | Name | Description
-------|------|------------
0x12   | rightTarget | Unit 2 (Right) target temperature
0x13   | | Not used
0x14   | | Not used
0x15   | rightRetDiff | Unit 2 (Right) hysteresis
0x16   | rightTCHot | Unit 2 (Right) temperature correction when at or above -6°C
0x17   | rightTCMid | Unit 2 (Right) temperature correction when between -12°C and -6°C
0x18   | rightTCCold | Unit 2 (Right) temperature correction when below -12°C
0x19   | rightTCHalt | Unit 2 (Right) temperature correction when shut down
0x1A   | rightCurrent | Unit 2 (Right) current temperature
0x1B   | runningStatus | Zone the compressor is cooling: 0=Idle/off, 1=Unit 1 (Left), 2=Unit 2 (Right). Single compressor, alternates between zones.

When a zone is switched off at the panel (hold the `+` or `-` button together with the power button for ~3s), that zone's current-temperature byte reads `0x80` (-128) as an "off" sentinel: `leftCurrent` (0x0E) for Unit 1, `rightCurrent` (0x1A) for Unit 2.

## Fridge Set Data structure

This structure is sent to the refrigerator controller in the set command

All temperature values are signed 8-bit integers represented in the selected temperature unit

Offset | Name | Description
-------|------|------------
0x00   | locked | Fridge controls locked (0=Unlocked, 1=Locked)
0x01   | poweredOn | Fridge switched on (0=Off, 1=On)
0x02   | runMode | Variable-speed compressor speed / mode (0=Max = full speed, 1=Eco = reduced speed)
0x03   | batSaver | Low voltage cutout level (0=Low, 1=Mid, 2=High)
0x04   | leftTarget | Unit 1 (Left) target temperature
0x05   | tempMax | Maximum selectable temperature
0x06   | tempMin | Minimum selectable temperature
0x07   | leftRetDiff | Unit 1 (Left) hysteresis
0x08   | startDelay | Start Delay (minutes)
0x09   | unit | Temperature unit (0=Celsius, 1=Fahrenheit)
0x0A   | leftTCHot | Unit 1 (Left) temperature correction when at or above -6°C
0x0B   | leftTCMid | Unit 1 (Left) temperature correction when between -12°C and -6°C
0x0C   | leftTCCold | Unit 1 (Left) temperature correction when below -12°C
0x0D   | leftTCHalt | Unit 1 (Left) temperature correction when shut down

For dual-zone fridges:

Offset | Name | Description
-------|------|------------
0x0E   | rightTarget | Unit 2 (Right) target temperature
0x0F   | | Always zero
0x10   | | Always zero
0x11   | rightRetDiff | Unit 2 (Right) hysteresis
0x12   | rightTCHot | Unit 2 (Right) temperature correction when at or above -6°C
0x13   | rightTCMid | Unit 2 (Right) temperature correction when between -12°C and -6°C
0x14   | rightTCCold | Unit 2 (Right) temperature correction when below -12°C
0x15   | rightTCHalt | Unit 2 (Right) temperature correction when shut down
0x16   | | Always zero
0x17   | | Always zero
0x18   | | Always zero

## App Command flow

When connecting to a fridge, the app sends a bind command and waits for a bind notify message to confirm that you are connecting to the correct fridge.

```
2023-09-05 23:05:12.827173  0x1235  Write   fe fe 03 00 01 ff
2023-09-05 23:05:14.276572  0x1236  Notify  fe fe 04 00 01 02 01
```

After the fridge selection has been confirmed, the app sends a query command every 2 seconds.

```
2023-09-05 23:05:16.358755  0x1235  Write   fe fe 03 01 02 00
2023-09-05 23:05:16.455384  0x1236  Notify  fe fe 15 01 00 01 00 00 f1 14 ec 02 00 00 00 00 00 00 f3 64 0c 03 05 6c
2023-09-05 23:05:18.383106  0x1235  Write   fe fe 03 01 02 00
2023-09-05 23:05:18.466445  0x1236  Notify  fe fe 15 01 00 01 00 00 f1 14 ec 02 00 00 00 00 00 00 f3 64 0c 03 05 6c
```

Setting the target temperature in the app sends the Set Left/Right Target command with the temperature in the selected unit.

```
2023-09-05 19:49:20.487666  0x1235  Write   fe fe 03 05 ec 02 f1
2023-09-05 19:49:20.570163  0x1236  Notify  fe fe 03 05 ec 02 f1
```

Setting anything else sends a Set command with all of the unchanged values filled in from the previous Query data.

```
2023-09-05 19:54:14.152600  0x1236  Notify  fe fe 15 01 00 01 00 00 ec 14 ec 02 00 00 00 00 00 00 f7 7f 0b 01 05 83
2023-09-05 19:54:15.444012  0x1235  Write   fe fe 11 02 00 01 00 02 ec 14 ec 02 00 00 00 00 00 00 04 00
2023-09-05 19:54:15.530186  0x1236  Notify  fe fe 15 02 00 01 00 02 ec 14 ec 02 00 00 00 00 00 00 f7 7f 0b 01 05 86
2023-09-05 19:54:15.991368  0x1235  Write   fe fe 03 01 02 00
2023-09-05 19:54:16.071697  0x1236  Notify  fe fe 15 01 00 01 00 02 ec 14 ec 02 00 00 00 00 00 00 f7 7f 0b 01 05 85
```

# ICECO / Adventure Kings Navigator fridges

ICECO / Adventure Kings Navigator fridges appear to use a line-based protocol (lines ending with a linefeed, wrapped in BLE ATT write / notify).

The fridge sends a notification every 15 seconds, whenever a value changes, or after certain commands.

The fridge also stops sending notifications a few seconds after the power-off command is sent.

The fridge has the following device information:
- Manufacturer Name: "ICECO"
- Model Number: "kings"
- PnP ID:
  - Vendor ID: 0415
  - Product ID: 0308
  - Product Version: 0007
  - Modalias: bluetooth:v0415p0308d0007

The fridge exposes two services, each with 2 characteristics:

- Service: 0000fff0-0000-1000-8000-00805f9b34fb
  - Characteristic: 0000fff1-0000-1000-8000-00805f9b34fb (Write, Write No Response)
  - Characteristic: 0000fff4-0000-1000-8000-00805f9b34fb (Notify, Read)
- Service: 0000ae00-0000-1000-8000-00805f9b34fb
  - Characteristic: 0000ae01-0000-1000-8000-00805f9b34fb (Write No Response)
  - Characteristic: 0000ae02-0000-1000-8000-00805f9b34fb (Notify)

The Kings Fridge app only appears to use the first service.

## Notifications and commands

Notifications and commands consist of 2 or 3 slash-prefixed parts:
```
/S{OpCode}/{??}[/{Fields}]
```

No | Name   | Format   | Description
---|--------|----------|---------------------
1  | Opcode | `S%02X`  | `S##`, where `##` is the opcode
2  | ??     | `%d`     | Originally thought to be field count; `11` for notifications, `1` for writes
3  | Fields | `%s`     | Comma-delimited Notification fields / command arguments

When connecting to a refrigerator, the Kings Fridge app sends the following commands:
```
/SF2/1
/S00/1/-01
```

The `/SF2/1` command appears to be a filler command to ensure any partially-formed command in a serial buffer is invalidated.

In response to the second command, the fridge then sends a readings notification of the form:
```
/S00/11/1,1,1,+02,000,+02,000,1,147,2
```

In hex, these are two writes, followed by a notify:
```
2026-12-26 16:35:39.718562  0xfff4  Enable Notify
2026-12-26 16:35:39.747152  0xfff1  Write   2f 53 46 32 2f 31 0a
2026-12-26 16:35:39.899362  0xfff1  Write   2f 53 30 30 2f 31 2f 2d 30 31 0a
2026-12-26 16:35:39.950734  0xfff4  Notify  2f 53 30 30 2f 31 31 2f 31 2c 31 2c 31 2c 2b 30 32 2c 30 30 30 2c 2b 30 32 2c 30 30 30 2c 31 2c 31 34 37 2c 32 0a
```

Only the first line with a valid command in a packet is executed, and commands may not be processed if they span multiple packets.

Commands require a terminating newline to be processed.

The fridge takes up to 500ms to apply the requested change in response to a command, and any readings before that can have the old settings.

### Notify Opcode 00

Opcode 00 is used by notifications for readings.

No | Name                     | Format                                                            | Description
---|--------------------------|-------------------------------------------------------------------|------------
1  | Zones                    | `%1d`                                                             | 1 = single-zone (separator out), 2 = dual-zone (separator in)
2  | Power                    | `%1d`                                                             | 0 = Off, 1 = On
3  | Unit                     | `%1d`                                                             | 1 = Celsius, 2 = Fahrenheit
4  | Left Temp                | `%+03d` for Celsius; `%03d` for Fahrenheit                        | Temperature in selected unit
5  | Right Temp               | `%+03d` for Celsius; `%03d` for Fahrenheit; `000` for single-zone | Temperature in selected unit
6  | Left Set-Point           | `%+03d`                                                           | Temperature in Celsius
7  | Right Set-Point          | `%+03d`; `000` for single-zone                                    | Temperature in Celsius
8  | Battery Protection Level | `%1d`                                                             | 1 = Low, 2 = Mid, 3 = High
9  | Voltage                  | `%03d`                                                            | Voltage in decivolts
10 | Run mode                 | `%1d`                                                             | 1 = Eco (reduced speed), 2 = Max (full speed)

The left and right zones are based on the default lid configuration, with the right zone being on the side with the compressor. When in single-zone mode, the right zone temp and set-point return `000`, while the left zone temperature reading appears to come from the right zone temperature sensor.

The refrigerator has a magnetic sensor to detect when the zone divider is inserted.

### Command Opcodes

All observed valid commands have a single `%03d` numeric argument

Opcode | Name                 | Argument
-------|----------------------|---------
00     | Send last status     | -1
01     | Power                | 0 = Off, 1 = On
03     | Set Left             | Temperature in Celsius
04     | Set Protection Level | 1 = Low, 2 = Medium, 3 = High
05     | Set Right            | Temperature in Celsius
06     | Set Run Mode         | 1 = Eco, 2 = Max
07     | Set Unit             | 1 = Celsius, 2 = Fahrenheit

Opcode 02 was not seen in the commands issued by the Kings Fridge app. As a guess, it is probably for devices without separator detection.

Opcode 00 (Send last status) sends the last recorded status. It appears the interface relies on the fridge controller to take readings, and the fridge controller is powered off when the fridge is in the soft-off state.
