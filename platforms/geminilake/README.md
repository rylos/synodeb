# Platform geminilake (Intel Celeron J4025/J4125, Gemini Lake)

Models: DS920+ (supported), DS423+ (community), DS220+, DS720+ (wip). Board files:
`boards/ds920plus.conf`, `boards/ds423plus.conf`, `boards/ds220plus.conf`, `boards/ds720plus.conf`.

DS220+ (read under DSM 7.3.2, BIOS Insyde M.312.00, DMI "Synology" / "DS220+"): two bays,
Celeron J4025. model.dtb: bay power 20/21, presence 35/36 (the first two DS920+ bays), USB VBUS
29/30, spin-up groups <1 1>, delay 11, disk LEDs lp3943 (syno_led0-3). Both bays on the SoC
AHCI 00:12.0, bay 1 on port 1 and bay 2 on port 0. The same UARTs (microcontroller 00:18.0,
console 00:18.2), RTC35390, LED3943 and DOM (FAT 10EE-589C, ext2 45e5b07d-...) as the DS920+.
NICs 2x RTL8168, LAN 1 = 01:00.0, LAN 2 = 02:00.0. One fan; its tachometer (39) and the disk
LED enable (17) are not in model.dtb, taken from the DS920+ and measured on a unit under Debian:
39 is the only pad whose RX state follows the fan, the disk LEDs light with 17 high. The bay map
is measured too: bay 1 (left) = ata2 (port 1), bay 2 = ata1 (port 0). Console on J5, LPSS UART 2
= ttyS1 under Debian (console=ttyS1; console=uart8250,mmio32,0xa1217000 hangs the boot, see the
board file). No M.2. Fan curves from its scemd.xml, LED dimmer values from its led_brightness.xml (those of the
DS918+). Driver table `ds220plus`; leds-synology-lp3943 registers two bays there.

DS720+ (from DSM 7.4.1 for this model and the reports in #27; not yet booted with synodeb): two
bays on the SoC AHCI 00:12.0 (bay 1 = port 0, bay 2 = port 1, checked on a unit), Celeron J4125,
spin-up groups <1 1>, delay 11, one fan, USB VBUS 29/30, disk LED enable 17, LP3943 outputs 0-3;
the UARTs, RTC35390 and DOM of the DS920+. There are two board revisions, which the firmware
gives as DMI product version (`r1` on the second one, the unit of #27, BIOS M.604.00):

| | first revision | r1 |
|---|---|---|
| bay power, bays 1/2 | GPIO 23, 31 | 22, 23 |
| bay presence, bays 1/2 (active low) | 38, 41 | 37, 38 |
| fan tachometer | 39 | 40 |
| eSATA | behind 00:13.0, port 0 | behind 00:13.1, port 1 (88SE9170) |
| M.2 slot 1 (11.55 W) / slot 2 (5.775 W) | 00:14.1 / 00:13.2 | 00:14.0 / 00:14.1 |

LAN 1 is the second NIC in PCI order (04:00.0 on r1, measured), LAN 2 the first (03:00.0). Fan
curves from its scemd.xml, LED dimmer values from its led_brightness.xml. Driver tables
`ds720plus` and `ds720plus_r1`. The first revision has not been seen on a unit.

DS423+ (measured under DSM 7.4.1, BIOS M.901.00): its model.dtb has the DS920+ pins (bay
power 20-23, presence 35-38, USB VBUS 29/30), and GPIO 17 and 39/40 are set up the same way
under DSM; the same microcontroller and console UARTs, RTC35390, LED3943 and DOM. It differs
in the SATA controller of bays 1-2 (ASMedia ASM1061, ports 0-1, instead of the Marvell
88SE9235), the M.2 root ports (slot 1 behind 00:13.3, slot 2 behind 00:14.0), the NIC order
(LAN 1 is 02:00.0) and the fan curves of its scemd.xml. Driver table `ds423plus`.

Common hardware (DS920+, measured under DSM 7.4.1): front-panel microcontroller on LPSS UART 0
(PCI 00:18.0, 9600 8N1, the same protocol as r1000), serial console on LPSS UART 2 (PCI 00:18.2);
Seiko S-35390A RTC on LPSS I2C 0 (ACPI RTC35390, address 0x30); disk LEDs on a TI LP3943 on the
SMBus (ACPI LED3943, address 0x60); bay power, bay presence, USB VBUS and fan-fail inputs on the
Gemini Lake GPIO community "northwest" (INT3453 UID 1); SATA on a Marvell 88SE9235 (bays 1-2,
eSATA) and on the SoC AHCI (bays 3-4); M.2 NVMe slots on PCIe root ports 00:14.0 and 00:14.1.

The DS920+ exists in more than one board revision. On r1 (#26, BIOS M.503.00) bay 1 is on port 0
of an ASMedia ASM1061 behind 00:13.0 and bay 2 on port 0 of a Marvell 88SE9170 behind 00:13.1
(its port 1 is the eSATA) instead of the 88SE9235, so the PCI bus numbers move by one: the NICs are
03:00.0 and 04:00.0, the NVMe drives 05:00.0 and 06:00.0. LAN 1 is the second NIC in PCI order on
both (03:00.0, or 04:00.0 on r1). Pins, M.2 root ports, fans and LEDs are the same. `synology_nas`
and synohwd tell r1 from the devices themselves: 02:00.0 is a NIC on the first revision and a
SATA controller on r1. Checked on an r1 unit with 6.18.71-28 and synodeb 4.24: LAN 1 has DSM's
first MAC, and synohwd shows the disks and temperatures of all four bays. The installer has not
been run again on r1 since the fix.

The NVMe names are not stable: `nvme0n1` and `nvme1n1` can swap from one boot to the next
(DS920+, both seen). Use the PCI path to tell the slots apart: M.2 slot 1 is behind 00:14.1
(`/dev/disk/by-path/pci-0000:05:00.0-nvme-1`), slot 2 behind 00:14.0
(`/dev/disk/by-path/pci-0000:04:00.0-nvme-1`).

Kernel:
- `kernel/src/drivers/platform/x86/synology_nas.c` (shared, table `ds920plus`): bay power
  (GPIO 20-23) and spin-up groups 2,1,1, bay presence (35-38, active low), USB VBUS (29, 30),
  fan tachometers (39, 40), the disk LED enable line (17, high at probe), the RTC (the ACPI
  RTC35390 client is replaced by an s35390a one with the INT1 alarm), the microcontroller
  restart/power-off bytes on LPSS UART 0, and the MAC addresses of both ports (the NICs come up
  with a Realtek default address; the right ones are passed by the DOM boot loader in `macs=`)
- `kernel/src` here: `drivers/leds/leds-synology-lp3943.c`, the disk LEDs (ACPI LED3943),
  Kconfig in `kernel/patches/<x.y>/*-leds-synology-lp3943.patch`

Fully tested on a DS920+ with the 7.3 kernel: installation over SSH, boot from the DOM,
network, bay power and presence, RTC, fan speed and the DS920+ fan curves, CPU and disk
temperatures, power LED, disk LEDs, power-off, power and reset buttons, a btrfs RAID1 root on
both NVMe drives, kernel updates from the apt repository with the kernel trial, hardware video
(iGPU). The microcontroller reports the power button only when it is held for about 3 seconds
(as under DSM), the reset button on a short press; its id reply to `R` is not framed (`P...`,
read by synohwd).

The Realtek NICs ask for `rtl_nic/rtl8168h-2.fw` and work without it; the installer adds
`firmware-realtek` (Debian non-free-firmware) when the kernel asked for it during the
installation, on an existing system: `apt install firmware-realtek`.

iGPU (Intel UHD 600, PCI 00:02.0, device 3185): i915 as a module, `/dev/dri/renderD128`.
With `firmware-misc-nonfree` (the installer adds it) the DMC, GuC 70.1.1 and HuC 4.0.0
firmware load; `enable_guc=2` (modprobe.d/synodeb.conf) makes HuC authenticate, which the
low-power H.264 encoder needs. Measured on a DS920+ with 7.3 and iHD 25.2.3: 1080p H.264
decode + low-power encode at about 140 fps, 1080p to 720p with VPP scaling about 200 fps,
HEVC encode about 40 fps (non-free driver); `intel_gpu_top` works.

Not done yet: the DX517 on the eSATA port (the expansion-unit driver matches DMI vendor
"Synology Inc.", this BIOS says "Synology").
