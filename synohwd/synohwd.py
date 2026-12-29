#!/usr/bin/python3 -I
"""synohwd — Synology NAS hardware daemon for Debian (DS920+, DS923+, DS423+, DS220+, DS918+; DS1522+, DS415+, DS2415+,
DS1019+, DS916+ wip), and the fans of an expansion unit (DX1215).

Takes over the hardware management DSM does, using the front-panel microcontroller
(uP: on the DS923+ the AMD UART at MMIO 0xFEDCA000, AMDI0020:01; on the DS920+ LPSS
UART 0, PCI 00:18.0; on the DS918+ and DS1019+ LPSS UART 1, PCI 00:18.1; on the DS916+
LPSS UART 2, PCI 00:1e.4; /dev/synology-up from the udev rules) and the drivers of the
synodeb kernel (synology_nas, leds-atmega1608 or leds-synology-lp3943, rtc-s35390a).

uP protocol (9600 8N1, ASCII):
  host -> uP   '4' power LED on   '5' blink   '6' off
               '7' status off  '8' green  '9' green blink  ':' orange  ';' orange blink
               '2' short beep  '3' long beep
               'V%02d' fan duty in %
               'D' read a current sensor -> reply 'D<digits>X'; '*' reads as '0'.
                   synohwd reports raw * 16.13 (unit unknown). It is NOT the fan
                   speed: the kernel measures that on GPIO 68/69.
               'R' microP id  -> reply framed '+<n><n bytes>' (DS923+) or 'P...' unframed (DS920+)
               't' / 'u' disable / enable fan-fail check
               'q' / 'p' power back on / stay off after an AC loss
               's' / 'r' enable / disable scheduled power-on (RTC alarm)
               'l' / 'k' keep / drop NIC power in S5 for Wake-on-LAN
               '@' 'A' 'B' USB LED on / blink / off
               'C' reboot, '1' HARD POWER OFF: sent by the kernel at the very end of
                   reboot/poweroff, like DSM. The daemon never sends them and
                   'synohwd send' only accepts a sequence of the commands above
                   (V<nn> with exactly two digits), so 'VV11' or 'LA1' are refused.
  uP -> host   '0' power button   'a' reset button   '`' USB copy button
               'f' fan failure    'g' CPU fan failure

Fans: hwmon "synology" (platform device synology-nas) exposes fan1_input /
fan2_input (rpm measured by the kernel), fan1_alarm / fan2_alarm (1 = stopped)
and pwm1, which this daemon keeps in sync with the duty it sends.
Fail-safe: fans at 99% when the CPU or a present disk/NVMe has no temperature
reading, while a fan has failed, and whenever the daemon exits or crashes.

Sub-commands:
  synohwd run            the daemon (systemd)
  synohwd status         sensors, fans, bays (from /run/synohwd/status.json)
  synohwd send CMD       raw uP command through the daemon, e.g. 'synohwd send 2'

Control socket /run/synohwd/control.sock (root only), for other programs: one JSON object
per line in each direction, schema 1.
  {"cmd": "ping"}               -> {"ok": true, "schema": 1}
  {"cmd": "status"}             -> {"ok": true, "status": <the content of status.json>}
  {"cmd": "send", "up": "2"}    -> {"ok": true}, the commands 'synohwd send' accepts
  anything else or an error     -> {"ok": false, "error": "<text>"}
The FIFO /run/synohwd/cmd (one command per line, no reply) stays for scripts.

LED brightness (models in MODEL_LED_DIMMER): DSM dims all the front-panel LEDs (power,
status, LAN, disks) with a digital potentiometer on I2C (0x2e; DS923+: the bus of the
ATmega1608, DS920+: the SMBus of the PCH), in levels 0..max: level 0 turns them all off.
led_schedule has DSM's led_brightness_schedule format: 168 characters, index
24 * weekday + hour (local time, Sunday = 0), '0' default level, '1' led_reduced_level,
'2' level 0 (off).
"""

import ctypes
import errno
import fcntl
import glob
import json
import logging
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import termios
import threading
import time
import tomllib

CONF_PATH = "/etc/synohwd.toml"
RUN_DIR = "/run/synohwd"
STATUS = f"{RUN_DIR}/status.json"
CMD_FIFO = f"{RUN_DIR}/cmd"
CTL_SOCK = f"{RUN_DIR}/control.sock"
CTL_SCHEMA = 1
# the synodeb platform driver
PLATFORM = "/sys/devices/platform/synology-nas"
SYS_BLOCK = "/sys/block"
LEDS = "/sys/class/leds"
UP_MMIO = 0xFEDCA000            # uP UART; 0xFEDC9000 is the serial console
NOTIFY = "/usr/lib/synodeb/notify"  # synodeb notifier (/etc/synodeb/notify.conf)
NOTIFY_WAIT = 30                # s a notification may delay a poweroff

TEMP_MIN, TEMP_MAX = -20, 150   # °C, readings outside are discarded
CRIT_READINGS = 2               # consecutive readings over a shutdown threshold
FAN_ALARM_CYCLES = 2            # consecutive cycles with fanN_alarm = 1
FAN_EVENT_HOLD = 60             # s a uP 'f'/'g' event keeps fan_fail set
REPLY_TIMEOUT = 0.5             # s for a 'D' / '+' reply to complete
D_MAX = 8                       # max digits in a 'D...X' reply
FRAME_MAX = 16                  # max length of a '+' frame
ID_MAX = 32                     # max length of an unframed 'R' reply (DS920+)
ID_GAP = 0.1                    # s of silence that ends an unframed 'R' reply
SEND_TRIES = 3                  # attempts for a uP write failing with EIO/EAGAIN
NVME_CLASS = "/sys/class/nvme"

# Same fan curves as DSM 7.4 for the DS923+, as
# (threshold °C, duty %); the last threshold of each list is the shutdown one.
# Other models: MODEL_FAN_TABLES.
FAN_TABLES = {
    "high": {  # DSM "cool mode"
        "disk": [(0, 50), (41, 60), (46, 70), (50, 80), (53, 99)], "disk_shutdown": 61,
        "nvme": [(0, 50), (44, 60), (52, 70), (60, 99)], "nvme_shutdown": 70,
        "cpu": [(0, 50), (68, 70), (78, 99)], "cpu_shutdown": 95,
        "nic": [(0, 50), (72, 70), (82, 99)], "nic_shutdown": 100,
    },
    "low": {  # DSM "quiet mode" (DSM default)
        "disk": [(0, 50), (46, 60), (52, 70), (55, 80), (58, 99)], "disk_shutdown": 61,
        "nvme": [(0, 50), (48, 60), (56, 70), (64, 99)], "nvme_shutdown": 70,
        "cpu": [(0, 50), (78, 70), (86, 99)], "cpu_shutdown": 95,
        "nic": [(0, 50), (78, 70), (88, 99)], "nic_shutdown": 100,
    },
}

# DS920+ (as DSM does on this model): DUAL_MODE_HIGH/LOW; no NIC sensor, so "nic" is the
# DS923+ one (it never has a reading there).
MODEL_FAN_TABLES = {
    "DS920+": {
        "high": {
            "disk": [(0, 20), (41, 30), (46, 50), (51, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (51, 50), (60, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (60, 50), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (46, 30), (51, 50), (56, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (56, 50), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (65, 50), (75, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS423+ (as DSM does on this model): DUAL_MODE_HIGH/LOW; no NIC sensor
    "DS423+": {
        "high": {
            "disk": [(0, 20), (41, 30), (46, 50), (50, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (55, 50), (60, 70), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (45, 30), (55, 50), (65, 70), (75, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (46, 30), (52, 50), (55, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (55, 50), (60, 70), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (50, 30), (60, 50), (70, 70), (80, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS220+ (as DSM does on this model): DUAL_MODE_HIGH/LOW, 10 Hz; no M.2 and no NIC sensor,
    # so "nvme" and "nic" are the DS923+ ones (they never have a reading there)
    "DS220+": {
        "high": {
            "disk": [(0, 20), (41, 30), (46, 50), (50, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["high"]["nvme"], "nvme_shutdown": FAN_TABLES["high"]["nvme_shutdown"],
            "cpu": [(0, 20), (60, 70), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (46, 30), (52, 50), (55, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["low"]["nvme"], "nvme_shutdown": FAN_TABLES["low"]["nvme_shutdown"],
            "cpu": [(0, 20), (65, 70), (75, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS918+ (as DSM does on this model): DUAL_MODE_HIGH/LOW, 90 Hz; no NIC sensor
    "DS918+": {
        "high": {
            "disk": [(0, 20), (41, 30), (46, 50), (50, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (56, 50), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (65, 50), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (46, 30), (52, 50), (55, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (56, 50), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (65, 50), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS1522+ (as DSM does on this model): DUAL_MODE_HIGH/LOW, 40 Hz, 50 % floor like the DS923+
    "DS1522+": {
        "high": {
            "disk": [(0, 50), (41, 60), (46, 70), (50, 80), (53, 99)], "disk_shutdown": 61,
            "nvme": [(0, 50), (46, 60), (55, 70), (64, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 50), (65, 60), (70, 70), (75, 80), (80, 99)], "cpu_shutdown": 95,
            "nic": [(0, 50), (75, 70), (85, 99)], "nic_shutdown": 100,
        },
        "low": {
            "disk": [(0, 50), (46, 60), (52, 70), (55, 80), (58, 99)], "disk_shutdown": 61,
            "nvme": [(0, 50), (46, 60), (55, 70), (64, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 50), (70, 60), (75, 70), (80, 80), (85, 99)], "cpu_shutdown": 95,
            "nic": [(0, 50), (75, 70), (85, 99)], "nic_shutdown": 100,
        },
    },
    # DS1019+ (as DSM does on this model): the DS918+ curves, except M.2 50 % from 54 °C in
    # DUAL_MODE_HIGH and CPU 50 % from 70 °C, 99 % from 75 °C in DUAL_MODE_LOW; no NIC sensor
    "DS1019+": {
        "high": {
            "disk": [(0, 20), (41, 30), (46, 50), (50, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (54, 50), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (65, 50), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (46, 30), (52, 50), (55, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": [(0, 20), (56, 50), (65, 99)], "nvme_shutdown": 70,
            "cpu": [(0, 20), (70, 50), (75, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS415+ (as DSM does on this model): DUAL_MODE_HIGH/LOW, 40 Hz; no M.2 and no NIC sensor, so
    # "nvme" and "nic" are the DS923+ ones (they never have a reading there)
    "DS415+": {
        "high": {
            "disk": [(0, 21), (37, 35), (41, 50), (48, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["high"]["nvme"], "nvme_shutdown": FAN_TABLES["high"]["nvme_shutdown"],
            "cpu": [(0, 21), (50, 50), (85, 99)], "cpu_shutdown": 95,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 21), (42, 35), (46, 50), (53, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["low"]["nvme"], "nvme_shutdown": FAN_TABLES["low"]["nvme_shutdown"],
            "cpu": [(0, 21), (50, 50), (85, 99)], "cpu_shutdown": 95,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS2415+ (as DSM does on this model): DUAL_MODE_HIGH/LOW, the same CPU curve in both; no M.2
    # and no NIC sensor, "nvme" and "nic" as for the DS415+
    "DS2415+": {
        "high": {
            "disk": [(0, 20), (41, 40), (45, 70), (49, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["high"]["nvme"], "nvme_shutdown": FAN_TABLES["high"]["nvme_shutdown"],
            "cpu": [(0, 20), (65, 70), (85, 99)], "cpu_shutdown": 95,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (46, 40), (50, 70), (54, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["low"]["nvme"], "nvme_shutdown": FAN_TABLES["low"]["nvme_shutdown"],
            "cpu": [(0, 20), (65, 70), (85, 99)], "cpu_shutdown": 95,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
    # DS916+, as DSM does on this model: DUAL_MODE_HIGH/LOW, the same CPU curve in both; no M.2 and
    # no NIC sensor, "nvme" and "nic" as for the DS415+
    "DS916+": {
        "high": {
            "disk": [(0, 20), (37, 30), (41, 40), (48, 70), (53, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["high"]["nvme"], "nvme_shutdown": FAN_TABLES["high"]["nvme_shutdown"],
            "cpu": [(0, 20), (65, 40), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["high"]["nic"], "nic_shutdown": FAN_TABLES["high"]["nic_shutdown"],
        },
        "low": {
            "disk": [(0, 20), (42, 30), (46, 40), (53, 70), (58, 99)], "disk_shutdown": 61,
            "nvme": FAN_TABLES["low"]["nvme"], "nvme_shutdown": FAN_TABLES["low"]["nvme_shutdown"],
            "cpu": [(0, 20), (65, 40), (70, 99)], "cpu_shutdown": 90,
            "nic": FAN_TABLES["low"]["nic"], "nic_shutdown": FAN_TABLES["low"]["nic_shutdown"],
        },
    },
}

# Bay -> (PCI function of the SATA controller, port index), per model (DMI product name).
MODEL_BAYS = {
    # bays 1-2 on the JMB585 behind 00:01.5, bays 3-4 on the FCH SATA behind 00:08.2
    "DS923+": {1: ("00:01.5", 0), 2: ("00:01.5", 1), 3: ("00:08.2", 0), 4: ("00:08.2", 1)},
    # bays 1-3 on JMB585 ports 2, 1, 0, bays 4-5 on the FCH SATA
    "DS1522+": {1: ("00:01.5", 2), 2: ("00:01.5", 1), 3: ("00:01.5", 0),
                4: ("00:08.2", 0), 5: ("00:08.2", 1)},
    # bays 1-2 on Marvell 88SE9235 ports 1, 2 (behind 00:13.0; port 3 is the eSATA),
    # bays 3-4 on the SoC SATA 00:12.0
    "DS920+": {1: ("00:13.0", 1), 2: ("00:13.0", 2), 3: ("00:12.0", 0), 4: ("00:12.0", 1)},
    # its later board revisions, see ds920_board(). r1: bay 1 on an ASMedia ASM1061, bay 2 on a
    # Marvell 88SE9170 (port 1 is the eSATA)
    "DS920+ r1": {1: ("00:13.0", 0), 2: ("00:13.1", 0), 3: ("00:12.0", 0), 4: ("00:12.0", 1)},
    # bays 1-2 on Marvell 88SE9215 ports 0, 1 (behind 00:13.0), bays 3-4 on the SoC SATA
    # 00:12.0 (DSM's sata_remap; bays 1 and 4 checked under DSM, #15)
    "DS918+": {1: ("00:13.0", 0), 2: ("00:13.0", 1), 3: ("00:12.0", 0), 4: ("00:12.0", 1)},
    # bays 1-3 on Marvell 88SE9235 ports 0, 1, 2 (behind 00:13.0; port 3 is the eSATA), bays
    # 4-5 on the SoC SATA 00:12.0 (DSM's ahci_remap; all five checked under DSM, #24)
    "DS1019+": {1: ("00:13.0", 0), 2: ("00:13.0", 1), 3: ("00:13.0", 2),
                4: ("00:12.0", 0), 5: ("00:12.0", 1)},
    # bays 1-2 on the ASMedia ASM1061 ports 0, 1 (behind 00:13.0), bays 3-4 on the SoC SATA
    "DS423+": {1: ("00:13.0", 0), 2: ("00:13.0", 1), 3: ("00:12.0", 0), 4: ("00:12.0", 1)},
    # both bays on the SoC SATA 00:12.0, bay 1 on port 1 and bay 2 on port 0
    "DS220+": {1: ("00:12.0", 1), 2: ("00:12.0", 0)},
    # bays 1-2 on the SoC SATA 00:18.0 (6 Gbps), bays 3-4 on ports 0, 1 of 00:17.0 (3 Gbps);
    # measured under DSM (#16). The SiI3132 behind 00:01.0 is not a bay
    "DS415+": {1: ("00:18.0", 0), 2: ("00:18.0", 1), 3: ("00:17.0", 0), 4: ("00:17.0", 1)},
    # four bays on each of three Marvell 88SE9215, in PCI order (behind 00:01.0, 00:02.0 and
    # 00:03.0); the 88SE9235 behind 00:04.0 is the expansion port. Bays 1 and 10 checked with a disk
    "DS2415+": {4 * c + p + 1: (root, p)
                for c, root in enumerate(("00:01.0", "00:02.0", "00:03.0")) for p in range(4)},
    # bays 1-2 on Marvell 88SE9215 ports 0, 1 (behind 00:1c.2; port 2 is the eSATA), bays 3-4
    # on the SoC SATA 00:13.0 (DSM's sata_remap; checked with a disk in each bay, #30)
    "DS916+": {1: ("00:1c.2", 0), 2: ("00:1c.2", 1), 3: ("00:13.0", 0), 4: ("00:13.0", 1)},
}
# Fans with a tachometer, per model (the kernel publishes fan1 [and fan2]). Models not listed: 2.
# DS220+: one fan; a second one read as missing would count as a fan failure every cycle.
# DS2415+: no tachometer known, a stopped fan is only reported by the microcontroller ('f').
MODEL_FANS = {"DS220+": 1, "DS2415+": 0}
# Models whose green bay LEDs are driven by the SATA controllers (link and activity), not by
# software: only the orange ones exist as LED devices.
HW_GREEN_LEDS = ("DS2415+",)
# Expansion units: hwmon "synology_<model>" of the kernel driver synology_eunit_9705. Fan level by
# the hottest disk of the unit as (threshold °C, pwm1: 64 low, 128 middle, 255 full), as DSM does
# with this unit, the same in the quiet and the cool mode. bays_per_pmp: bay = bays_per_pmp * EMID
# + SCSI channel + 1. Only units with a table here, and confirmed on hardware by the driver.
EXPANSION_UNITS = {
    "DX1215": {"disk": [(0, 64), (48, 128), (55, 255)], "disk_shutdown": 61, "bays_per_pmp": 3},
}
PWM_LOW, PWM_MIDDLE, PWM_FULL = 64, 128, 255
PWM_NAMES = {PWM_LOW: "low", PWM_MIDDLE: "middle", PWM_FULL: "full"}
HWMON = "/sys/class/hwmon"
# M.2 slot -> PCIe root port of its NVMe controller, per model (in DSM's order,
# as /usr/lib/synodeb/nvme-power-limit). The nvmeX names do not follow the slots (they can
# swap between boots). Models not listed get no slot map: better none than a wrong one.
MODEL_M2 = {
    "DS923+": {1: "00:01.2", 2: "00:01.3"},
    # as DSM does on this model
    "DS1522+": {1: "00:01.2", 2: "00:01.3"},
    "DS920+": {1: "00:14.1", 2: "00:14.0"},
    "DS423+": {1: "00:13.3", 2: "00:14.0"},
    # as DSM does on this model, measured with both slots filled (#15)
    "DS918+": {1: "00:13.1", 2: "00:13.2"},
    # as DSM does on this model, measured with both slots filled (#24)
    "DS1019+": {1: "00:14.1", 2: "00:13.2"},
}
# The RTC that powers the NAS on (its wakealarm is the scheduled power-on): the S-35390A
# (I2C client at 0x30) unless listed here by the name of its driver. DS415+: the CMOS RTC,
# whose alarm wakes the board through ACPI. DS2415+ and DS916+: the CMOS RTC is the only one under DSM
# (on the DS916+ its wake alarm is not checked yet).
MODEL_WAKE_RTC = {"DS415+": "rtc_cmos", "DS2415+": "rtc_cmos", "DS916+": "rtc_cmos"}
DMI_PRODUCT = "/sys/class/dmi/id/product_name"
BOARD = "/usr/lib/synodeb/board"
# Front-panel LED dimmer, per model, as DSM does: its I2C bus (by the name
# of a client of that bus, or by the start of the adapter name, in /sys/bus/i2c/devices), the
# address and register, the value for each level (0 = off) and the default level.
# DS923+: level 0 checked to turn all the LEDs off, level 1 to dim all of them (2026-11-08).
# DS920+: the same chip and values on the SMBus of the PCH, checked by eye on every level
# (off, two dimmed levels, full; 2026-11-16). DS918+: as DSM does on this model (the SMBus
# of the SoC, as on the DS920+), not checked on a unit. Models not listed: no dimming.
MODEL_LED_DIMMER = {
    "DS923+": {"bus_of": "atmega1608", "addr": 0x2E, "reg": 0x00,
               "levels": (0x7D, 0x49, 0x3D, 0x2E), "default": 3},
    "DS920+": {"bus_of": "SMBus I801 adapter", "addr": 0x2E, "reg": 0x00,
               "levels": (0x7D, 0x49, 0x3D, 0x2E), "default": 3},
    # DS1522+: as DSM does on this model (the ATmega1608 bus, as on the DS923+).
    # Units have the dimmer either at 0x2E or, without a register, at 0x2F: DSM uses the first
    # one that answers ("alt_addr")
    "DS1522+": {"bus_of": "atmega1608", "addr": 0x2E, "reg": 0x00,
                "alt_addr": 0x2F, "levels": (0x7D, 0x4C, 0x41, 0x30), "default": 3},
    "DS918+": {"bus_of": "SMBus I801 adapter", "addr": 0x2E, "reg": 0x00,
               "levels": (0x7D, 0x4C, 0x46, 0x40), "default": 3},
    # DS1019+: as DSM does on this model, the same as on the DS918+
    "DS1019+": {"bus_of": "SMBus I801 adapter", "addr": 0x2E, "reg": 0x00,
                "levels": (0x7D, 0x4C, 0x46, 0x40), "default": 3},
    # DS220+: as DSM does on this model (SMBus I801), the DS918+ values
    "DS220+": {"bus_of": "SMBus I801 adapter", "addr": 0x2E, "reg": 0x00,
               "levels": (0x7D, 0x4C, 0x46, 0x40), "default": 3},
    # DS916+: as DSM does on this model (SMBus I801), the DS918+ values
    "DS916+": {"bus_of": "SMBus I801 adapter", "addr": 0x2E, "reg": 0x00,
               "levels": (0x7D, 0x4C, 0x46, 0x40), "default": 3},
}

DEFAULTS = {
    "fan_mode": "low",          # low (quiet, DSM default) | high (cool) | full
    "fan_period": 20,           # s between fan adjustments (DSM period), 5..300
    "fan_min_duty": 0,          # floor for the duty from the tables, 0..99
    "hysteresis": 3,            # °C a sensor must drop below a step to slow down, 0..20
    "thermal_shutdown": True,   # power off at the DSM shutdown thresholds
    "power_button": "poweroff", # poweroff | ignore | log | command:<shell>
    "reset_button": "log",      # log | ignore | command:<shell>
    "beep_on_start": True,
    "beep_on_error": True,
    "disk_leds": True,          # green = disk present, blinks off on I/O (kernel trigger ataN)
    "led_brightness": 255,      # 1..254 dims the disk LEDs through PWM A
    "disk_standby_minutes": 0,  # >0: spin the bay disks down after this idle time (hdparm -S), max 330
    "wol": False,               # Wake-on-LAN (magic packet) on all lan* ports
    "ac_recovery": True,        # power back on after an AC loss (DSM default)
    "led_schedule": "",         # DSM led_brightness_schedule: 168 x '0' default, '1' reduced, '2' off
    "led_reduced_level": 1,     # level of '1' (0..the model's maximum, DSM led_brightness_adjusted_level)
}
LED_SCHEDULE_LEN = 7 * 24
LED_MODES = {"0": "normal", "1": "reduced", "2": "off"}

# Integer settings: (min, max), out of range values are clamped.
RANGES = {"fan_period": (5, 300), "fan_min_duty": (0, 99), "hysteresis": (0, 20),
          "led_brightness": (1, 255), "disk_standby_minutes": (0, 330),
          "led_reduced_level": (0, 7)}
# String settings: allowed values; the buttons also take "command:<shell>".
CHOICES = {"fan_mode": ("low", "high", "full"),
           "power_button": ("poweroff", "ignore", "log"), "reset_button": ("log", "ignore")}
COMMAND_KEYS = ("power_button", "reset_button")

# uP commands 'synohwd send' and the daemon may send ('1' and 'C' never)
UP_CMD = re.compile(r"(?:V\d\d|[2-9:;DRtuqpsrlk@AB])+")

log = logging.getLogger("synohwd")
DRIVETEMP = "/sys/module/drivetemp"
NO_SENSOR_LOGGED = set()      # bays already logged as having no temperature sensor


def notify(event, title, message="", priority="high", then=None, **fields):
    """Send an event through the synodeb notifier, in the background: `event` and `fields` are
    the stable code and parameters (for rynas), title and message the English text. `then`
    (argv) runs after it (at most NOTIFY_WAIT s later), so a poweroff does not cut it off."""
    argv = [NOTIFY, "-s", "hw", "-p", priority, "-e", event]
    for k, v in fields.items():
        argv += ["-v", f"{k}={v}"]
    argv += [title, message]

    def run():
        if os.access(NOTIFY, os.X_OK):
            try:
                subprocess.run(argv, timeout=NOTIFY_WAIT,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=False)
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("notify: %s", e)
        if then:
            try:
                subprocess.Popen(then)
            except OSError as e:
                log.error("%s: %s", " ".join(then), e)
    threading.Thread(target=run, daemon=True).start()


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def ds920_board(devices="/sys/bus/pci/devices"):
    """MODEL_BAYS key of this DS920+: revision r1 has a SATA controller behind 00:13.1, where
    the first one has a NIC."""
    for f in glob.glob(f"{devices}/0000:00:13.1/0000:*/class"):
        if (read(f) or "").startswith("0x0106"):
            return "DS920+ r1"
    return "DS920+"


def model_bays(product):
    """Bay map of a model; any other product gets the DS923+ one."""
    return MODEL_BAYS.get(product, MODEL_BAYS["DS923+"])


def model_fan_tables(product):
    """Fan curves of a model; any other product gets the DS923+ ones."""
    return MODEL_FAN_TABLES.get(product, FAN_TABLES)


def m2_slots(product, nvme_class=NVME_CLASS):
    """M.2 slots of a model: {slot: {present, controller, device, pci, port}} from sysfs.

    port: the PCIe root port of the slot; pci: the NVMe controller behind it; device: its
    first namespace (nvme0n1); controller: nvme0 (the key of sensors.nvme)."""
    slots = {}
    ctrls = []
    for c in sorted(glob.glob(f"{nvme_class}/nvme*")):
        name = os.path.basename(c)
        if not re.fullmatch(r"nvme\d+", name):
            continue
        ctrls.append((name, os.path.realpath(f"{c}/device")))
    for n, port in sorted(MODEL_M2.get(product, {}).items()):
        slot = {"present": False, "controller": None, "device": None, "pci": None,
                "port": f"0000:{port}"}
        for name, path in ctrls:
            parts = path.split("/")
            if f"0000:{port}" in parts[:-1]:
                ns = sorted(os.path.basename(x) for x in glob.glob(f"{nvme_class}/{name}/{name}n*")
                            if re.fullmatch(rf"{name}n\d+", os.path.basename(x)))
                slot.update(present=True, controller=name, pci=parts[-1],
                            device=ns[0] if ns else None)
                break
        slots[str(n)] = slot
    return slots


def model_name(product, board=BOARD):
    """The model: the DMI product name, or, where that is a placeholder (Avoton boards:
    MohonPeak), MODEL from the board file (/usr/lib/synodeb/board, which tells the models
    apart by their PCI devices)."""
    if product in MODEL_BAYS or not os.access(board, os.X_OK):
        return product
    try:
        out = subprocess.run([board, "MODEL"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return product
    model = out.stdout.strip()
    return model if out.returncode == 0 and model in MODEL_BAYS else product


PRODUCT = model_name(read(DMI_PRODUCT, ""))
BAYS = model_bays(ds920_board() if PRODUCT == "DS920+" else PRODUCT)
FAN_TABLES = model_fan_tables(PRODUCT)


def write(path, value):
    try:
        with open(path, "w") as f:
            f.write(str(value))
        return True
    except OSError as e:
        log.debug("write %s: %s", path, e)
        return False


def validate_conf(raw):
    """DEFAULTS overridden by the valid values of `raw`; anything else is logged."""
    conf = dict(DEFAULTS)
    for k, v in raw.items():
        if k == "led_activity_hz":
            log.info("led_activity_hz is ignored: the kernel trigger ataN blinks the LEDs")
            continue
        if k not in DEFAULTS:
            log.warning("%s: unknown setting %r ignored", CONF_PATH, k)
            continue
        d = DEFAULTS[k]
        if type(v) is not type(d):                  # also refuses true for an integer
            log.error("%s: %s = %r, %s expected, using %r", CONF_PATH, k, v,
                      type(d).__name__, d)
            continue
        if k in RANGES:
            lo, hi = RANGES[k]
            if not lo <= v <= hi:
                c = min(hi, max(lo, v))
                log.error("%s: %s = %r outside %d..%d, using %d", CONF_PATH, k, v, lo, hi, c)
                v = c
        elif k == "led_schedule" and v and (len(v) != LED_SCHEDULE_LEN or set(v) - set(LED_MODES)):
            log.error("%s: led_schedule must be empty or %d characters 0, 1 or 2 "
                      "(DSM led_brightness_schedule), using no schedule", CONF_PATH, LED_SCHEDULE_LEN)
            continue
        elif k in CHOICES and v not in CHOICES[k] \
                and not (k in COMMAND_KEYS and v.startswith("command:") and v[8:].strip()):
            log.error("%s: %s = %r not one of %s, using %r", CONF_PATH, k, v,
                      "|".join(CHOICES[k] + (("command:<shell>",) if k in COMMAND_KEYS else ())), d)
            continue
        conf[k] = v
    return conf


def load_conf():
    try:
        with open(CONF_PATH, "rb") as f:
            return validate_conf(tomllib.load(f))
    except FileNotFoundError:
        pass
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        log.error("%s: %s — using defaults", CONF_PATH, e)
    return dict(DEFAULTS)


def led_code(schedule, tm):
    """The schedule character for a time.struct_time ('0' without a schedule)."""
    if not schedule:
        return "0"
    return schedule[24 * ((tm.tm_wday + 1) % 7) + tm.tm_hour]   # tm_wday: Monday = 0


def led_level(dimmer, code, reduced):
    """Level for a schedule character: default, the reduced one (capped to the scale) or 0."""
    if code == "1":
        return min(reduced, len(dimmer["levels"]) - 1)
    return 0 if code == "2" else dimmer["default"]


def i2c_bus_of(client, devices="/sys/bus/i2c/devices"):
    """Number of the I2C adapter that has a client with this name, or whose own name starts
    with it (e.g. "SMBus I801 adapter" for "SMBus I801 adapter at 0000:00:1f.1"), or None."""
    for d in sorted(glob.glob(f"{devices}/*")):
        name, base = read(f"{d}/name"), os.path.basename(d)
        if base.startswith("i2c-") and base[4:].isdigit():
            if name and name.startswith(client):
                return int(base[4:])
            continue
        if name == client:
            parent = os.path.basename(os.path.dirname(os.path.realpath(d)))
            if parent.startswith("i2c-") and parent[4:].isdigit():
                return int(parent[4:])
    return None


class _SmbusData(ctypes.Union):
    _fields_ = [("byte", ctypes.c_uint8), ("word", ctypes.c_uint16), ("block", ctypes.c_uint8 * 34)]


class _SmbusArgs(ctypes.Structure):
    _fields_ = [("read_write", ctypes.c_uint8), ("command", ctypes.c_uint8),
                ("size", ctypes.c_uint32), ("data", ctypes.POINTER(_SmbusData))]


I2C_SLAVE, I2C_SMBUS, SMBUS_WRITE, SMBUS_BYTE, SMBUS_BYTE_DATA = 0x0703, 0x0720, 0, 1, 2


def i2c_write_byte(bus, addr, reg, value):
    """SMBus write byte data, or send byte if reg is None, through /dev/i2c-<bus> (loads
    i2c-dev if needed)."""
    dev = f"/dev/i2c-{bus}"
    if not os.path.exists(dev):
        run_quiet(["modprobe", "i2c-dev"])
    fd = os.open(dev, os.O_RDWR)
    try:
        fcntl.ioctl(fd, I2C_SLAVE, addr)
        if reg is None:
            args = _SmbusArgs(SMBUS_WRITE, value, SMBUS_BYTE, None)
        else:
            args = _SmbusArgs(SMBUS_WRITE, reg, SMBUS_BYTE_DATA, ctypes.pointer(_SmbusData(byte=value)))
        fcntl.ioctl(fd, I2C_SMBUS, args)
    finally:
        os.close(fd)


def check_cmd(cmd):
    """Accept only a sequence of known uP commands: never '1' (hard power-off) or 'C'."""
    if not cmd:
        raise ValueError("empty command")
    if UP_CMD.fullmatch(cmd):
        return
    if "1" in re.sub(r"V\d\d", "", cmd):
        raise ValueError(f"{cmd!r}: '1' is the uP hard power-off, refused")
    raise ValueError(f"{cmd!r}: not a sequence of uP commands (V<nn> or one of 2-9:;DRtuqpsrlk@AB)")


def up_tty():
    """/dev node of the uP UART (8250 port with iomem_base 0xFEDCA000)."""
    if os.path.exists("/dev/synology-up"):
        return "/dev/synology-up"
    for t in sorted(glob.glob("/sys/class/tty/ttyS*")):
        v = read(f"{t}/iomem_base")
        try:
            if v and int(v, 16) == UP_MMIO:
                return "/dev/" + os.path.basename(t)
        except ValueError:
            pass
    raise SystemExit(f"uP UART (MMIO {UP_MMIO:#x}) not found")


class Parser:
    """uP byte stream parser, matches DSM behaviour but is loss-tolerant.

    'D<digits>X', '+<n><data>' and the unframed 'P...' id (DS920+) are only parsed while the matching query is
    pending, are bounded in length and time out after REPLY_TIMEOUT: a lost 'X'
    or a garbage length byte can never swallow the bytes that follow. A byte that
    ends a reply early is handled again as an event, so '0' (power) and 'a'
    (reset) are not lost.
    """

    def __init__(self, on_event, on_reply):
        self.on_event, self.on_reply = on_event, on_reply
        self.expect, self.expect_until = None, 0.0   # pending query: 'D' or 'R'
        self.state, self.buf, self.frame_len, self.since = None, "", 0, 0.0

    def want(self, cmd, timeout):
        self.expect, self.expect_until = cmd, time.monotonic() + timeout

    def reset(self, why=None):
        if why:
            log.debug("uP reply dropped (%s): %r", why, self.buf)
        self.state, self.buf, self.frame_len = None, "", 0

    def tick(self, now):
        if self.state == "P" and now - self.since > ID_GAP:
            self.done(self.buf)
        elif self.state and now - self.since > REPLY_TIMEOUT:
            self.reset("timeout")

    def done(self, value):
        self.reset()
        self.expect = None
        self.on_reply(value)

    def feed(self, b, now):
        self.tick(now)
        if self.state == "D":                       # 'D' <digits|*> 'X'
            if b == "X":
                self.done(self.buf)
                return
            if b.isdigit() or b == "*":
                self.buf += "0" if b == "*" else b
                if len(self.buf) > D_MAX:
                    self.reset("too long")
                return
            self.reset(f"unexpected {b!r}")         # fall through: b is an event
        elif self.state == "+len":                  # '+' <len> <data>
            n = ord(b) - 48
            if 1 <= n <= FRAME_MAX:
                self.state, self.frame_len, self.buf = "+data", n, ""
                return
            self.reset(f"bad frame length {b!r}")   # fall through: b is an event
        elif self.state == "P":                     # unframed id: 'P31_1_...' (DS920+)
            # '0' and 'a' never occur in it (the uP writes '0' as '*'): they stay events
            if b not in "0a" and (b.isalnum() or b in "_*") and len(self.buf) < ID_MAX:
                self.buf += b
                self.since = now
                return
            self.done(self.buf)                     # fall through: b is an event
        elif self.state == "+data":
            self.buf += b
            if len(self.buf) >= self.frame_len:
                self.done(self.buf)
            return
        pending = self.expect if now <= self.expect_until else None
        if b == "D" and pending == "D":
            self.state, self.buf, self.since = "D", "", now
        elif b == "+" and pending == "R":
            self.state, self.since = "+len", now
        elif b == "P" and pending == "R":
            self.state, self.buf, self.since = "P", "P", now
        else:
            self.on_event(b)


class MicroP:
    def __init__(self, dev):
        self.fd = os.open(dev, os.O_RDWR | os.O_NOCTTY)
        attr = termios.tcgetattr(self.fd)
        attr[0] = 0                                   # iflag: raw
        attr[1] = 0                                   # oflag
        attr[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attr[3] = 0                                   # lflag
        attr[4] = attr[5] = termios.B9600
        attr[6][termios.VMIN] = 0
        attr[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attr)
        termios.tcflush(self.fd, termios.TCIOFLUSH)
        self.init_common()
        log.info("microP on %s", dev)

    def init_common(self):
        self.wlock = threading.Lock()
        self.qlock = threading.Lock()
        self.reply = None
        self.reply_ev = threading.Event()
        self.parser = Parser(None, self._on_reply)

    def _on_reply(self, value):
        self.reply = value
        self.reply_ev.set()

    def send(self, cmd):
        check_cmd(cmd)
        data = cmd.encode()
        with self.wlock:
            for attempt in range(1, SEND_TRIES + 1):
                try:
                    while data:
                        data = data[os.write(self.fd, data):]
                    break
                except OSError as e:
                    if e.errno not in (errno.EIO, errno.EAGAIN, errno.EINTR) \
                            or attempt == SEND_TRIES:
                        log.error("uP write %r: %s", cmd, e.strerror)
                        raise
                    log.warning("uP write %r: %s, retrying", cmd, e.strerror)
                    time.sleep(0.1 * attempt)
            time.sleep(0.05)

    def fail_safe(self):
        """Fans at full speed, without the write lock (may be called from a dying thread).
        A single short write() on a tty is not interleaved with another one."""
        try:
            os.write(self.fd, b"V99")
            log.info("fan duty 99% (fail-safe)")
        except OSError as e:
            log.error("uP write 'V99' (fail-safe): %s", e.strerror)

    def query(self, cmd, timeout=1.0):
        with self.qlock:
            self.reply_ev.clear()
            self.reply = None
            self.parser.want(cmd[0], timeout)
            self.send(cmd)
            return self.reply if self.reply_ev.wait(timeout) else None

    def reader(self, on_event):
        self.parser.on_event = on_event
        empty = 0
        while True:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            now = time.monotonic()
            if not r:
                self.parser.tick(now)
                continue
            data = os.read(self.fd, 64)
            if not data:                  # readable but nothing: hangup
                empty += 1
                if empty > 50:
                    raise OSError("uP UART: end of file")
                time.sleep(0.02)
                continue
            empty = 0
            for b in data.decode("latin-1"):
                self.parser.feed(b, now)


def hwmon_by_name(name):
    out = []
    for d in glob.glob(f"{HWMON}/hwmon*"):
        if read(f"{d}/name") == name:
            out.append(d)
    return out


def hwmon_temp(d, label=None):
    """Highest plausible temp*_input (or the one with that label) of a hwmon dir, °C."""
    best = None
    for inp in glob.glob(f"{d}/temp*_input"):
        if label and read(inp.replace("_input", "_label")) != label:
            continue
        v = read(inp)
        if v and v.lstrip("-").isdigit():
            t = int(v) / 1000
            if not TEMP_MIN <= t <= TEMP_MAX:
                log.debug("%s: implausible %s °C ignored", inp, t)
                continue
            best = t if best is None else max(best, t)
    return best


def bay_disks():
    """{bay: ('sdX', N)} following the ATA port topology of the model; N is the libata
    port number (sysfs .../ataN/, also the name of its LED trigger "ataN")."""
    found = {}
    for blk in glob.glob(f"{SYS_BLOCK}/sd*"):
        path = os.path.realpath(f"{blk}/device")
        # the ataN directory may sit right under the controller's PCI function (DS920+
        # SoC SATA) or further down (behind a bridge)
        m = re.search(r"/(0000:[0-9a-f:.]+)/(?:.*/)?ata(\d+)/", path)
        if not m:
            continue
        ata = int(m.group(2))
        for bay, (root, port) in BAYS.items():
            if f"/0000:{root}/" not in path:
                continue
            ctrl = path.split(f"/ata{ata}/")[0]
            ports = sorted(int(os.path.basename(p)[3:]) for p in glob.glob(f"{ctrl}/ata*")
                           if os.path.basename(p)[3:].isdigit())
            if ata in ports and ports.index(ata) == port:
                found[bay] = (os.path.basename(blk), ata)
    return found


def bay_block_devices():
    """{bay: 'sdX'}"""
    return {bay: dev for bay, (dev, _) in bay_disks().items()}


def led_target(present, dev, ata, dev_state):
    """What a bay's LEDs should show: (green trigger, green brightness, orange brightness).

    trigger "ataN": the kernel keeps the green LED on and blinks it off on every completed
    ATA command of that port (CONFIG_ATA_LEDS); "none" = fixed brightness.
    """
    if not present:
        return ("none", 0, 0)                    # empty bay
    if not dev:
        return ("none", 1, 0)                    # disk present, not yet probed: green steady
    if dev_state not in (None, "running"):
        return ("none", 0, 1)                    # error: orange
    return (f"ata{ata}" if ata is not None else "none", 1, 0)


def disk_asleep(dev):
    """True if hdparm -C (CHECK POWER MODE, does not spin up) says standby/sleeping.

    None when it cannot tell (no hdparm, error): the caller reads the disk anyway.
    """
    if not shutil.which("hdparm"):
        return None
    try:
        r = subprocess.run(["hdparm", "-C", f"/dev/{dev}"], capture_output=True,
                           text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"drive state is:\s*(\S+)", r.stdout)
    if not m:
        return None
    return m.group(1) in ("standby", "sleeping")


def disk_temps(disks, last_disk):
    """({key: °C or None}, [keys asleep]) of {key: 'sdX'}. A spun-down disk keeps its last known
    value (no wake-up); None = awake without a reading. last_disk is updated."""
    temps, asleep, nosensor = {}, [], []
    for key, dev in disks.items():
        if disk_asleep(dev):
            asleep.append(key)
            if last_disk.get(key) is not None:
                temps[key] = last_disk[key]
            continue
        hw = glob.glob(f"{SYS_BLOCK}/{dev}/device/hwmon/hwmon*")       # drivetemp
        if not hw and key not in last_disk:
            nosensor.append(key)                # never had a sensor (SSD without SCT...)
            continue
        temps[key] = None                       # sensor gone or unreadable (fail-safe)
        for d in hw:
            t = hwmon_temp(d)
            temps[key] = t
            if t is not None:
                last_disk[key] = t
    # a disk drivetemp does not support is left out (the other sensors drive the fans), but
    # without the drivetemp module every awake disk counts as unread
    if nosensor and not os.path.isdir(DRIVETEMP):
        for key in nosensor:
            temps[key] = None
    else:
        for key in nosensor:
            if key not in NO_SENSOR_LOGGED:
                NO_SENSOR_LOGGED.add(key)
                log.info("%s: no temperature sensor (drivetemp), not counted for the fans", key)
    return temps, asleep


def expansion_units():
    """[{key, model, dir, disks: {bay: 'sdX'}}] of the expansion units whose fans synohwd sets."""
    units = []
    for d in sorted(glob.glob(f"{HWMON}/hwmon*")):
        model = read(f"{d}/unit_name")
        spec = EXPANSION_UNITS.get(model)
        if not spec or read(f"{d}/name") != f"synology_{model.lower()}" or read(f"{d}/confirmed") != "1":
            continue
        emid = {int(a): int(e) for a, e in re.findall(r"^ata(\d+) (\d+)$", read(f"{d}/pmps", ""), re.M)}
        if not emid:
            continue
        disks = {}
        for blk in glob.glob(f"{SYS_BLOCK}/sd*"):
            m = re.search(r"/ata(\d+)/(?:.*/)?target\d+:(\d+):\d+/", os.path.realpath(f"{blk}/device") + "/")
            if m and int(m.group(1)) in emid and int(m.group(2)) < spec["bays_per_pmp"]:
                bay = spec["bays_per_pmp"] * emid[int(m.group(1))] + int(m.group(2)) + 1
                disks[bay] = os.path.basename(blk)
        units.append({"key": f"{model} on ata{min(emid)}", "model": model, "dir": d,
                      "disks": dict(sorted(disks.items()))})
    return units


def expansion_level(fan, unit, temps, asleep, alarm):
    """(pwm1, why, critical reason or None) for one expansion unit. alarm: a fan alarm is set or
    cannot be read. The fans are never stopped."""
    spec = EXPANSION_UNITS[unit["model"]]
    known = [t for t in temps.values() if t is not None]
    pwm, why, critical = PWM_MIDDLE, "no disk temperature", None
    if known:
        pwm, why = fan.step(unit["key"], max(known), spec["disk"]), "disk temperature"
        if max(known) >= spec["disk_shutdown"]:
            critical = f"{unit['model']} disk {max(known):.0f}°C >= {spec['disk_shutdown']}°C"
    elif asleep:
        pwm, why = PWM_LOW, "disks asleep"
    if None in temps.values() and pwm < PWM_MIDDLE:
        pwm, why = PWM_MIDDLE, "a disk without a reading"
    if alarm:
        pwm, why = PWM_FULL, "fan alarm"
    elif fan.conf["fan_mode"] == "full":
        pwm, why = PWM_FULL, "fan_mode full"
    return pwm, why, critical


def sensors(bays, last_disk=None):
    """Temperatures; a spun-down bay disk keeps its last known value (no wake-up)."""
    last_disk = {} if last_disk is None else last_disk
    s = {"cpu": None, "disk": {}, "nvme": {}, "nic": {}, "asleep": []}
    for d in hwmon_by_name("k10temp"):            # AMD (r1000)
        t = hwmon_temp(d, "Tctl")
        s["cpu"] = hwmon_temp(d) if t is None else t
    for d in hwmon_by_name("coretemp"):           # Intel (geminilake): the package sensor
        t = hwmon_temp(d, "Package id 0")
        s["cpu"] = hwmon_temp(d) if t is None else t
    s["disk"], s["asleep"] = disk_temps({f"bay{b}": dev for b, dev in bays.items()}, last_disk)
    nvme_hw = hwmon_by_name("nvme")
    for d in nvme_hw:
        dev = os.path.basename(os.path.realpath(f"{d}/device"))
        t = hwmon_temp(d, "Composite")
        s["nvme"][dev] = hwmon_temp(d) if t is None else t
    # a controller without its hwmon has no reading (fail-safe)
    ctrls = sorted(os.path.basename(c) for c in glob.glob(f"{NVME_CLASS}/nvme*"))
    for c in [c for c in ctrls if c not in s["nvme"]][:max(0, len(ctrls) - len(nvme_hw))]:
        s["nvme"][c] = None
    for name in ("atlantic", "aqc", "r8169"):
        for d in hwmon_by_name(name):
            dev = os.path.basename(os.path.realpath(f"{d}/device"))
            t = hwmon_temp(d)
            if t is not None:
                s["nic"][dev] = t
    return s


class Fan:
    def __init__(self, conf):
        self.conf = conf
        self.level = {}   # sensor class -> current step index (for hysteresis)
        self.missing = frozenset()   # sensors without a reading, logged on change
        self.failed = False

    def step(self, cls, temp, table):
        idx = 0
        for i, (thr, _) in enumerate(table):
            if temp >= thr:
                idx = i
        cur = self.level.get(cls, 0)
        # slow down only past each step's threshold minus the hysteresis margin
        if idx < cur:
            for i in range(min(cur, len(table) - 1), idx, -1):
                if temp > table[i][0] - self.conf["hysteresis"]:
                    idx = i
                    break
        self.level[cls] = idx
        return table[idx][1]

    def duty(self, s, fan_fail=False):
        """(duty %, critical reason or None). 99 in "full" mode, while a fan has failed
        and when the CPU or a present disk/NVMe has no reading."""
        t = FAN_TABLES.get(self.conf["fan_mode"], FAN_TABLES["low"])
        duty, critical = self.conf["fan_min_duty"], None
        groups = {
            "disk": [v for v in s["disk"].values() if v is not None],
            "nvme": [v for v in s["nvme"].values() if v is not None],
            "cpu": [s["cpu"]] if s["cpu"] is not None else [],
            "nic": [v for v in s["nic"].values() if v is not None],
        }
        for cls, temps in groups.items():
            if not temps:
                continue
            hot = max(temps)
            duty = max(duty, self.step(cls, hot, t[cls]))
            if hot >= t[f"{cls}_shutdown"]:
                critical = f"{cls} {hot:.0f}°C >= {t[cls + '_shutdown']}°C"
        missing = frozenset((["cpu"] if s["cpu"] is None else [])
                            + [f"{cls} {k}" for cls in ("disk", "nvme")
                               for k, v in s[cls].items() if v is None])
        if missing != self.missing:
            if missing:
                log.warning("no temperature reading from %s: fans at 99%%",
                            ", ".join(sorted(missing)))
            else:
                log.info("all temperature sensors readable again")
            self.missing = missing
        if fan_fail and not self.failed:
            log.warning("fan failure: fans at 99% while it lasts")
        self.failed = fan_fail
        if self.conf["fan_mode"] == "full" or missing or fan_fail:
            duty = 99
        return min(duty, 99), critical


class Thermal:
    """Shutdown only when a threshold is exceeded in CRIT_READINGS readings in a row."""

    def __init__(self):
        self.streak = 0

    def update(self, critical):
        self.streak = self.streak + 1 if critical else 0
        return self.streak >= CRIT_READINGS


class FanHealth:
    """fan_fail from the kernel alarms (2 cycles in a row; None = unreadable tach counts
    too) and the uP 'f'/'g' events."""

    def __init__(self):
        self.streak = 0
        self.last_event = None

    def event(self, now):
        self.last_event = now

    def update(self, alarms, now):
        self.streak = self.streak + 1 if any(a != 0 for a in alarms) else 0
        recent = self.last_event is not None and now - self.last_event < FAN_EVENT_HOLD
        return self.streak >= FAN_ALARM_CYCLES or recent


def synology_hwmon():
    return sorted(glob.glob(f"{PLATFORM}/hwmon/hwmon*"))


def int_or_none(v):
    return int(v) if v is not None and v.lstrip("-").isdigit() else None


def fans_of(hwmons, count=2):
    """The model's fans (count, MODEL_FANS) of each hwmon dir, always: an unreadable tach (attribute missing = no
    tach GPIO/IRQ, ENODATA = not measured yet after probe) gives alarm None, which
    FanHealth counts as a failure only once it lasts FAN_ALARM_CYCLES cycles."""
    return [{"fan": n, "rpm": int_or_none(read(f"{d}/fan{n}_input")),
             "alarm": int_or_none(read(f"{d}/fan{n}_alarm"))}
            for d in hwmons for n in range(1, count + 1)]


class Daemon:
    def __init__(self):
        self.conf = load_conf()
        self.up = MicroP(up_tty())
        self.fan = Fan(self.conf)
        self.thermal = Thermal()
        self.fan_health = FanHealth()
        self.exp_health = {}                    # expansion unit -> FanHealth
        self.exp_seen = {}                      # expansion unit -> what was last logged
        self.state = {"fan_duty": None, "fans": [], "fan_fail": False, "expansion": [],
                      "up_current": None, "status_led": None, "events": []}
        self.dimmer = MODEL_LED_DIMMER.get(PRODUCT)
        d = self.dimmer
        self.state.update({"led_schedule_supported": bool(d), "led_level_min": 0 if d else None,
                           "led_level_max": len(d["levels"]) - 1 if d else None,
                           "led_level_default": d["default"] if d else None,
                           "led_level_now": None, "led_mode_now": None})
        self.bays = {}
        self.last_disk = {}
        self.stop = threading.Event()
        self.last_power_press = 0
        self.shutting_down = False

    def event(self, b):
        if b == "0":
            now = time.monotonic()
            if now - self.last_power_press < 2:
                return
            self.last_power_press = now
            self.note("power button")
            self.button(self.conf["power_button"], ["systemctl", "poweroff"], "power button")
        elif b == "a":
            self.note("reset button")
            self.button(self.conf["reset_button"], None)
        elif b == "`":
            self.note("usb copy button")
        elif b in ("f", "g"):
            self.note("fan failure" if b == "f" else "cpu fan failure")
            if not self.state["fan_fail"]:
                notify("fan_failure", "fan failure", "reported by the microcontroller "
                       f"({'fan' if b == 'f' else 'CPU fan'})", "urgent",
                       source="microcontroller", fan="fan" if b == "f" else "cpu_fan")
            self.fan_health.event(time.monotonic())
            self.state["fan_fail"] = True
            if self.conf["beep_on_error"]:
                self.up.send("3")
        elif b.strip():
            log.debug("uP byte %r", b)

    def button(self, action, default_cmd, name=None):
        if action == "ignore" or action == "log":
            return
        if action.startswith("command:"):
            try:
                subprocess.Popen(action[8:], shell=True)
            except OSError as e:
                log.error("%s: %s", action, e)
        elif default_cmd:
            self.up.send("3")          # long beep, as DSM on the power button
            self.up.send("5")          # power LED blinks while shutting down
            notify("shutdown", f"shutdown: {name}", f"{name}: {' '.join(default_cmd)}", "high",
                   then=default_cmd, button=name.replace(" ", "_"),
                   command=" ".join(default_cmd))

    def note(self, what):
        log.info("event: %s", what)
        self.state["events"] = (self.state["events"] + [[time.strftime("%F %T"), what]])[-20:]

    def raid_degraded(self):
        md = read("/proc/mdstat", "")
        return bool(re.search(r"\[[U_]*_[U_]*\]", md))

    def set_status(self, code):
        if self.state["status_led"] != code:
            self.up.send(code)
            self.state["status_led"] = code

    def publish_pwm(self):
        if self.state["fan_duty"] is None:
            return
        for d in synology_hwmon():
            write(f"{d}/pwm1", round(self.state["fan_duty"] * 255 / 99))

    def read_fans(self):
        """[{fan, rpm, alarm}] from hwmon "synology" (tach GPIO 68/69, measured by the kernel)."""
        return fans_of(synology_hwmon(), MODEL_FANS.get(PRODUCT, 2))

    def read_current(self):
        r = self.up.query("D")
        if r and r.isdigit():
            # raw * 16.13, unit unknown
            v = int(r)
            self.state["up_current"] = 16 * v + 13 * v // 100

    def update_fan_fail(self):
        fans = self.read_fans()
        self.state["fans"] = fans
        was = self.state["fan_fail"]
        fail = self.fan_health.update([f["alarm"] for f in fans], time.monotonic())
        if fail and not was:
            self.note("fan stopped or unreadable (hwmon)")
            rpm = ", ".join(f"fan{f['fan']} {'?' if f['rpm'] is None else f['rpm']} rpm"
                            for f in fans)
            notify("fan_failure", "fan failure", f"fan stopped or unreadable (hwmon): {rpm}",
                   "urgent", source="hwmon", fans=rpm)
            if self.conf["beep_on_error"]:
                self.up.send("3")
        elif was and not fail:
            self.note("fans ok")
            notify("fans_ok", "fans ok again", "", "normal")
        self.state["fan_fail"] = fail

    def expansion_step(self):
        """Fans of the expansion units; returns a critical reason (a disk too hot) or None. The
        level is read back from the unit, so a unit that comes back is set again."""
        critical, shown = None, []
        for u in expansion_units():
            key, d = u["key"], u["dir"]
            names = {f"{key} bay{b}": dev for b, dev in u["disks"].items()}
            temps, asleep = disk_temps(names, self.last_disk)
            alarms = [int_or_none(read(f"{d}/{os.path.basename(p)}"))
                      for p in sorted(glob.glob(f"{d}/fan*_alarm"))]
            now = int_or_none(read(f"{d}/pwm1"))
            answers = now is not None
            pwm, why, crit = expansion_level(self.fan, u, temps, asleep, any(a != 0 for a in alarms))
            critical = critical or crit
            if answers and now != pwm:
                if write(f"{d}/pwm1", pwm):
                    log.info("%s: fans %s (%s)", key, PWM_NAMES[pwm], why)
                    now = pwm
                elif self.exp_seen.get(key) != "write":
                    log.warning("%s: the fan level cannot be set", key)
                    self.exp_seen[key] = "write"
            if answers and now == pwm:
                self.exp_seen.pop(key, None)
            elif not answers and self.exp_seen.get(key) != "silent":
                self.note(f"{key}: does not answer")
                self.exp_seen[key] = "silent"
            health = self.exp_health.setdefault(key, FanHealth())
            was = getattr(health, "failed", False)
            health.failed = answers and health.update(alarms, time.monotonic())
            if health.failed and not was:
                self.note(f"{key}: fan alarm")
                notify("fan_failure", f"{u['model']}: fan failure", "fan alarm of the expansion unit, "
                       "its fans are at full speed", "urgent", source="expansion", fan=u["model"])
                if self.conf["beep_on_error"]:
                    self.up.send("3")
            elif was and answers and not health.failed:
                self.note(f"{key}: fans ok")
                notify("fans_ok", f"{u['model']}: fans ok again", "", "normal")
            shown.append({"model": u["model"], "unit": key, "answers": answers, "pwm": now,
                          "why": why, "fan_alarm": health.failed,
                          "bays": {b: {"device": dev, "temp": temps.get(f"{key} bay{b}"),
                                       "asleep": f"{key} bay{b}" in asleep}
                                   for b, dev in u["disks"].items()}})
        self.state["expansion"] = shown
        return critical

    def expansion_release(self):
        """Nobody sets the expansion fans after synohwd: full speed, or middle when the NAS is
        going down (the unit has its own power supply and stays on, its disks idle)."""
        try:
            r = subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True,
                               timeout=5, check=False)
            down = r.stdout.strip() == "stopping"
        except (OSError, subprocess.SubprocessError):
            down = False
        for u in expansion_units():
            pwm = PWM_MIDDLE if down else PWM_FULL
            if write(f"{u['dir']}/pwm1", pwm):
                log.info("%s: fans %s (synohwd stops)", u["key"], PWM_NAMES[pwm])
            else:
                log.error("%s: the fan level cannot be set", u["key"])

    def control_loop(self):
        while not self.stop.is_set():
            self.bays = bay_block_devices()
            s = sensors(self.bays, self.last_disk)
            self.update_fan_fail()
            duty, critical = self.fan.duty(s, self.state["fan_fail"])
            if duty != self.state["fan_duty"]:
                self.up.send(f"V{duty:02d}")
                log.info("fan duty %d%%", duty)
                self.state["fan_duty"] = duty
            self.publish_pwm()
            critical = self.expansion_step() or critical
            self.read_current()
            problem = self.state["fan_fail"] or self.raid_degraded() \
                or any(u["fan_alarm"] for u in self.state["expansion"])
            self.set_status(";" if problem else "8")
            if critical:
                log.warning("over the shutdown threshold: %s", critical)
            if self.thermal.update(critical) and self.conf["thermal_shutdown"] \
                    and not self.shutting_down:
                self.shutting_down = True
                self.note(f"thermal shutdown: {critical}")
                self.up.send("3")
                notify("thermal_shutdown", "thermal shutdown", critical, "urgent",
                       then=["systemctl", "poweroff"], reason=critical)
            self.write_status(s)
            self.stop.wait(self.conf["fan_period"])

    def write_status(self, s):
        bays = {}
        for n in sorted(BAYS):
            # no bayN_present without a presence pin (DS415+ bay 4, DS2415+): a disk found there is
            # present; no bayN_power without a power switch (DS2415+): on with a disk, else not known
            power = read(f"{PLATFORM}/bay{n}_power")
            bays[n] = {"present": read(f"{PLATFORM}/bay{n}_present") == "1" or bool(self.bays.get(n)),
                       "power": (True if self.bays.get(n) else None) if power is None else power == "1",
                       "device": self.bays.get(n)}
        data = {"model": PRODUCT, "time": time.strftime("%F %T"), "epoch": int(time.time()),
                "period": self.conf["fan_period"], "sensors": s, "bays": bays,
                "m2": m2_slots(PRODUCT), **self.state}
        tmp = STATUS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, STATUS)

    def apply_standby(self):
        minutes = int(self.conf["disk_standby_minutes"])
        if minutes <= 0:
            return
        # hdparm -S: 1..240 = n*5 s, 241..251 = (n-240)*30 min
        val = min(240, minutes * 12) if minutes <= 20 else min(251, 240 + -(-minutes // 30))
        for dev in bay_block_devices().values():
            if run_quiet(["hdparm", "-q", "-S", str(val), f"/dev/{dev}"]):
                log.info("standby %s after %d min", dev, minutes)

    def apply_wol(self):
        """WOL on or off on every lan* port: off too, the firmware may leave it on."""
        mode = "g" if self.conf["wol"] else "d"
        for n in glob.glob("/sys/class/net/lan*"):
            run_quiet(["ethtool", "-s", os.path.basename(n), "wol", mode])

    def ac_recovery_cmd(self):
        return "q" if self.conf["ac_recovery"] else "p"

    def prepare_poweroff(self):
        """Tell the uP what may wake the NAS once it is off (like DSM does)."""
        alarm = False
        wake_rtc = MODEL_WAKE_RTC.get(PRODUCT)
        for rtc in glob.glob("/sys/class/rtc/rtc*"):
            if wake_rtc:
                ours = read(f"{rtc}/name", "").split()[:1] == [wake_rtc]
            else:   # S-35390A
                ours = os.path.basename(os.path.realpath(f"{rtc}/device")).endswith("-0030")
            if ours:
                alarm = bool(read(f"{rtc}/wakealarm"))
        self.up.send("s" if alarm else "r")
        self.up.send("l" if self.conf["wol"] else "k")
        self.up.send(self.ac_recovery_cmd())
        log.info("power-off: scheduled power-on %s, WOL %s, AC recovery %s",
                 alarm, self.conf["wol"], self.conf["ac_recovery"])

    def led(self, bay, color, value):
        return write(f"{LEDS}/syno:{color}:disk{bay}/brightness", value)

    def apply_led(self, bay, target, on):
        """Set one bay; False if a write failed. The trigger is written before the
        brightness: writing 0 to 'brightness' detaches any trigger (Linux LED class), a
        non-zero value keeps it, so dimming (led_brightness < 255) also works with the
        activity trigger."""
        trig, green, orange = target
        if PRODUCT in HW_GREEN_LEDS:
            return self.led(bay, "orange", on if orange else 0)
        g = f"{LEDS}/syno:green:disk{bay}"
        if trig != "none" and trig not in read(f"{g}/trigger", "").replace("[", " ").replace("]", " ").split():
            log.warning("LED trigger %s missing (kernel without CONFIG_ATA_LEDS?): "
                        "bay %d green steady", trig, bay)
            trig = "none"
        ok = write(f"{g}/trigger", trig)
        if trig == "none" or on != 255:
            ok = self.led(bay, "green", on if green else 0) and ok
        return self.led(bay, "orange", on if orange else 0) and ok

    def led_step(self, shown, on):
        """A bay is set again only when its target changes, or until it was set: the LEDs
        may appear after synohwd starts (their I2C bus driver loaded late)."""
        disks = bay_disks()
        for bay in sorted(BAYS):
            dev, ata = disks.get(bay, (None, None))
            present = read(f"{PLATFORM}/bay{bay}_present") == "1" or dev is not None
            st = read(f"{SYS_BLOCK}/{dev}/device/state") if dev else None
            target = led_target(present, dev, ata, st)
            if shown.get(bay) != target:
                if self.apply_led(bay, target, on):
                    shown[bay] = target
                else:
                    shown.pop(bay, None)

    def led_loop(self):
        """Disk LEDs at 1 Hz: the I/O blinking is done by the kernel (trigger ataN)."""
        on = self.conf["led_brightness"]
        shown = {}
        while not self.stop.is_set():
            self.led_step(shown, on)
            self.stop.wait(1)

    def dimmer_step(self, tm):
        """Set the front-panel LED level the schedule wants for this time, if it changed."""
        code = led_code(self.conf["led_schedule"], tm)
        level = led_level(self.dimmer, code, self.conf["led_reduced_level"])
        if level == self.state["led_level_now"]:
            return
        bus = i2c_bus_of(self.dimmer["bus_of"])
        if bus is None:
            raise OSError(f"no I2C bus with {self.dimmer['bus_of']}")
        value = self.dimmer["levels"][level]
        try:
            i2c_write_byte(bus, self.dimmer["addr"], self.dimmer["reg"], value)
        except OSError:
            if "alt_addr" not in self.dimmer:
                raise
            i2c_write_byte(bus, self.dimmer["alt_addr"], None, value)
        log.info("front-panel LEDs: level %d (%s)", level, LED_MODES[code])
        self.state["led_level_now"], self.state["led_mode_now"] = level, LED_MODES[code]

    def dimmer_loop(self):
        """Front-panel LED level every 20 s from the local time: follows the hour, a
        resume, a time zone or clock change without hooks. A failed write is retried."""
        failed = False
        while not self.stop.is_set():
            try:
                self.dimmer_step(time.localtime())
                failed = False
            except OSError as e:
                if not failed:
                    log.error("front-panel LED brightness: %s", e)
                failed = True
            self.stop.wait(20)

    def cmd_loop(self):
        try:
            os.mkfifo(CMD_FIFO, 0o600)
        except FileExistsError:
            pass
        # O_RDWR: the daemon is a writer too, so the FIFO never hits EOF and
        # 'synohwd send' (O_NONBLOCK) only gets ENXIO when the daemon is gone
        fd = os.open(CMD_FIFO, os.O_RDWR)
        buf = b""
        while not self.stop.is_set():
            r, _, _ = select.select([fd], [], [], 1.0)
            if not r:
                continue
            buf += os.read(fd, 256)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                cmd = line.decode("latin-1").strip()
                if not cmd:
                    continue
                try:
                    self.up.send(cmd)
                    log.info("sent %r", cmd)
                except ValueError as e:
                    log.warning("%s", e)
            buf = buf[-256:]

    def ctl_request(self, line):
        """One control socket request (a JSON line) -> the reply object."""
        try:
            req = json.loads(line)
        except ValueError as e:
            return {"ok": False, "error": f"not JSON: {e}"}
        if not isinstance(req, dict):
            return {"ok": False, "error": "not a JSON object"}
        cmd = req.get("cmd")
        if cmd == "ping":
            return {"ok": True, "schema": CTL_SCHEMA}
        if cmd == "status":
            try:
                with open(STATUS) as f:
                    return {"ok": True, "status": json.load(f)}
            except (OSError, ValueError) as e:
                return {"ok": False, "error": f"no status yet: {e}"}
        if cmd == "send":
            up = req.get("up")
            if not isinstance(up, str):
                return {"ok": False, "error": "send: 'up' must be a string"}
            try:
                self.up.send(up)
            except ValueError as e:
                return {"ok": False, "error": str(e)}
            except OSError as e:
                return {"ok": False, "error": f"uP write: {e.strerror}"}
            log.info("sent %r (control socket)", up)
            return {"ok": True}
        return {"ok": False, "error": f"unknown cmd {cmd!r}"}

    def ctl_conn(self, conn):
        """A control socket client: requests until it closes, idle 30 s, lines of 4 KB."""
        with conn:
            conn.settimeout(30)
            buf = b""
            try:
                while not self.stop.is_set():
                    data = conn.recv(4096)
                    if not data:
                        return
                    buf += data
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if line.strip():
                            reply = self.ctl_request(line.decode("utf-8", "replace"))
                            conn.sendall((json.dumps(reply) + "\n").encode())
                    if len(buf) > 4096:
                        conn.sendall(b'{"ok": false, "error": "line too long"}\n')
                        return
            except OSError:              # timeout, client gone
                return

    def ctl_loop(self):
        """The control socket. Failing to create it is logged, not fatal: the FIFO works."""
        try:
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                os.unlink(CTL_SOCK)
            except FileNotFoundError:
                pass
            old = os.umask(0o177)        # root only from the start, no chmod race
            try:
                srv.bind(CTL_SOCK)
            finally:
                os.umask(old)
            srv.listen(8)
            srv.settimeout(1.0)
        except OSError as e:
            log.error("control socket %s: %s (the FIFO %s still works)", CTL_SOCK, e, CMD_FIFO)
            return
        with srv:
            while not self.stop.is_set():
                try:
                    conn, _ = srv.accept()
                except TimeoutError:
                    continue
                except OSError as e:
                    log.warning("control socket: %s", e)
                    self.stop.wait(1)
                    continue
                threading.Thread(target=self.ctl_conn, args=(conn,), name="ctl_conn",
                                 daemon=True).start()
        try:
            os.unlink(CTL_SOCK)
        except OSError:
            pass

    def start_thread(self, target, *args):
        def run():
            try:
                target(*args)
            except BaseException:
                log.exception("thread %s died, exiting so that systemd restarts the daemon",
                              target.__name__)
                self.up.fail_safe()          # os._exit skips the finally of run()
                remove_status()
                logging.shutdown()
                os._exit(1)
        threading.Thread(target=run, name=target.__name__, daemon=True).start()

    def on_signal(self, signum, _frame):
        log.info("%s: stopping", signal.Signals(signum).name)
        self.stop.set()

    def run(self):
        os.makedirs(RUN_DIR, exist_ok=True)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, self.on_signal)
        try:
            self.start_thread(self.up.reader, self.event)
            mpid = self.up.query("R")
            log.info("microP id %r", mpid)
            # boot finished, like DSM: fan check on, power LED steady, status green, long beep
            self.up.send("u")
            self.up.send("4")
            self.set_status("8")
            if self.conf["beep_on_start"]:
                self.up.send("3")
            self.up.send(self.ac_recovery_cmd())
            self.apply_standby()
            self.apply_wol()
            self.start_thread(self.cmd_loop)
            self.start_thread(self.ctl_loop)
            if self.conf["disk_leds"]:
                self.start_thread(self.led_loop)
            if self.dimmer:
                self.start_thread(self.dimmer_loop)
            self.control_loop()
        finally:
            self.shutdown()

    def shutdown(self):
        """On every exit, also a crash: fans at full speed first, then the power-off setup.
        'C' (reboot) and '1' (power off) are sent by the kernel at the very end."""
        self.up.fail_safe()
        self.expansion_release()
        for step in (self.prepare_poweroff,
                     lambda: self.up.send("t"),   # fan-fail check off: fans stop at power-off
                     lambda: self.up.send("5"),   # shutting down: power LED blinks
                     lambda: self.up.send("7")):
            try:
                step()
            except OSError as e:
                log.error("shutdown: %s", e)
        for bay in sorted(BAYS):
            self.led(bay, "green", 0)            # 0 also detaches the ataN trigger
            self.led(bay, "orange", 0)
        remove_status()


def run_quiet(argv):
    """Run a helper (hdparm, ethtool); False with a log line if it is missing or fails."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, check=False, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("%s: %s", argv[0], e)
        return False
    if r.returncode:
        log.warning("%s: exit status %d", " ".join(argv), r.returncode)
    return r.returncode == 0


def remove_status():
    for p in (STATUS, STATUS + ".tmp"):
        try:
            os.unlink(p)
        except OSError:
            pass


def status():
    try:
        with open(STATUS) as f:
            d = json.load(f)
    except OSError:
        raise SystemExit("synohwd is not running (no /run/synohwd/status.json)")
    except ValueError as e:                     # JSONDecodeError, bad UTF-8
        raise SystemExit(f"{STATUS}: unreadable ({e})")
    try:
        print_status(d)
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        raise SystemExit(f"{STATUS}: unexpected content ({e!r})")


def deg(v):
    return "?" if v is None else f"{v} °C"


def print_status(d):
    s = d["sensors"]
    age = time.time() - d.get("epoch", time.time())
    stale = "  (STALE: the daemon is not updating)" if age > 3 * d.get("period", 20) + 10 else ""
    if d.get("model"):
        print(f"model        {d['model']}")
    print(f"updated      {d['time']}{stale}")
    print(f"fans         duty {d['fan_duty']}%{'  FAILURE' if d['fan_fail'] else ''}")
    for f in d.get("fans", []):
        print(f"fan {f['fan']}        {f['rpm'] if f['rpm'] is not None else '?'} rpm"
              f"{'  STOPPED' if f['alarm'] == 1 else ''}")
    if d.get("up_current") is not None:
        print(f"uP current   {d['up_current']} (unit unknown)")
    print(f"CPU          {deg(s['cpu'])}")
    for k, v in s["nvme"].items():
        print(f"NVMe {k:7} {deg(v)}")
    for k, v in s["nic"].items():
        print(f"NIC {k}  {deg(v)}")
    for n, b in d["bays"].items():
        t = s["disk"].get(f"bay{n}")
        sleep = "  standby" if f"bay{n}" in s.get("asleep", []) else ""
        print(f"bay {n}        {'disk' if b['present'] else 'empty'}  "
              f"{'' if b['power'] is None else 'power on  ' if b['power'] else 'power off  '}{b['device'] or ''}  "
              f"{deg(t) if b['device'] else ''}{sleep}")
    for u in d.get("expansion", []):
        level = PWM_NAMES.get(u["pwm"], "?") if u["answers"] else "not answering"
        print(f"{u['model']:12} fans {level} ({u['why']}){'  FAN ALARM' if u['fan_alarm'] else ''}")
        for n, b in u["bays"].items():
            print(f"  bay {n:<7} {b['device']}  {deg(b['temp'])}{'  standby' if b['asleep'] else ''}")
    for n, sl in d.get("m2", {}).items():
        t = s["nvme"].get(sl["controller"]) if sl["controller"] else None
        print(f"M.2 slot {n}   {'nvme' if sl['present'] else 'empty'}  {sl['device'] or ''}  "
              f"{deg(t) if sl['present'] else ''}")
    if d.get("led_schedule_supported"):
        now = d.get("led_level_now")
        print(f"front LEDs   level {now if now is not None else '?'} of "
              f"{d['led_level_min']}..{d['led_level_max']} ({d.get('led_mode_now') or '?'})")
    for when, what in d["events"][-5:]:
        print(f"event        {when} {what}")


def send(cmd):
    try:
        check_cmd(cmd)
    except ValueError as e:
        raise SystemExit(f"refused: {e}")
    # the control socket answers; a daemon from before it (during an upgrade) has the FIFO only
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(10)
            c.connect(CTL_SOCK)
            c.sendall((json.dumps({"cmd": "send", "up": cmd}) + "\n").encode())
            reply = b""
            while not reply.endswith(b"\n"):
                data = c.recv(4096)
                if not data:
                    break
                reply += data
        r = json.loads(reply)
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    except (OSError, ValueError) as e:
        raise SystemExit(f"{CTL_SOCK}: {e}")
    else:
        if not r.get("ok"):
            raise SystemExit(f"refused: {r.get('error')}")
        return
    try:
        fd = os.open(CMD_FIFO, os.O_WRONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        raise SystemExit("synohwd is not running (no FIFO /run/synohwd/cmd)")
    except OSError as e:
        if e.errno == errno.ENXIO:
            raise SystemExit("synohwd is not running (nobody reads /run/synohwd/cmd)")
        raise SystemExit(f"{CMD_FIFO}: {e.strerror}")
    try:
        os.write(fd, (cmd + "\n").encode())
    except BlockingIOError:
        raise SystemExit("synohwd is busy (command FIFO full), try again")
    except OSError as e:
        raise SystemExit(f"{CMD_FIFO}: {e.strerror}")
    finally:
        os.close(fd)


def main():
    logging.basicConfig(level=os.environ.get("SYNOHWD_LOG", "INFO"),
                        format="%(levelname)s %(message)s")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        Daemon().run()
    elif cmd == "status":
        status()
    elif cmd == "send" and len(sys.argv) == 3:
        send(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
