# Platform apollolake (Intel Celeron J3455, Apollo Lake)

Models: DS918+ (community) and DS1019+ (wip: `synodeb-setup.sh install --experimental`). Board files:
`boards/ds918plus.conf`, `boards/ds1019plus.conf`. The DS1019+ is a five-bay DS918+: the
section [DS1019+](#ds1019) lists what differs.

Everything below is as DSM does on this model, together with the hardware reports in #15
(DSM 7.3.2 and 7.4.1, BIOS M.034). What was measured on a unit is marked as such.

Checked on a DS918+ (#15, BIOS M.034, installed from DSM 7.2.2 with kernel 6.18.71-28 and synodeb
4.24, four disks and two NVMe drives): installer over SSH, boot from NVMe, the four bays powered one
at a time and their presence pins read (all four with a disk in), both fan tachometers, disk, CPU
and M.2 temperatures, the RTC, and DSM's MAC addresses on both LAN ports. A second unit (#15, same
kernel, four disks and two NVMe drives) confirmed the power button (event logged, clean shutdown,
started again). One green LED per disk on both units. Not reported yet: hot-plug.

## Hardware

- **SoC GPIOs**: four communities, ACPI INT3452 UID 1-4: north (`INT3452:00`, 78 lines),
  northwest (`:01`, 77), west (`:02`, 47), southwest (`:03`). DSM numbers its pins across them
  in that order (north 0-77, northwest 78-154, west 155-201), so its 179, 176 and 175 are west
  lines 24, 21 and 20 (pads ISH_GPIO_8, 5 and 4). Measured: the four chips and their ranges
  under DSM (#15).
- **Bays**: power on north GPIO 21, 20, 19, 9 (bays 1-4, active high); presence on north 18
  (bay 1) and west 24, 21, 20 (bays 2-4), active low. DSM powers the disks one at a time: 3 s
  after each one, 5 s before the next (no spin-up groups on this model).
- **SATA**: bays 1-2 on ports 0-1 of a Marvell 88SE9215 (behind root port 00:13.0, its third
  port is the eSATA), bays 3-4 on ports 0-1 of the SoC AHCI (00:12.0): DSM's
  `sata_remap=0>2:1>3:2>0:3>1`, bays 1 and 4 checked under DSM (#15).
- **Fans**: two, duty set on the microcontroller (`V<nn>`, as the other models); DSM's
  `fan_fail` inputs are north GPIO 17 and 16, read as pulse tachometers, as on the DS920+.
  These two pads cannot be used as interrupts (`pin 17 cannot be used as IRQ`, error -EPERM in
  the kernel log): the driver polls them instead, 840 and 870 rpm at 20 % on a unit (#15).
  Curves: DSM's two fan modes for this model (disks, M.2, CPU), in synohwd.
- **Disk LEDs**: TI LP3943 described in ACPI (LED3943, as on the DS920+), output 2n green and
  2n+1 orange of bay n+1, lit when the output sinks (DSM's driver has no inverted mode for this
  model); enable line north GPIO 14, high.
- **Front LED brightness**: as DSM does on this model: the SMBus of the SoC (as on the
  DS920+), address 0x2e, register 0, levels 0x7d (off), 0x4c, 0x46, 0x40 (default).
- **Microcontroller**: LPSS UART 1 (PCI 00:18.1, 8086:5abe; ttyS1 under DSM), 9600 8N1, the
  same commands as the other models, 'C' before a restart and '1' before a power-off. The
  serial console is LPSS UART 2 (00:18.2, ttyS2 under DSM, 115200 8N1). UART 0 (00:18.0) is
  not the microcontroller on this model.
- **RTC**: Seiko S-35390A described in ACPI (RTC35390, on LPSS I2C 0), as on the DS920+.
- **USB VBUS**: north GPIO 13 (USB 2 port 1, USB 3 port 3) and 11 (USB 2 port 2, USB 3 port 1),
  active high. The boot flash is on port 4 of the xHCI.
- **Network**: two Intel I211 (igb). DSM's eth0 (LAN 1) is behind root port 00:13.3, eth1
  behind 00:14.0: the platform driver gives them the `macs=` addresses by root port, since their
  bus numbers move with the M.2 slots in use (02/03:00.0 with none, 03/04:00.0 with slot 2,
  04/05:00.0 with both; measured under DSM, #15).
- **M.2**: two NVMe slots (`supportnvme`): slot 1 behind root port 00:13.1, slot 2 behind
  00:13.2, power limits 13.2 W and 6.6 W, as DSM sets on this model. The slots were
  measured under DSM 7.4.1 with both filled (#15); with slot 1 empty its root port does not
  appear at all (reported there). synohwd's slot map and `nvme-power-limit` use them.
- **Boot flash**: GRUB 2 (`GRUB_VER` grub-2.x), `EFI/boot/SynoBootLoader.conf` on synoboot1.
  120 MiB, GPT, synoboot1 FAT 32 MiB, synoboot2 ext2 84 MiB, with the volume ids of the DS920+
  and DS923+ (FAT 10EE-589C, ext2 45e5b07d-...): measured under DSM 7.3.2 (#15).

## Kernel

`kernel/src/drivers/platform/x86/synology_nas.c`, table `ds918plus`: the GPIOs above on
`INT3452:00` and `INT3452:02` (pinctrl-broxton, built in), disks one at a time 5 s apart, the
RTC35390 client replaced by an s35390a one, the microcontroller bytes on LPSS UART 1 and the
MAC addresses by root port. The LP3943 driver (`leds-synology-lp3943`) binds to LED3943 as on
the DS920+.

DSM reads the presence pins without requesting them. Under Linux a pad that the firmware
leaves to another owner (the west pads are those of the sensor hub) cannot be requested: the
driver then logs it and treats that bay as having no presence pin, powered at boot (as DSM
powers all its bays) and not hot-plugged.

## DX517 on the eSATA port

Driver `synology_eunit_9705`, hwmon `synology_dx517`, LEDs `syno-eunit1:orange:diskN`. Measured
on a DS918+ (#15):

- One 88SM9705 on port 2 of the 88SE9215 (01:00.0), unit ID 0x15. Its GPIO block stays in the
  power-on state (0x3a0 0, 0x3a4 0x107c0, 0x3ac 0) until the driver sets it up; until then the
  tray LEDs are off. Set up, they are green and blink with activity.
- `pages` after the set-up: `15 00 f0 01 01` (no fan alarm, fans at the middle level).
- The fans follow the three levels (last byte 00 full, 01 middle, 02 low), and the orange LEDs
  1-5 light up in tray order.

These were measured with the module parameters `ports`, `unconfirmed_writes=1` and
`setup_unidentified=1`. The driver now needs none of them; that automatic start, and the fan
levels set by `synohwd`, have not run on a unit yet.

Fan levels, as DSM does with this unit: low, middle from 48 °C, full from 58 °C, by the hottest
disk of the unit; shutdown at 61 °C.

## DS1019+

As DSM does on this model, together with the hardware reports in #24 (BIOS M.412). Everything
not listed here is as on the DS918+.

- **Bays**: five. Bays 1-4 have the DS918+ pins; bay 5 has its presence on west line 22
  (ISH_GPIO_6, DSM 177) and its power on west line 18 (ISH_GPIO_2, DSM 173). DSM spins the
  disks up in two groups, 3 then 2 bays, 9 s apart (`syno_spinup_group=3,2`,
  `syno_spinup_group_delay=9`).
- **SATA**: bays 1-3 on ports 0-2 of a Marvell 88SE9235 (behind root port 00:13.0, its fourth
  port is the eSATA, `esataportcfg=0x20`), bays 4-5 on ports 0-1 of the SoC AHCI (00:12.0):
  DSM's `ahci_remap=0>3:1>4:2>0:3>1:4>2:5>5`. All five bays checked under DSM (#24).
- **Disk LEDs**: the LP3943 outputs 0-9 (green 2n, orange 2n+1 of bay n+1);
  `leds-synology-lp3943` registers five bays on this model.
- **Network**: two Realtek RTL8111 (r8169), behind the DS918+ root ports: eth0 (LAN 1) is
  03:00.0 behind 00:13.3 and eth1 04:00.0 behind 00:14.0 with both M.2 slots filled
  (measured under DSM, #24); the first and second `macs=` address in that order.
- **M.2**: slot 1 behind root port 00:14.1, slot 2 behind 00:13.2, power limits 13.2 W and
  6.6 W; the slots measured under DSM 7.4.1 with both filled (#24).
- **Fans**: the DS918+ curves, except M.2 at 50 % from 54 °C in DUAL_MODE_HIGH and CPU at 50 %
  from 70 °C, 99 % from 75 °C in DUAL_MODE_LOW.
- **Front LED brightness**, **boot flash** (GRUB 2, the same layout and volume ids),
  **microcontroller**, **console**, **RTC**, **USB VBUS**: as on the DS918+ (boot flash
  measured under DSM 7.4.1, #24).

Kernel: table `ds1019plus` in `synology_nas.c` (the `ds918plus` one with bay 5 and the spin-up
groups).

## To check on a unit

DS918+: hot-plug, scheduled power-on. DS1019+: everything, it has not been booted with synodeb yet.
