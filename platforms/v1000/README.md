# Platform v1000 (AMD Ryzen Embedded V1000)

Models: DS1621+ (work in progress). Board file: `boards/ds1621plus.conf`.

The V1500B has the same FCH as the R1000 of the DS923+: the same UARTs (serial console at MMIO
0xFEDC9000, front-panel microcontroller at 0xFEDCA000), the same I2C controller (AMDI0010) and
GPIO controller (AMDI0030). There are no kernel sources specific to this platform: the DS1621+
uses `synology_nas.c` and `leds-synology-lp3943.c` (platforms/geminilake).

## DS1621+

From DSM 7.4.1 for the DS1621+ (`model.dtb`, `scemd.xml`, `led_brightness.xml`,
`synoinfo.conf`) and the hardware report in #25 (BIOS M.012.00, board "Bilby"). Nothing below
has been checked on a unit running synodeb yet.

- **Bays**: six, on two JMB585: bays 1-3 on ports 1-3 of the one behind root port 00:01.5,
  bays 4-6 on ports 1-3 of the one behind 00:01.6; port 0 of each is an eSATA port. DSM's boot
  log in #25 names ata2-ata4 slots 1-3 and ata7-ata9 slots 4-6. Bay power
  and presence are not FCH GPIOs: they are the pins of a TCA9555 I/O expander at 0x20 on the
  I2C bus AMDI0010 UID 3 (`syno_smbus_hdd_type "tca9555"` in model.dtb). Both ports are
  configured 0xAA (even pins outputs, odd pins inputs); bay n (1-4) has its power on pin
  2n-2 of port 0 and its presence on pin 2n-1, bays 5-6 the same on port 1; both active low.
  That is how DSM drives it on this model. DSM spins all six bays up at once.
- **Disk LEDs**: TI LP3943 described in ACPI (`LED3943`, 0x60), outputs 0-11 (green 2n, orange
  2n+1 of bay n+1); `leds-synology-lp3943` registers six bays on this model. LED enable on
  GPIO 86 (DSM's `disk_led_ctrl`).
- **Fans**: two, on an ADT7490 at 0x2c on the same bus (adt7475 driver, not described in
  ACPI: `synology_nas` creates it). DSM drives both with pwm2 in manual mode, raw values
  60/80/130/220/255; DSM reads their tachometers as fan1 and fan2 (fan_mapping_config
  orders 0 and 1; about 1200 rpm on both under DSM in #25, fan3 and fan4 at 0). synohwd writes pwm2 instead of the
  microcontroller's `V` command. Curves (DUAL_MODE_HIGH / LOW, °C):
  disk 80/130/220/255 from 42/47/51/54 or 47/52/56/58; M.2 80/130/255 from 50/60/66;
  CPU 80/130/255 from 60/70/85 or 65/75/85; NIC 80/130/255 from 76/82/90 or 80/86/92.
  Shutdown: disk 61, M.2 71, CPU 95, NIC 100.
- **Network**: four Realtek RTL8111 (r8169) at 03:00.0-06:00.0 behind an ASMedia PCIe switch on
  root port 00:01.1, without MAC addresses of their own. DSM has no `netif_seq` for this model,
  so eth0-eth3 (LAN 1-4) follow the PCI order (as DSM names them in #25; an add-in card in the
  PCIe slot comes after them); `synology_nas` gives them the `macs=` addresses
  in that order. The PCIe slot is root port 00:01.2.
- **M.2**: slot 1 behind root port 00:01.3 (power limit 14.52 W), slot 2 behind 00:01.4
  (7.26 W).
- **USB VBUS**: three slots, GPIO 42 (ports 1-2/2-2), 11 (3-1/4-1) and 12 (1-3/2-3), active
  high: `usb1_vbus`-`usb3_vbus`.
- **RTC**: Seiko S-35390A at 0x30, described in ACPI (`RTC35390`).
- **Front LED brightness**: 0x7D, 0x4D, 0x40, 0x30 at 0x2E (register 0) on DSM's bus 1, which
  is the bus of the RTC and the ADT7490 (i2c-1 under DSM, #25).
- **Boot flash**: GPT, the same partition ids as the DS923+ (#25).
- **Secure Boot**: enabled (`SecureBoot=1`, `SetupMode=0`), as on the DS923+, where synodeb
  boots with it on. The firmware checks the boot loader on the flash
  (`/EFI/boot/SynoBootLoader.efi`, signed by Synology), which synodeb leaves untouched: it only
  adds entries to `SynoBootLoader.conf` and files next to DSM's. The loader then starts the
  kernel without checking it; that the DS1621+ loader does the same as the DS923+ one is
  expected, not checked yet. The firmware logs Secure
  Boot events to `EFI/Insyde/` on synoboot1 and a status byte to CMOS 0xE2 (model.dtb), which
  DSM collects in `/var/log/bios/secure_boot.log`. The first boot still needs the serial
  console.

Kernel: table `ds1621plus` in `synology_nas.c`.
