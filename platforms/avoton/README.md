# Platform avoton (Intel Atom C2000, Avoton)

Models: DS415+ (work in progress: installed on a unit, some checks open) and DS2415+ (work in
progress, [below](#ds2415)). Board files: `boards/ds415plus.conf`, `boards/ds2415plus.conf`.
Hardware report of the DS415+: [#16](https://github.com/rylos/synodeb/issues/16). Each fact is marked as
measured on a unit (under DSM 7.1.1) or inferred.

## DS415+

- **CPU**: Atom C2538, stepping B0 (`00:00.0` revision 02), affected by the AVR54 erratum (a
  clock on the board that stops, the unit no longer starts; repairable). Measured.
- **Identity under Debian**: the DMI names are placeholders, `Insyde` / `MohonPeak` /
  `Type2 - Board Product Name1`, the same as on the DS2415+. The DS415+ has a SiI3132 SATA
  controller (`1095:3132`, `01:00.0`), the DS2415+ Marvell 88SE92xx: `/usr/lib/synodeb/board`
  chooses `ds415plus.conf` by `DMI_PRODUCT` and `PCI_DEVICE` (Avoton host bridge `8086:1f0c`
  and the SiI3132). Measured (DS415+ report, DS2415+ from its owner). The BIOS publishes
  SMBIOS only through the EFI tables (nothing in the legacy area at `0xF0000`), so a kernel
  without EFI has no DMI at all: that happened on the DS2415+ when the synodeb kernel was
  started through a `noefi` kernel and kexec (#9, #16). Without DMI the board file is chosen
  by `PCI_DEVICE` alone, and so is the udev rule of the microcontroller port. Measured on the
  DS2415+.
- **Model under DSM**: `/proc/sys/kernel/syno_hw_version` is `DS415+-j`, the kernel command line
  says `syno_hw_version=DS415+`; `synodeb-setup.sh` reads the command line first. Measured.
- **Bays**: `SataPortMap=422 DiskIdxMap=020006`. Measured with a known disk in each bay:

  | bay | controller | port | under DSM |
  |---|---|---|---|
  | 1 | `00:18.0` AHCI, 2 ports, 6 Gbps | 0 | `ata5` |
  | 2 | `00:18.0` | 1 | `ata6` |
  | 3 | `00:17.0` AHCI, 4 ports, 3 Gbps | 0 | `ata1` |
  | 4 | `00:17.0` | 1 | `ata2` |

  Ports 2 and 3 of `00:17.0` and both SiI3132 ports had no disk; that the SiI3132 drives the
  eSATA port is inferred. The `ataN` numbers are DSM's probe order and may differ under Debian:
  the map is by PCI device and port.
- **Serial**: DSM's console on ttyS0 (I/O 0x3f8), its microcontroller driver opens ttyS1
  (I/O 0x2f8, 9600 baud, measured with `stty`). The board file puts the kernel console on
  ttyS0; the udev rule names ttyS1 `/dev/synology-up` when the board file is the DS415+ one. The microcontroller takes the same commands as on the
  other models (9600 8N1, see below); not yet tested from Debian. The console header is reached through the
  vent below the power button with the unit on its side (photo in #16); it looks like the
  2×3 header of the DS923+ ([serial console](../../docs/serial.md)). The DS414 (ARM, another
  board) uses the same header the same way: the row closest to the board, pins 2-4-6, with NAS RX
  closest to the power button
  ([forum post](https://forum.doozan.com/read.php?3,100059)). On the DS415+ that is inferred,
  not measured.
- **Network**: two onboard ports (Intel igb, `00:14.0` and `00:14.1`). Under DSM `macs=` comes
  from the boot loader (`vender`); the NICs themselves carry a placeholder address (reported by
  luuvasara, #7). The kernel gives them the `macs=` addresses in PCI order (`00:14.0` the first,
  `00:14.1` the second), as DSM does on this model.

## What the synodeb kernel and synohwd do on the DS415+

Since kernel 6.18.65-17 / 7.3.6-18 and synodeb 4.15. Checked on a unit (ctmbl, #16, 2026-11-30):
installation with `synodeb-setup.sh install --experimental`, Debian booting from the disks, network,
disks in bays 1-3, disk LEDs, and back to DSM with `synodeb-dom default dsm`. The rest below is
not checked yet.

- **Model**: the platform driver `synology_nas` takes the DS415+ by the Avoton host bridge
  (`8086:1f0c`) with the SiI3132 (`1095:3132`), when the DMI name is `MohonPeak` or missing.
- **Bays**: power on GPIO 10, 15, 16, 17 (active high), presence on GPIO 18, 28, 34, 44 (active
  low), the SoC's legacy GPIO block (`gpio_ich`, built into the kernel with `lpc_ich`). Disks are
  powered one at a time, 5 s apart, then 3 s before the SATA probe; hot-plug like the other
  models; off one by one at power-off. Without this the bays stay unpowered and no disk is seen.
- **Disk LEDs**: a TI LP3943 at 0x60 on the SMBus of the SoC (`i2c-i801`), output 2n green and
  2n+1 orange of bay n+1, wired active low; GPIO 49 enables them. Driver
  `leds-synology-lp3943` (`syno:green:diskN`, `syno:orange:diskN`), driven by synohwd.
- **Fans**: tachometers on GPIO 11 and 12 (`fan1`, `fan2` of hwmon `synology`, sampled); speed
  set by synohwd through the microcontroller (`V<duty>`), with the DS415+ curves (disks
  0/37/41/48/53 °C → 21/35/50/70/99 % in cool mode, 0/42/46/53/58 °C in quiet mode, shutdown
  at 61 °C; CPU 0/50/85 °C → 21/50/99 %, shutdown at 95 °C).
- **Microcontroller**: ttyS1 (I/O 0x2F8), 9600 8N1 raw, no flow control (`/dev/synology-up`).
  Restart sends `C`, power-off `1`, as on the other models; power LED, beeps, status LED and the
  power button use the same commands.
- **RTC**: the CMOS RTC (`rtc_cmos`, rtc0), loaded only on this model; the system clock is set
  from it at boot (UTC). Scheduled power-on: its wake alarm (`rtcwake -d rtc0`), and synohwd
  tells the microcontroller at power-off.
- **USB**: no VBUS switch, the ports are always powered.
- **NIC PHYs**: held in reset while GPIO 53 is low. `gpio-ich` cannot read back output levels on
  Avoton and starts its cache of them at zero, so the first output write in GPIO bank 32-63 (the
  disk LED enable, GPIO 49) pulled GPIO 53 low too: igb then found no PHY on either port
  (`probe with driver igb failed with error -2`, ctmbl, #16, kernel 6.18.65-16). The platform
  driver now resets the PHYs before that write, as DSM does before loading igb (GPIO 53 low for
  500 ms, then high), and keeps the line so it stays high.

## DS2415+

Twelve bays, and an expansion port for a DX1215. Facts marked measured were measured on one unit
(BIOS M.211) under synodeb, with a DX1215 connected.

- **Model**: the DMI names are the DS415+ ones. The kernel, `/usr/lib/synodeb/board` and
  synohwd tell it by the Avoton host bridge (`8086:1f0c`) with exactly three Marvell
  controllers `1b4b:9215` (bays) and one `1b4b:9235` (expansion port), with or without DMI.
  Measured.
- **Bays**: three 88SE9215, four ports each, in PCI order; bay = 4 × controller + port + 1. The
  ports of the SoC's own SATA controllers are not used. Measured with a disk in bays 1 and 10,
  the others inferred from the order.

  | bays | controller | root port |
  |---|---|---|
  | 1-4 | `03:00.0`, through a PEX 8605 switch | `00:01.0` |
  | 5-8 | `05:00.0` | `00:02.0` |
  | 9-12 | `06:00.0` | `00:03.0` |
  | expansion port | `07:00.0` (88SE9235) | `00:04.0` |

- **Bay power**: no GPIO needed, the disks are found without one (measured). No presence pin is
  known: a bay is shown as occupied when its disk is found. Of the DS415+ GPIO table only the
  fan tachometers apply.
- **Bay LEDs**: on the GPIO pins of the 88SE9215, dark until they are set up (measured). Driver
  `synology_leds_9215`: green shows link and activity in hardware, orange is
  `syno:orange:diskN`, enabled by GPIO 49 of the SoC. Each LED device sets the output of its own
  bay only (measured, seen on all twelve). The first write of GPIO 49 also sets the other
  outputs of its bank low (the `gpio-ich` cache, see above); no effect seen on this unit, where
  GPIO 53 is an input. synohwd lights orange for a disk in error.
- **Fans**: tachometers on GPIO 11 and 12, as on the DS415+ (sampled): both fans about 840 rpm
  at 20 %, 1150 at 40 %, 1400 at 70 % and 1540 at 99 % (measured). Speed set through the
  microcontroller, with the DS2415+ curves (disks 0/46/50/54 °C → 20/40/70/99 % in quiet mode,
  0/41/45/49 °C in cool mode, shutdown at 61 °C; CPU 0/65/85 °C → 20/70/99 %, shutdown at 95 °C).
- **Microcontroller**: ttyS1 (I/O 0x2F8), 9600 8N1. Silent after a start; once it has been sent
  `O` it repeats `3` and `K` (measured, meaning unknown), which synohwd ignores.
- **Power button**: held until the beep, it sends `0`, with or without that stream; a short press
  sends nothing. The unit then switches off, lights and fans too, and starts again by the RTC
  alarm. Measured.
- **Network**: four igb ports, `00:14.0` to `00:14.3`, all with a placeholder address; the kernel
  gives them the `macs=` addresses in PCI order. Measured (link tested on `eth0`).
- **RTC**: the CMOS RTC (`rtc_cmos`), as on the DS415+. Measured.
- **DX1215**: four 88SM9705 port multipliers on the 88SE9235, driver `synology_eunit_9705`
  (hwmon `synology_dx1215`, `syno-eunit1:orange:diskN`). Bay = 3 × EMID + port + 1 (measured
  with disks in bays 4 and 8, orange LEDs seen on all twelve). synohwd sets
  its fans by its hottest disk: low, middle from 48 °C, full from 55 °C, shutdown at 61 °C;
  middle when no temperature is known, full on a fan alarm. When synohwd stops they go to full
  speed; when the NAS goes down, to middle, as the unit has its own power supply and stays on.
- **PCIe**: now and then one corrected error, reported by the firmware for the PEX 8605 port
  `02:03.0` and the 88SE9215 behind it (`03:00.0`) together: 11 times in 5 of 108 starts, from
  26 s after the start to the shutdown (measured, cause unknown).
- **Not used**: the front ALERT LED, on GPIO 10 of the SoC (measured).
- **DOM**: on the SoC's EHCI controller (behind its hub), not on xHCI. The initramfs therefore
  carries `ehci_pci`: without it the DOM appeared only after the root was mounted, and a new
  kernel was not put on trial. Measured.
- **Installation and boot from the DOM**: the boot loader starts the installer, then Debian,
  directly (6.18.71 and 7.3.11, EFI and DMI present). A kernel update is copied to the DOM; a
  new kernel made to crash in its initramfs was followed by DEBIAN_OLD without help, and a good
  one was confirmed. Measured.

## Boot flash (DOM)

Measured (#16): 120 MiB, MBR, synoboot1 FAT16 from sector 63 (32067 sectors), synoboot2 FAT16
from sector 32130 (192780 sectors), with volume ids of their own on every unit.

- synoboot1: `EFI/boot/SynoBootLoader.conf` and `SynoBootLoader.efi`, `GRUB_VER`, the factory
  `zImage` and `rd.gz`.
- synoboot2: the DSM kernel as updated by DSM (`zImage`, `rd.gz`), `vender`,
  `grub_cksum.syno`, `checksum.syno`; about 85 MB free.
- `GRUB_VER`: `GRUB_PROJECT="grub-0.97-efi"`, `GRUB_VERSION="1"`: GRUB legacy 0.97, EFI build.
- `SynoBootLoader.conf` is in GRUB legacy syntax: `default 1` (SYNOLOGY_2, the kernel on
  synoboot2), `fallback 0` (SYNOLOGY_1, the factory one), `serial --unit=1`, entries
  `title` / `root (hd0,N)` / `kernel` / `initrd`; SYNOLOGY_2 also has `cksum /grub_cksum.syno`
  and `vender /vender show`.

synodeb writes its entries in the same syntax (`DOM_LOADER="grub-legacy"`):

```
title DEBIAN
	root (hd0,1)
	vender /vender show
	kernel /synodeb/vmlinuz root=... synodeb.entry=DEBIAN
	initrd /synodeb/initrd.img
```

and only one `fallback` number (whether this build takes a list is not known). FAT has no hard
links, so a kernel update copies the previous kernel to DEBIAN_OLD instead of linking it.

The boot loader starts a current kernel itself, and passes it the EFI tables. On the DS2415+,
from the boot flash, with no `noefi` and no kexec (measured by its owner, serial logs, #16):
- Debian's 6.12 kernel (`6.12.113+deb13-amd64`);
- the synodeb kernel `6.18.60-5-ds923` with a small initramfs: `efi: EFI v2.4 by INSYDE Corp.`,
  `SMBIOS 2.7 present`, `DMI: Insyde MohonPeak/...`, `/init` running after 4.8 s, no oops;
  `/sys/firmware/efi` present, `product_name` `MohonPeak`.

Same `grub-0.97-efi` build as the DS415+; on the DS415+ itself it is inferred. The `vender`
line appends `macs=` and `sn=` to whatever kernel command line the entry gives.

**Boot loader menu on the console.** On the DS2415+ GRUB's `Press Ctrl-C to enter the menu`,
the menu and the `grub>` prompt appear on the console port, the 16550 at `0x3F8` (Linux's
ttyS0), although the configuration says `serial --unit=1` (measured). In the EFI build of GRUB
legacy the unit is a position in the firmware's list of serial devices, not the BIOS port
number, so unit 1 is `0x3F8` there. On the DS415+ the same is likely (same build), but not
measured: if it holds, a USB-UART adapter on the console header reaches the menu and can
always pick a DSM entry. GRUB drops characters typed faster than about 60 ms apart; the BIOS
prints nothing usable before GRUB.

The first installation with `synodeb-setup.sh install --experimental` went through on
2026-11-30 (#16). The DSM entries stay on the DOM, and once the installer runs it makes
SYNOLOGY_2 the default again (any reboot before the end brings DSM back). If the boot loader cannot load the installer files, it goes to its
`fallback` entry, SYNOLOGY_1 (Synology's own setting). If it loads them but the kernel never
starts, the unit keeps booting the INSTALLER entry: DSM then comes back through the boot
loader menu on the serial console (see above), or by writing the DOM backup from another
system.

## Not done yet

- still to check on a unit: a disk in bay 4 and hot-plug, fans and fan failure, power LED,
  buzzer, power-off and scheduled power-on;
- front LED dimming (no table for this model);
- DS2415+: installation started from DSM (the installer files were put on the DOM from another
  Debian), hot-plug, network link on `eth1` to `eth3`;
- `pwrctl_pin=N0754` on the DSM command line (power control of expansion units): not used.
