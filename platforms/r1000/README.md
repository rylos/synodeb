# Platform r1000 (AMD Ryzen Embedded R1000)

Models: DS923+ (supported), DS1522+ (work in progress). Board files: `boards/ds923plus.conf`,
`boards/ds1522plus.conf`.

Common hardware: AMD Ryzen R1600; front-panel microcontroller on the AMD UART at MMIO
0xFEDCA000 (9600 8N1), serial console at 0xFEDC9000; Seiko S-35390A RTC on the AMD I2C bus;
bay power, bay presence and USB VBUS on AMD GPIOs (AMDI0030); SATA on a JMB585 behind 00:01.5
and on the FCH behind 00:08.2.

Kernel:
- `kernel/src/drivers/platform/x86/synology_nas.c` (shared by all platforms, one table per
  model, chosen by DMI): bay power and spin-up groups, bay presence, USB VBUS, fan
  tachometers, RTC and LED controller instantiation, microcontroller restart/power-off
- `kernel/src` here: `drivers/leds/leds-atmega1608.c`, the disk LED controller of the DS923+ and DS1522+

Patch `0003-ahci-synology-jmb585-phy` holds the JMB585 PHY tuning of each model.

## DS1522+

From DSM 7.4.1 for the DS1522+ (`model.dtb`, `scemd.xml`, `led_brightness.xml`,
`synoinfo.conf`) and the hardware reports in #11 (BIOS M.305). Everything not listed here is as
on the DS923+.

- **Bays**: five. Bays 1-4 have the DS923+ pins (power 4, 5, 8, 9; presence 10, 11, 13, 14);
  bay 5 has its power on GPIO 91 and its presence on GPIO 16. Bays 3-5 checked under DSM with
  `tools/board-map.sh` (#11). DSM spins the disks up in groups 2, 1, 1, 1, 11 s apart.
- **SATA**: bays 1-3 on JMB585 ports 2, 1, 0 (behind 00:01.5), eSATA on ports 3-4; bays 4-5 on
  the FCH SATA (00:08.2) ports 0-1. JMB585 PHY values in patch 0003.
- **Disk LEDs**: ATmega1608 at 0x60, LEDs 0-9 (green 2n, orange 2n+1 of bay n+1);
  `leds-atmega1608` registers five bays on this model.
- **Network**: four Realtek RTL8111 (r8169) behind an ASMedia PCIe switch on root port 00:01.4,
  without MAC addresses of their own. DSM sorts them by PCI address and names them after
  `netif_seq="2 1 0 3"`: eth0 (LAN 1) is the NIC behind switch port 06.0, eth1 02.0, eth2 00.0,
  eth3 0e.0 (04:00.0-07:00.0 with M.2 slot 2 empty, confirmed by the DSM boot log in #11).
  `synology_nas` gives them the `macs=` addresses in that order.
- **M.2**: slot 1 behind root port 00:01.2, slot 2 behind 00:01.3, power limit 14.85 W each.
- **Fans**: DUAL_MODE_HIGH/LOW with a 50 % floor; disk curves as on the DS923+, M.2 60/70/99 %
  from 46/55/64 °C, CPU 60/70/80/99 % from 65/70/75/80 °C (high) or 70/75/80/85 °C (low),
  shutdown at 95 °C.
- **Front LED brightness**: 0x7D, 0x4C, 0x41, 0x30 at 0x2E (register 0) or, on units
  where nothing answers there, at 0x2F (no register), on the ATmega1608 bus; synohwd tries
  them in that order, as DSM does (0x2F not yet checked on a unit).
- **Boot flash**, **microcontroller**, **console**, **RTC**, **USB VBUS**: as on the DS923+.

Kernel: table `ds1522plus` in `synology_nas.c` (the `ds923plus` one with bay 5, the spin-up
groups and the NIC order).
