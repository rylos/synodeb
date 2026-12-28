# Platform braswell (Intel Pentium N3710, Braswell)

Model: DS916+ (wip: `synodeb-setup.sh install --experimental`; installed once on one unit with
kernel 6.18.71, then booted from the same SSD in each bay in turn and once over USB).
Board file: `boards/ds916plus.conf`.

Each fact is marked: **measured** on one DS916+ (BIOS M.215, no expansion unit), under DSM 7.2.1
with four disks unless it says "under synodeb", or **inferred**. The DSM boot log is an older one
saved on the same unit, from DSM 6.2.3 (kernel 3.10.105) with the same kernel command line; what
comes from it says so.

## Hardware

- **Identity**: DMI vendor `Synology Inc.`, product `DS916+`, board `Type2 - Board Product Name`.
  Under DSM `/proc/sys/kernel/syno_hw_version` is `DS916+-j`, the kernel command line says
  `syno_hw_version=DS916+`. Measured.
- **SoC GPIOs**: four communities, ACPI INT33FF UID 1-4: southwest (`INT33FF:00`), north
  (`:01`), east (`:02`), southeast (`:03`). DSM numbers their pads one after the other
  (0-55, 56-114, 115-138, 139-193); Linux (`pinctrl-cherryview`) numbers the lines of each
  community by pad, with gaps. The north community, which has every pin below:

  | DSM | north line |
  |---|---|
  | 56-64 | 0-8 |
  | 65-77 | 15-27 |
  | 78-89 | 30-41 |
  | 90-101 | 45-56 |
  | 102-114 | 60-72 |

  Measured (the ranges under DSM); the line numbers are those of the mainline driver.
- **Bays**: DSM's `syno_hdd_enable=61,60,71,58` and `syno_hdd_detect=56,59,63,57`: power on
  north lines 5, 4, 21, 2 (bays 1-4, active high), presence on 0, 3, 7, 1 (active low).
  Measured with a disk in every bay: the power pads are outputs at high, the presence pads
  inputs at low. Under synodeb, measured with one SSD moved from bay 1 to bay 4, one cold boot
  each: the bay with the SSD reads as present and gets power, the three others read as empty and
  stay off. With four disks all of them are found at every boot (five boots), powered on about 8 s
  apart. Hot-plug is not checked under synodeb. DSM powers the disks
  one at a time, 5 s apart (measured, boot log of DSM 6.2.3).
- **SATA**: bays 1-2 on ports 0-1 of a Marvell 88SE9215 (`03:00.0`, behind root port 00:1c.2),
  bays 3-4 on ports 0-1 of the SoC AHCI (`00:13.0`): DSM's
  `sata_remap=0>2:1>3:2>0:3>1` and the ATA port of each disk. Measured, under synodeb too, with
  the SSD in each bay. The third port of the 88SE9215 is the
  eSATA (`esataportcfg=0x10`), which DSM limits to 3 Gbps (`libata.force=5:3.0G`).
- **Fans**: two. The duty is set on the microcontroller with `V<nn>`, the tachometers are north
  lines 46 and 54 (DSM 91 and 99). Measured under synodeb: 20, 30, 40, 50 and 60 % give about
  1555, 1908, 2226, 2514 and 2720 rpm on the first and 1629, 1981, 2299, 2602 and 2852 rpm on the
  second. Which fan is which is not known. Curves: DSM's two fan modes for this model (disks
  and CPU), in synohwd.
- **Disk LEDs**: TI LP3943 at 0x60 on the SMBus of the SoC (`00:1f.3`, i2c-i801), not described
  in ACPI (measured). With four disks DSM lights outputs 0, 2, 4 and 6 (measured). That output 2n
  is the green and 2n+1 the orange LED of bay n+1 is inferred from the DS415+. Seen on the unit
  under synodeb: each bay lights green with a disk in it. All four are orange while the NAS
  starts, before the driver loads; the orange LEDs one by one are not confirmed by eye. Active low and enabled by north line 51 (DSM
  96, active high), as DSM does on this model; an owner drives them the same way under Linux
  ([truenas-ds916](https://jdbatenburg.github.io/truenas-ds916/)). That the line is an output at
  high under DSM is measured.
- **Front LED brightness**: SMBus of the SoC, address 0x2e, register 0, levels 0x7d (off), 0x4c,
  0x46, 0x40 (default), as DSM does on this model; the same as on the DS918+.
- **Microcontroller**: second LPSS UART (PCI 00:1e.4, 8086:228c), ttyS1 under DSM (measured).
  9600 8N1 and the commands of the other models; fan duty and beeps are measured under synodeb. No
  byte was received in response to the queries `R` (id) and `D` (current); whether this
  microcontroller supports them is not known. It does send button events: the power button arrives
  as on the other models when it is held for about 3 seconds, and the NAS shuts down cleanly; a
  brief press sent nothing, as on the DS920+ (measured under synodeb). A brief press switches the
  NAS on. This unit has no copy button.
  Its LPSS private registers (clock divider, reset) are at 0x800, not at 0x200 as on the later
  SoCs; mainline drives it with `8250_lpss`.
- **Serial console**: ttyS0, I/O 0x3f8, 115200 8N1, also used by the boot loader menu
  (measured). The header is JP1, 3.3 V, according to the same owner; its pinout is not checked.
- **RTC**: `rtc_cmos` only (measured), as on the DS415+. On this unit the clock keeps the time
  over a reboot but starts at 2015-01-01 after every power-off, with the mains cable connected
  (measured); a flat clock battery is the likely cause (inferred). NTP corrects the system clock
  about 45 s after the start. Whether the alarm powers the NAS on is therefore not checked.
- **Watchdog**: the ACPI tables have a WDAT, but the kernel does not use it because it needs the
  SRAM of the RTC (`Skipping WDAT on this system because it uses RTC SRAM`). `iTCO_wdt` takes its
  place (Braswell TCO, version 3) and systemd feeds it, 60 s. Measured under synodeb; that it
  resets the NAS is not checked.
- **USB VBUS**: north line 48 (DSM 93), active high, for port 2 of the SoC xHCI (`00:14.0`).
  The boot flash is on port 5 of the same controller. An Etron EJ168 (`1b6f:7023`, `04:00.0`)
  has the other USB ports; no VBUS switch is known for them. Measured. Under synodeb the NAS also
  boots with the root file system on an SSD in a USB adapter (`2109:0715`, SuperSpeed, `usb-storage`)
  on a port of the EJ168, with all bays empty: measured once.
- **Network**: two Intel I211 (igb): eth0 is `01:00.0` behind root port 00:1c.0, eth1 `02:00.0`
  behind 00:1c.1. They carry a placeholder MAC address, DSM's come from `macs=`. Measured, under
  synodeb too, both ports at 1 Gbps; that eth0 is the port labelled LAN 1 is inferred.
- **M.2**: none.

Two more north pads are outputs under DSM: line 56 (DSM 101, low) controls the LEDs of the network
ports, as DSM does on this model; the function of line 49 (DSM 94, high) is not known. The kernel
leaves both alone.

## Boot flash (DOM)

Measured: 120 MiB, MBR, synoboot1 FAT16 from sector 63 (32067 sectors), synoboot2 FAT16 from
sector 32130 (192780 sectors): the partitions of the Avoton models. The volume ids are not those
of the other GRUB 2 models. They were read on one unit only: whether they differ from unit to unit
is not known, so the board file leaves them empty and the partitions are checked by structure.

- synoboot1: `EFI/boot/SynoBootLoader.conf` and `SynoBootLoader.efi`, `GRUB_VER`, the factory
  `zImage` and `rd.gz`; about 7.5 MB free.
- synoboot2: the DSM kernel (`zImage`, `rd.gz`), `vender`, `grub_cksum.syno`, `checksum.syno`;
  about 90 MB free.
- `GRUB_VER`: `GRUB_PROJECT="grub-2.x"`, `GRUB_VERSION="1"`, `PLATFORM="BRASWELL"`.
- `SynoBootLoader.conf` is in GRUB 2 syntax, but its entries name the partitions as `(hd0,1)`
  and `(hd0,2)` instead of searching for a UUID. The entries of synodeb do the same on a FAT
  synoboot2: `set root=(hd0,2)`.

FAT has no hard links: a kernel update copies the previous kernel to DEBIAN_OLD, as on the
DS415+.

## Kernel

`kernel/src/drivers/platform/x86/synology_nas.c`, table `ds916plus`: the GPIOs above on
`INT33FF:01` (`pinctrl-cherryview`, built in), disks one at a time 5 s apart, the LP3943 created
on the SMBus of the SoC as on the DS415+, the microcontroller bytes on the LPSS UART at 00:1e.4
and the MAC addresses by root port. `8250_lpss` is built in, so that the installer has the
microcontroller port too.

DSM boots with `acpi_enforce_resources=lax`; synodeb does not. The Linux i2c-i801 driver shares
the SMBus with the ACPI firmware by itself, but gives it up if the firmware uses it: if the disk
LEDs are missing, look for `BIOS is accessing SMBus registers` in the kernel log.

## Known problem

With four disks the unit restarted by itself three times in one day, on a kernel 6.18.71 built from
this branch (#31). Two restarts were recorded as kernel panics, one under load and one almost idle;
the cause is not known yet (hardware or kernel). Keep the model at `wip` until it is.

## To check on a unit

Open: the restarts above, hot-plug, the orange disk LEDs one by one, the reset button and
the fan failure message of the microcontroller, the front LED brightness steps, scheduled power-on
through the CMOS RTC (needs a clock that survives a power-off), the watchdog reset, the eSATA port,
the serial console, which fan is which.
