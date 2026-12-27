# Platform braswell (Intel Pentium N3710, Braswell)

Model: DS916+ (wip: `synodeb-setup.sh install --experimental`, not booted with synodeb yet).
Board file: `boards/ds916plus.conf`.

Each fact is marked: **measured** on one DS916+ under DSM 7.2.1 (BIOS M.215, four disks, no
expansion unit), or **inferred**. The boot log is an older one saved on the same unit, from DSM
6.2.3 (kernel 3.10.105) with the same kernel command line; what comes from it says so.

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
  inputs at low. An empty bay was not seen. DSM powers the disks one at a time, 5 s apart
  (measured, boot log of DSM 6.2.3).
- **SATA**: bays 1-2 on ports 0-1 of a Marvell 88SE9215 (`03:00.0`, behind root port 00:1c.2),
  bays 3-4 on ports 0-1 of the SoC AHCI (`00:13.0`): DSM's
  `sata_remap=0>2:1>3:2>0:3>1` and the ATA port of each disk. Measured under DSM; that DSM's
  disks 1-4 are the bays from left to right is inferred. The third port of the 88SE9215 is the
  eSATA (`esataportcfg=0x10`), which DSM limits to 3 Gbps (`libata.force=5:3.0G`).
- **Fans**: two. That the duty is set on the microcontroller with `V<nn>` is inferred from the
  other models, not tested. The tachometers are inferred too: north lines 46 and 54 (DSM 91 and
  99) are the only pads in GPIO mode that keep toggling, each about half of 300 reads high
  (measured). Which fan is which is not known. Curves: DSM's two fan modes for this model (disks
  and CPU), in synohwd.
- **Disk LEDs**: TI LP3943 at 0x60 on the SMBus of the SoC (`00:1f.3`, i2c-i801), not described
  in ACPI (measured). With four disks DSM lights outputs 0, 2, 4 and 6 (measured). That output 2n
  is the green and 2n+1 the orange LED of bay n+1 is inferred from the DS415+: neither the colours
  nor the order of the bays were checked on the unit. Active low and enabled by north line 51 (DSM
  96): from an owner who drives them under Linux
  ([truenas-ds916](https://jdbatenburg.github.io/truenas-ds916/)); that the line is an output at
  high under DSM is measured.
- **Front LED brightness**: SMBus of the SoC, address 0x2e, register 0, levels 0x7d (off), 0x4c,
  0x46, 0x40 (default), as DSM does on this model; the same as on the DS918+.
- **Microcontroller**: second LPSS UART (PCI 00:1e.4, 8086:228c), ttyS1 under DSM (measured).
  9600 8N1 and the commands of the other models: from the same owner, not tested from synodeb.
  Its LPSS private registers (clock divider, reset) are at 0x800, not at 0x200 as on the later
  SoCs; mainline drives it with `8250_lpss`.
- **Serial console**: ttyS0, I/O 0x3f8, 115200 8N1, also used by the boot loader menu
  (measured). The header is JP1, 3.3 V, according to the same owner; its pinout is not checked.
- **RTC**: `rtc_cmos` only (measured), as on the DS415+. Whether its alarm powers the NAS on is
  not checked.
- **Watchdog**: the ACPI tables have a WDAT (measured): `wdat_wdt`, as on the other models.
- **USB VBUS**: north line 48 (DSM 93), active high, for port 2 of the SoC xHCI (`00:14.0`).
  The boot flash is on port 5 of the same controller. An Etron EJ168 (`1b6f:7023`, `04:00.0`)
  has the other USB ports; no VBUS switch is known for them. Measured.
- **Network**: two Intel I211 (igb): eth0 is `01:00.0` behind root port 00:1c.0, eth1 `02:00.0`
  behind 00:1c.1. They carry a placeholder MAC address, DSM's come from `macs=`. Measured; that
  eth0 is the port labelled LAN 1 is inferred.
- **M.2**: none.

Two more north pads are outputs under DSM with an unknown function: line 49 (DSM 94, high) and
line 56 (DSM 101, low). The kernel leaves them alone.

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

## To check on a unit

Everything, it has not been booted with synodeb yet. First: the boot loader starting a current
kernel, the serial console, bay power and presence with an empty bay, which bay each number is.
Then the tachometers (which fan is which; without the hwmon device of the driver `synohwd` has no
tachometer to read and raises no fan alarm), disk LEDs and their colours, both LAN ports,
power-off and power-on from the button, the front LED brightness, scheduled power-on through the
CMOS RTC, the eSATA port.
