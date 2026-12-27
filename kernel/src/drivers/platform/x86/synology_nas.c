// SPDX-License-Identifier: GPL-2.0
/*
 * Synology NAS platform driver (DS923+, the models in syno_dmi[], and the DS415+).
 * The DS220+ is a two-bay DS920+ (see ds220_gpios).
 *
 * The description below is that of the DS923+ (platform r1000). Other models
 * differ in the GPIO chip and pins, the bay count, the spin-up groups, the I2C
 * devices and the microcontroller UART: those are in a per-model table,
 * selected by DMI (struct syno_model). The DS920+ (platform geminilake) has
 * its GPIOs on INT3453:00 (bay power 20-23, presence 35-38, USB VBUS 29/30,
 * fan tachometers 39/40, disk LED enable 17), its RTC described in ACPI (RTC35390 on LPSS I2C 0)
 * and its microcontroller on LPSS UART 0 (PCI 00:18.0). Its Realtek NICs
 * carry no MAC address of their own: the Synology GRUB passes them on the
 * command line (macs=, from "vender" on the DOM), and DSM's order is kept.
 *
 * The DS918+ (platform apollolake, Celeron J3455) has its GPIOs on two
 * communities of the SoC: north INT3452:00 (UID 1: bay power 21, 20, 19, 9,
 * presence of bay 1 on 18, fan tachometers 17/16, disk LED enable 14, USB
 * VBUS 13/11) and west INT3452:02 (UID 3: presence of bays 2-4 on ISH_GPIO_8,
 * 5, 4, lines 24, 21, 20). DSM numbers them across the communities in ACPI
 * order (north 0-77, northwest 78-154, west 155-201): its 179/176/175 are
 * west lines 24/21/20. DSM powers the disks one at a time, 5 s apart, 3 s
 * before the probe. The RTC (ACPI RTC35390) and the disk LEDs (ACPI LED3943)
 * are those of the DS920+; the microcontroller is on LPSS UART 1 (PCI
 * 00:18.1, ttyS1 under DSM), the console on UART 2. Its Intel I211 NICs take
 * their addresses from macs=, told by their PCIe root ports (00:13.3 is
 * DSM's eth0, 00:14.0 eth1): their bus numbers move when an M.2 slot is used.
 * A presence pin the kernel refuses (a pad not owned by the host) leaves its
 * bay without one: powered at boot, as DSM powers all its bays, and not
 * hot-plugged.
 *
 * The DS1019+ is a five-bay DS918+ (see ds1019_gpios): bay 5 has its presence
 * on ISH_GPIO_6 (DSM 177, west line 22) and its power on ISH_GPIO_2 (DSM 173,
 * west line 18); DSM spins its disks up in two groups, 3 and 2, 9 s apart.
 * Its NICs are Realtek RTL8111, behind the same root ports as on the DS918+.
 *
 * The DS1522+ is a five-bay DS923+ (see ds1522_gpios, model.dtb of DSM
 * 7.4.1): bays 1-3 on JMB585 ports 2, 1, 0, bays 4-5 on the FCH SATA; bay 5
 * has its power on GPIO 91 and its presence on GPIO 16. DSM spins its disks
 * up in groups <2 1 1 1>, 11 s apart. Its four Realtek RTL8111 NICs sit behind
 * an ASMedia PCIe switch on root port 00:01.4 and carry no MAC address of
 * their own: DSM sorts them by PCI address and names them after netif_seq
 * "2 1 0 3", so eth0 is the one behind switch port 06.0, eth1 02.0, eth2 00.0
 * and eth3 0e.0. They are told by root port and switch port, as their bus
 * numbers move when the second M.2 slot (00:01.3) is used.
 *
 * The DS1621+ (platform v1000, Ryzen Embedded V1500B, board "Bilby") has six bays
 * on two JMB585 (behind 00:01.5 and 00:01.6, ports 1-3 each; port 0 of each is an
 * eSATA port) whose power and presence are not GPIOs of the FCH but the pins of a
 * TCA9555 I/O expander at 0x20 on the I2C bus of the RTC (AMDI0010 UID 3), as DSM's
 * DSM does on this model. The expander is driven the way
 * DSM drives it on this model (not yet checked on a unit running synodeb): both
 * ports configured 0xAA (even pins outputs, odd pins inputs); bay n (1-4) is
 * pin 2n-2 of port 0 for its power and pin 2n-1 for its presence, bays 5-6 the
 * same on port 1; power and presence are active low. DSM spins all six up at once (syno_spinup_group <6>,
 * delay 0). Its fans are on an ADT7490 at 0x2c on the same bus (adt7475 driver; DSM
 * drives pwm2 for both), the disk LEDs on the LP3943 described in ACPI (LED3943),
 * enabled by GPIO 86 (DSM's disk_led_ctrl), and the RTC is described in ACPI too
 * (RTC35390). Three USB slots: VBUS on GPIO 42, 11 and 12. Its four Realtek RTL8111
 * NICs (03:00.0-06:00.0, behind a PCIe switch on root port 00:01.1) carry no MAC
 * address of their own; DSM has no netif_seq for it, so its eth0-eth3 follow the
 * PCI order. The microcontroller is on AMDI0020:01, as on the DS923+.
 *
 * The DS415+ (platform avoton, Atom C2538) has no Synology DMI names (the BIOS
 * says Insyde "MohonPeak", as on the DS2415+, and with a boot loader that does
 * not pass the EFI tables there is no DMI at all): it is told by the Avoton
 * host bridge (8086:1f0c) together with its SiI3132 SATA controller
 * (1095:3132). Its GPIOs are those of the SoC's legacy block (gpio-ich,
 * "gpio_ich"): bay power 10, 15, 16, 17 (active high), presence 18, 28, 34, 44
 * (active low), fan tachometers 11 and 12, disk LED enable 49, NIC PHY reset
 * 53 (active low). DSM powers its
 * disks one at a time, 5 s apart, and waits 3 s before probing. The USB ports
 * have no VBUS switch. The disk LEDs are a TI LP3943 at 0x60 on the SMBus of
 * the SoC (i2c-i801), not described in ACPI and wired active low; the RTC is
 * the CMOS one (rtc-cmos, alarm with the day of the month). The front-panel
 * microcontroller is the legacy UART at I/O 0x2F8 (ttyS1, 1.8432 MHz clock),
 * 9600 8N1, and takes the same 'C' and '1' as the other models. The two Intel
 * NICs (igb) carry a placeholder MAC address: the macs= list gives theirs.
 * Their PHYs are held in reset while GPIO 53 is low. gpio-ich cannot read
 * output levels back on Avoton and starts its cache of them at zero, so the
 * first output write in GPIO bank 32-63 (the disk LED enable) would pull
 * GPIO 53 low with it: before that write the PHYs are reset the way DSM does
 * before loading igb (low 500 ms, then high), and the line stays requested
 * so that the cache keeps it high.
 *
 * Implements, following the DSM 7.4 GPL kernel sources and the model.dtb of
 * the DS923+ (platform "r1000", board "Bilby"), the parts of the hardware DSM
 * drives itself:
 *
 *  - Front/rear USB VBUS: GPIO 42 (usb_slot@1, ports 1-2/2-2) and GPIO 40
 *    (usb_slot@2, ports 1-3/2-3), active high. The firmware never powers
 *    them, so this is done first, before anything else in probe.
 *  - SATA bay power: one AMD FCH GPIO per bay (4, 5, 8, 9, active high).
 *    DSM powers a bay from ata_port_probe() only when its presence pin
 *    reports a disk, in spin-up groups <2 1 1> spaced by
 *    syno_spinup_group_delay (11 s), then waits 3 s before probing the
 *    link. This driver is built in and does the same before ahci loads,
 *    then follows hot-plug like DSM's disk monitor (200 ms debounce, spin-up delay
 *    between insertions). At power-off the bays are switched off one by one
 *    500 ms apart, after the disks have been stopped, like
 *    DSM does. A reboot leaves them powered.
 *  - Bay presence: GPIO 10, 11, 13, 14, active low.
 *  - Fan tachometers: GPIO 68 and 69 (DSM fan_fail pins, pulse type).
 *    They are counted here and published as fan1/fan2 with an alarm when a
 *    fan stops.
 *  - I2C devices on AMDI0010 UID 3: Seiko S-35390A RTC (0x30, alarm on the
 *    INT1 pin that powers the NAS on, like DSM) and the ATmega1608 disk
 *    LED controller (0x60). The BIOS does not describe them in ACPI.
 *  - Front-panel microcontroller on UART AMDI0020:01 (MMIO 0xFEDCA000):
 *    DSM's reboot syscall writes 'C' (SYSTEM_RESET_FROM_CPU) before a
 *    restart and '1' (CPU_GRANT_PIC_TO_POWER_OFF_SYSTEM) before a power-off.
 *    Without them the board does not come back from a reset. The bytes are
 *    sent from the sys-off prepare hooks, after all devices are shut down,
 *    and 'C' also before an emergency restart (panic, sysrq-b).
 *  - A "synology" hwmon device with the two fans and pwm1, the duty the
 *    synohwd daemon sets on the microcontroller.
 */

#include <linux/acpi.h>
#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/dmi.h>
#include <linux/hrtimer.h>
#include <linux/gpio/consumer.h>
#include <linux/gpio/machine.h>
#include <linux/hex.h>
#include <linux/hwmon.h>
#include <linux/i2c.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/jiffies.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/netdevice.h>
#include <linux/etherdevice.h>
#include <linux/pci.h>
#include <linux/pm_runtime.h>
#include <linux/platform_device.h>
#include <linux/property.h>
#include <linux/reboot.h>
#include <linux/serial_reg.h>
#include <linux/time64.h>
#include <linux/workqueue.h>
#include <asm/x86_init.h>

#define DRV_NAME	"synology-nas"
#define MAX_BAYS	6
#define NUM_USB		3
#define NUM_FANS	2
#define UP_UART_BAUD	9600	/* the microcontroller only answers at 9600 */

/* r1000: microcontroller on AMDI0020:01, dw-apb-uart, reg-shift 2, 48 MHz clock */
#define AMD_UP_BASE	0xfedca000
#define AMD_UP_SIZE	0x100
#define AMD_UP_CLK	48000000

/*
 * geminilake: microcontroller on LPSS UART 0 (PCI 00:18.0), 16550 registers
 * with reg-shift 2 in BAR 0 and the LPSS private registers at 0x200. Its
 * 100 MHz clock goes through an M/N divider: 100 MHz * 576 / 31250 is
 * 1.8432 MHz, divisor 12 for 9600 baud.
 */
#define LPSS_UP_DEVFN	PCI_DEVFN(0x18, 0)	/* default; struct syno_model up_devfn */
#define LPSS_PRIV	0x200
#define LPSS_CLOCK	(LPSS_PRIV + 0x00)	/* bit 0 enable, M 1-15, N 16-30, bit 31 update */
#define LPSS_RESETS	(LPSS_PRIV + 0x04)	/* bits 0-1: out of reset */
#define LPSS_UP_M	576
#define LPSS_UP_N	31250
#define LPSS_UP_CLK	1843200

/* avoton: microcontroller on the legacy 16550 at I/O 0x2F8 (ttyS1), 1.8432 MHz clock */
#define PIO_UP_PORT	0x2f8
#define PIO_UP_CLK	1843200

static bool force;
module_param(force, bool, 0444);
MODULE_PARM_DESC(force, "Load as a DS923+ even if DMI does not report a supported model");

static char *spinup_groups;
module_param(spinup_groups, charp, 0444);
MODULE_PARM_DESC(spinup_groups, "Bays powered together per spin-up group (default: the model's, DS923+ 2,1,1)");

static int spinup_delay = -1;
module_param(spinup_delay, int, 0444);
MODULE_PARM_DESC(spinup_delay, "Seconds between spin-up groups and hot-plugged disks (default: the model's, DSM DS923+ 11, DS415+ 5)");

/* spinup_delay, or the model's when not given */
static unsigned int spinup_secs;

static unsigned int settle_ms = 3000;
module_param(settle_ms, uint, 0444);
MODULE_PARM_DESC(settle_ms, "Wait after powering a group before SATA probe (DSM: 3000)");

static bool hotplug = true;
module_param(hotplug, bool, 0644);
MODULE_PARM_DESC(hotplug, "Power bays on insertion and off on removal");

static bool power_empty_bays;
module_param(power_empty_bays, bool, 0444);
MODULE_PARM_DESC(power_empty_bays, "Also power bays with no disk detected");

static unsigned int poll_ms = 200;
module_param(poll_ms, uint, 0644);
MODULE_PARM_DESC(poll_ms, "Presence polling interval in ms, at least 50 (3 equal reads = debounce)");

static unsigned int syno_poll_ms(void)
{
	return max(READ_ONCE(poll_ms), 50U);
}

static bool usb_vbus = true;
module_param(usb_vbus, bool, 0444);
MODULE_PARM_DESC(usb_vbus, "Enable VBUS on the USB ports at boot");

static bool microp_shutdown = true;
module_param(microp_shutdown, bool, 0644);
MODULE_PARM_DESC(microp_shutdown, "Tell the microcontroller about restart ('C') and power-off ('1') like DSM");

static unsigned int fan_pulses = 2;
module_param(fan_pulses, uint, 0444);
MODULE_PARM_DESC(fan_pulses, "Tachometer pulses per fan revolution");

#define AMD_GPIO	"AMDI0030:00"
#define GLK_GPIO	"INT3453:00"	/* Gemini Lake community northwest (UID 1) */
#define ICH_GPIO	"gpio_ich"	/* Avoton legacy GPIO block (lpc_ich + gpio-ich) */
#define APL_GPIO_N	"INT3452:00"	/* Apollo Lake community north (UID 1) */
#define APL_GPIO_W	"INT3452:02"	/* Apollo Lake community west (UID 3) */

static struct gpiod_lookup_table ds923plus_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(AMD_GPIO, 42, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 40, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 4, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 5, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 8, "power", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 9, "power", 3, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 10, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 11, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 13, "present", 2, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 14, "present", 3, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 68, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 69, "fan-tach", 1, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/* DS1522+ (model.dtb of DSM 7.4.1; bays 3-5 checked under DSM with board-map.sh, #11) */
static struct gpiod_lookup_table ds1522_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(AMD_GPIO, 42, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 40, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 4, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 5, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 8, "power", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 9, "power", 3, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 91, "power", 4, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 10, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 11, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 13, "present", 2, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 14, "present", 3, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 16, "present", 4, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(AMD_GPIO, 68, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 69, "fan-tach", 1, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/*
 * DS1621+ (as DSM does on this model): USB VBUS of usb_slot@1-3 (ports 1-2/2-2, 3-1/4-1,
 * 1-3/2-3), active high; disk LED enable 86 (DSM's disk_led_ctrl). The bays are on
 * the TCA9555 (struct syno_model tca9555), the fans on the ADT7490.
 */
static struct gpiod_lookup_table ds1621_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(AMD_GPIO, 42, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 11, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 12, "usb-vbus", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(AMD_GPIO, 86, "disk-led-ctrl", 0, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/* DS920+ (model.dtb of DSM 7.4.1, pins checked under DSM with a disk in bay 1) */
static struct gpiod_lookup_table ds920_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(GLK_GPIO, 29, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 30, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 20, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 21, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 22, "power", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 23, "power", 3, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 35, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(GLK_GPIO, 36, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(GLK_GPIO, 37, "present", 2, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(GLK_GPIO, 38, "present", 3, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(GLK_GPIO, 39, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 40, "fan-tach", 1, GPIO_ACTIVE_HIGH),
		/* DSM's disk_led_ctrl: the disk LEDs (LP3943) stay dark while it is low */
		GPIO_LOOKUP_IDX(GLK_GPIO, 17, "disk-led-ctrl", 0, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/*
 * DS423+ (model.dtb of DSM 7.4.1): the same pins as the DS920+ (power_pin_gpio 20-23,
 * detect_pin_gpio 35-38, usb vbus 29/30); fan tachometers 39/40 and the disk LED enable 17
 * are configured the same way under DSM (inputs 39/40, output 17 high).
 */
#define ds423_gpios ds920_gpios

/*
 * DS220+ (model.dtb of DSM 7.3.2): the first two bays of the DS920+ (power_pin_gpio 20/21,
 * detect_pin_gpio 35/36, usb vbus 29/30). Its one fan and the disk LED enable are not in
 * model.dtb: tachometer 39 and enable 17 as on the DS920+, measured on a unit.
 */
static struct gpiod_lookup_table ds220_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(GLK_GPIO, 29, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 30, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 20, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 21, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 35, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(GLK_GPIO, 36, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(GLK_GPIO, 39, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(GLK_GPIO, 17, "disk-led-ctrl", 0, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/*
 * DS415+: the GPIO numbers of the SoC's legacy block, the same in DSM and in
 * gpio-ich (bank 1: 0-31, bank 2: 32-63). Pin n is bay n: DSM's disk index,
 * which is the bay order of its SATA port map. No USB VBUS.
 */
static struct gpiod_lookup_table ds415plus_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(ICH_GPIO, 10, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(ICH_GPIO, 15, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(ICH_GPIO, 16, "power", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(ICH_GPIO, 17, "power", 3, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(ICH_GPIO, 18, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(ICH_GPIO, 28, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(ICH_GPIO, 34, "present", 2, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(ICH_GPIO, 44, "present", 3, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(ICH_GPIO, 11, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(ICH_GPIO, 12, "fan-tach", 1, GPIO_ACTIVE_HIGH),
		/* disk LED enable: the LP3943 LEDs stay dark while it is low */
		GPIO_LOOKUP_IDX(ICH_GPIO, 49, "disk-led-ctrl", 0, GPIO_ACTIVE_HIGH),
		/* the PHYs of both NICs are in reset while it is low */
		GPIO_LOOKUP_IDX(ICH_GPIO, 53, "nic-phy-reset", 0, GPIO_ACTIVE_LOW),
		{ }
	},
};

/*
 * DS918+ (synobios and kernel command line of DSM 7.3.2): DSM's pins 18, 179, 176, 175
 * (presence, active low) and 21, 20, 19, 9 (power, active high) are bays 1-4; fan_fail
 * 17/16 are pulse tachometers as on the DS920+ (DSM reads them the same way); USB VBUS
 * GPIO 13 (usb2 port 1, usb1 port 3) and 11 (usb2 port 2, usb1 port 1), active high.
 */
static struct gpiod_lookup_table ds918_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(APL_GPIO_N, 13, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 11, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 21, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 20, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 19, "power", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 9, "power", 3, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 18, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 24, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 21, "present", 2, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 20, "present", 3, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 17, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 16, "fan-tach", 1, GPIO_ACTIVE_HIGH),
		/* DSM's disk_led_ctrl: the disk LEDs (LP3943) stay dark while it is low */
		GPIO_LOOKUP_IDX(APL_GPIO_N, 14, "disk-led-ctrl", 0, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/*
 * DS1019+ (kernel command line of DSM 7.4.1, #24): the DS918+ pins for bays 1-4, bay 5
 * presence 177 (ISH_GPIO_6) and power 173 (ISH_GPIO_2); the rest as on the DS918+.
 */
static struct gpiod_lookup_table ds1019_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP_IDX(APL_GPIO_N, 13, "usb-vbus", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 11, "usb-vbus", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 21, "power", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 20, "power", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 19, "power", 2, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 9, "power", 3, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 18, "power", 4, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 18, "present", 0, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 24, "present", 1, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 21, "present", 2, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 20, "present", 3, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_W, 22, "present", 4, GPIO_ACTIVE_LOW),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 17, "fan-tach", 0, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 16, "fan-tach", 1, GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP_IDX(APL_GPIO_N, 14, "disk-led-ctrl", 0, GPIO_ACTIVE_HIGH),
		{ }
	},
};

/* What differs between the models this driver supports. */
enum syno_up { UP_AMD, UP_LPSS, UP_PIO };

struct syno_model {
	const char *name;
	unsigned int bays;		/* at most MAX_BAYS */
	const char *spinup_groups;	/* DSM's spin-up groups */
	unsigned int spinup_delay;	/* DSM's seconds between them */
	struct gpiod_lookup_table *gpios;
	const char *gpio_chip;		/* for messages */
	/*
	 * Where the S-35390A RTC is: an I2C adapter (by the ACPI HID/UID of its
	 * controller) on which the client is created, or the HID of an ACPI
	 * description of it, whose client is replaced by an "s35390a" one.
	 */
	const char *rtc_bus_hid, *rtc_bus_uid;
	const char *rtc_acpi_hid;
	bool atmega_leds;		/* ATmega1608 disk LED controller at 0x60 */
	/*
	 * TI LP3943 disk LEDs not described in ACPI (wired active low): created
	 * at 0x60 on the I2C adapter whose name starts with lp3943_bus.
	 */
	const char *lp3943_bus;
	/*
	 * I2C address of a TCA9555 that switches the bay power and reads the bay
	 * presence (DS1621+), on the adapter of rtc_bus_hid/rtc_bus_uid; 0: GPIOs.
	 */
	unsigned short tca9555;
	unsigned short adt7490;		/* fan controller there (DS1621+), 0: none */
	enum syno_up up;		/* microcontroller UART */
	unsigned int up_devfn;		/* UP_LPSS: its PCI function (0: 00:18.0) */
	/*
	 * Onboard NICs without a MAC address of their own, in the order of
	 * the macs= list (DSM's eth0, eth1, ...): PCI device names, or those of
	 * the bridges they sit right behind, or "<root port>/<slot>.<function>"
	 * for a NIC behind a PCIe switch (the root port above the switch and
	 * the switch port above the NIC).
	 */
	const char * const *nics;
	/* nics of another board revision, used when a device in nics is not a NIC */
	const char * const *nics_alt;
};

static const struct syno_model ds923plus = {
	.name = "DS923+",
	.bays = 4,
	.spinup_groups = "2,1,1",
	.spinup_delay = 11,
	.gpios = &ds923plus_gpios,
	.gpio_chip = AMD_GPIO,
	.rtc_bus_hid = "AMDI0010", .rtc_bus_uid = "3",
	.atmega_leds = true,
	.up = UP_AMD,
};

/* DSM: netif_seq "2 1 0 3" over the NICs in PCI order (behind switch ports 00.0, 02.0, 06.0, 0e.0) */
static const char * const ds1522_nics[] = {
	"0000:00:01.4/06.0", "0000:00:01.4/02.0", "0000:00:01.4/00.0", "0000:00:01.4/0e.0", NULL
};

static const struct syno_model ds1522plus = {
	.name = "DS1522+",
	.bays = 5,
	.spinup_groups = "2,1,1,1",
	.spinup_delay = 11,
	.gpios = &ds1522_gpios,
	.gpio_chip = AMD_GPIO,
	.rtc_bus_hid = "AMDI0010", .rtc_bus_uid = "3",
	.atmega_leds = true,
	.up = UP_AMD,
	.nics = ds1522_nics,
};

/* as DSM does on this model: eth0-eth3 (LAN 1-4) in PCI order */
static const char * const ds1621_nics[] = {
	"0000:03:00.0", "0000:04:00.0", "0000:05:00.0", "0000:06:00.0", NULL
};

static const struct syno_model ds1621plus = {
	.name = "DS1621+",
	.bays = 6,
	.spinup_groups = "6",
	.spinup_delay = 0,
	.gpios = &ds1621_gpios,
	.gpio_chip = AMD_GPIO,
	.rtc_bus_hid = "AMDI0010", .rtc_bus_uid = "3",
	.rtc_acpi_hid = "RTC35390",
	.tca9555 = 0x20,
	.adt7490 = 0x2c,
	.up = UP_AMD,
	.nics = ds1621_nics,
};

/*
 * DSM: eth0 (LAN 1) is the second NIC in PCI order, eth1 (LAN 2) the first: 03:00.0 and
 * 02:00.0, or 04:00.0 and 03:00.0 on revision r1, which has a second SATA controller
 * (bay 2) at 02:00.0.
 */
static const char * const ds920_nics[] = { "0000:03:00.0", "0000:02:00.0", NULL };
static const char * const ds920_r1_nics[] = { "0000:04:00.0", "0000:03:00.0", NULL };

static const struct syno_model ds920plus = {
	.name = "DS920+",
	.bays = 4,
	.spinup_groups = "2,1,1",
	.spinup_delay = 11,
	.gpios = &ds920_gpios,
	.gpio_chip = GLK_GPIO,
	.rtc_acpi_hid = "RTC35390",
	.up = UP_LPSS,
	.nics = ds920_nics,
	.nics_alt = ds920_r1_nics,
};

/* DSM: eth0 (LAN 1) is 02:00.0, eth1 (LAN 2) is 03:00.0, the reverse of the DS920+ */
static const char * const ds423_nics[] = { "0000:02:00.0", "0000:03:00.0", NULL };

static const struct syno_model ds423plus = {
	.name = "DS423+",
	.bays = 4,
	.spinup_groups = "2,1,1",
	.spinup_delay = 11,
	.gpios = &ds423_gpios,
	.gpio_chip = GLK_GPIO,
	.rtc_acpi_hid = "RTC35390",
	.up = UP_LPSS,
	.nics = ds423_nics,
};

/* DSM 7.3.2: eth0 (LAN 1) is 01:00.0, eth1 (LAN 2) is 02:00.0 */
static const char * const ds220_nics[] = { "0000:01:00.0", "0000:02:00.0", NULL };

/* model.dtb: syno_spinup_group <1 1>, syno_spinup_group_delay 11 */
static const struct syno_model ds220plus = {
	.name = "DS220+",
	.bays = 2,
	.spinup_groups = "1,1",
	.spinup_delay = 11,
	.gpios = &ds220_gpios,
	.gpio_chip = GLK_GPIO,
	.rtc_acpi_hid = "RTC35390",
	.up = UP_LPSS,
	.nics = ds220_nics,
};

/* DSM: eth0 (LAN 1) is 00:14.0, eth1 (LAN 2) is 00:14.1 (PCI order, as their placeholder MACs) */
static const char * const ds415_nics[] = { "0000:00:14.0", "0000:00:14.1", NULL };

static const struct syno_model ds415plus = {
	.name = "DS415+",
	.bays = 4,
	.spinup_groups = "1,1,1,1",
	.spinup_delay = 5,
	.gpios = &ds415plus_gpios,
	.gpio_chip = ICH_GPIO,
	.lp3943_bus = "SMBus I801 adapter",
	.up = UP_PIO,
	.nics = ds415_nics,
};

/* DSM: eth0 (LAN 1) behind root port 00:13.3, eth1 (LAN 2) behind 00:14.0 */
static const char * const ds918_nics[] = { "0000:00:13.3", "0000:00:14.0", NULL };

static const struct syno_model ds918plus = {
	.name = "DS918+",
	.bays = 4,
	.spinup_groups = "1,1,1,1",
	.spinup_delay = 5,
	.gpios = &ds918_gpios,
	.gpio_chip = APL_GPIO_N " and " APL_GPIO_W,
	.rtc_acpi_hid = "RTC35390",
	.up = UP_LPSS,
	.up_devfn = PCI_DEVFN(0x18, 1),
	.nics = ds918_nics,
};

/* DSM: eth0 (LAN 1) 03:00.0 behind 00:13.3, eth1 (LAN 2) 04:00.0 behind 00:14.0 (#24) */
static const struct syno_model ds1019plus = {
	.name = "DS1019+",
	.bays = 5,
	.spinup_groups = "3,2",
	.spinup_delay = 9,
	.gpios = &ds1019_gpios,
	.gpio_chip = APL_GPIO_N " and " APL_GPIO_W,
	.rtc_acpi_hid = "RTC35390",
	.up = UP_LPSS,
	.up_devfn = PCI_DEVFN(0x18, 1),
	.nics = ds918_nics,
};

/* the model found at init, used by probe and the I2C work */
static const struct syno_model *model;

struct syno_bay {
	struct gpio_desc *power;
	struct gpio_desc *present;
	bool has_power, has_present;	/* a GPIO or a TCA9555 pin */
	bool state;		/* debounced presence */
	bool pending;		/* last raw read differs from state */
	unsigned int stable;	/* equal raw reads since the change */
};

/* tachometer pulse counter of one fan, fed by syno_tach_irq */
struct syno_tach_count {
	atomic_t n;
	u64 last_ns;	/* last counted edge */
};

struct syno {
	struct device *dev;
	unsigned int nbays;
	struct syno_bay bay[MAX_BAYS];
	struct gpio_desc *vbus[NUM_USB];
	struct gpio_desc *tach[NUM_FANS];
	struct gpio_desc *disk_led_ctrl;	/* optional */
	struct syno_tach_count pulses[NUM_FANS];
	long fan_rpm[NUM_FANS];
	/*
	 * Tachometers without an IRQ (DS423+: BIOS M.901.00 leaves GPIO 39/40 in ACPI
	 * mode, where pinctrl-intel refuses IRQs): sampled by tach_timer in windows.
	 */
	bool tach_polled[NUM_FANS];
	int tach_last[NUM_FANS];
	unsigned int tach_edges[NUM_FANS];
	unsigned int tach_left;
	bool tach_busy;
	struct hrtimer tach_timer;
	unsigned long fan_stamp;
	long fan_pwm;
	unsigned long last_power_on;
	struct mutex lock;		/* bay power and debounce state */
	struct i2c_adapter *tca;	/* TCA9555 bays: its adapter */
	struct mutex tca_lock;		/* read-modify-write of its output ports */
	struct delayed_work poll;
	void __iomem *up;
	struct pci_dev *up_pci;		/* LPSS UART kept powered (UP_LPSS) */
	struct notifier_block emergency_nb;
};

/* ---------------------------------------------------------------- bays */

/*
 * TCA9555 bays (DS1621+), as DSM drives them: registers 0/1 input
 * ports, 2/3 output ports, 6/7 configuration (1 = input). Bay b (0-based) is on
 * port b / 4: its power on pin 2 * (b % 4), an output, low = on; its presence on
 * the next pin, an input, low = disk present.
 */
#define TCA9555_INPUT		0x00
#define TCA9555_OUTPUT		0x02
#define TCA9555_CONFIG		0x06
#define TCA9555_DSM_CONFIG	0xaa	/* even pins outputs, odd pins inputs */

static int syno_tca_read(struct syno *ds, u8 reg)
{
	union i2c_smbus_data data;
	int ret;

	ret = i2c_smbus_xfer(ds->tca, model->tca9555, 0, I2C_SMBUS_READ, reg,
			     I2C_SMBUS_BYTE_DATA, &data);
	return ret < 0 ? ret : data.byte;
}

static int syno_tca_write(struct syno *ds, u8 reg, u8 val)
{
	union i2c_smbus_data data = { .byte = val };

	return i2c_smbus_xfer(ds->tca, model->tca9555, 0, I2C_SMBUS_WRITE, reg,
			      I2C_SMBUS_BYTE_DATA, &data);
}

/* 1 = on/present, 0 = off/empty, < 0 = the expander did not answer */
static int syno_tca_bit(struct syno *ds, u8 reg, int bay, int pin)
{
	int val = syno_tca_read(ds, reg + bay / 4);

	return val < 0 ? val : !(val & BIT(2 * (bay % 4) + pin));
}

static int syno_tca_set_power(struct syno *ds, int bay, bool on)
{
	u8 reg = TCA9555_OUTPUT + bay / 4, bit = BIT(2 * (bay % 4));
	int val, ret;

	mutex_lock(&ds->tca_lock);
	val = syno_tca_read(ds, reg);
	ret = val < 0 ? val : syno_tca_write(ds, reg, on ? val & ~bit : val | bit);
	mutex_unlock(&ds->tca_lock);
	return ret;
}

static bool bay_powered(struct syno *ds, int bay)
{
	if (ds->tca)
		return ds->bay[bay].has_power &&
		       syno_tca_bit(ds, TCA9555_OUTPUT, bay, 0) > 0;
	return ds->bay[bay].power && gpiod_get_value_cansleep(ds->bay[bay].power) > 0;
}

/* 1 = disk present, 0 = empty, < 0 = unknown (no pin, or a read error) */
static int bay_read_present(struct syno *ds, int bay)
{
	if (!ds->bay[bay].has_present)
		return -ENODEV;
	if (ds->tca)
		return syno_tca_bit(ds, TCA9555_INPUT, bay, 1);
	return gpiod_get_value_cansleep(ds->bay[bay].present);
}

static bool bay_present(struct syno *ds, int bay)
{
	return bay_read_present(ds, bay) > 0;
}

static int bay_set_power(struct syno *ds, int bay, bool on)
{
	int ret;

	if (!ds->bay[bay].has_power)
		return -ENODEV;
	if (ds->tca)
		ret = syno_tca_set_power(ds, bay, on);
	else
		ret = gpiod_set_value_cansleep(ds->bay[bay].power, on);
	if (ret)
		return ret;
	if (on)
		ds->last_power_on = jiffies;
	dev_info(ds->dev, "bay %d power %s\n", bay + 1, on ? "on" : "off");
	return 0;
}

/* Same order and timing as DSM's ata_port_probe() spin-up groups. */
static void syno_spinup(struct syno *ds)
{
	unsigned int nbays = ds->nbays, group[MAX_BAYS] = { 0 }, sum = 0;
	int ngroups = 0, bay = 0, g, i;
	char *s, *buf, *tok;

	buf = kstrdup(spinup_groups ?: model->spinup_groups, GFP_KERNEL);
	s = buf;
	while (buf && (tok = strsep(&s, ",")) && ngroups < nbays) {
		unsigned int n;

		if (kstrtouint(tok, 10, &n) || !n)
			continue;
		n = min_t(unsigned int, n, nbays);
		group[ngroups++] = n;
		sum += n;
	}
	kfree(buf);
	/* bays beyond the configured groups: one more group, delayed like the others */
	if (sum < nbays)
		group[ngroups++] = nbays - sum;

	for (g = 0; g < ngroups && bay < nbays; g++) {
		bool powered_any = false;

		for (i = 0; i < group[g] && bay < nbays; i++, bay++) {
			int r = bay_read_present(ds, bay);
			bool present = r > 0;

			ds->bay[bay].state = present;
			if (!ds->bay[bay].has_power)
				continue;
			if (bay_powered(ds, bay)) {
				dev_info(ds->dev, "bay %d already powered (%s)\n",
					 bay + 1, present ? "disk present" : "empty");
				continue;
			}
			/*
			 * a bay without a usable presence pin, or whose presence cannot be
			 * read, is powered, as DSM powers all its bays
			 */
			if (!present && !power_empty_bays && r == 0)
				continue;
			if (!powered_any && g > 0 && spinup_secs &&
			    time_before(jiffies, ds->last_power_on + spinup_secs * HZ)) {
				dev_info(ds->dev, "delay %u s before spin-up group %d\n",
					 spinup_secs, g + 1);
				ssleep(spinup_secs);
			}
			if (!bay_set_power(ds, bay, true))
				powered_any = true;
		}
		if (powered_any && settle_ms)
			msleep(settle_ms);
	}
}

static void syno_bays_poll(struct syno *ds)
{
	int bay;

	mutex_lock(&ds->lock);
	for (bay = 0; bay < ds->nbays; bay++) {
		struct syno_bay *b = &ds->bay[bay];
		bool present;
		int r;

		if (!b->has_present)
			continue;
		r = bay_read_present(ds, bay);
		if (r < 0)
			continue;	/* unknown: leave the bay as it is */
		present = r;
		if (present == b->state) {
			b->pending = false;
			b->stable = 0;
			continue;
		}
		/* as DSM's disk monitor: act on a change only once it is stable */
		if (!b->pending) {
			b->pending = true;
			b->stable = 1;
			continue;
		}
		if (++b->stable < 3 || b->stable * syno_poll_ms() < 200)
			continue;
		if (present && hotplug && !power_empty_bays && b->has_power &&
		    !bay_powered(ds, bay) && spinup_secs &&
		    time_before(jiffies, ds->last_power_on + spinup_secs * HZ))
			continue;	/* another disk is spinning up: retry later */
		b->state = present;
		b->pending = false;
		b->stable = 0;
		dev_info(ds->dev, "bay %d: disk %s\n", bay + 1,
			 present ? "inserted" : "removed");
		if (!hotplug || !b->has_power)
			continue;
		if (present && !bay_powered(ds, bay))
			bay_set_power(ds, bay, true);
		else if (!present && !power_empty_bays && bay_powered(ds, bay))
			bay_set_power(ds, bay, false);
	}
	mutex_unlock(&ds->lock);
}

/* ---------------------------------------------------------------- fans */

/*
 * Edges closer than this to the last counted one are glitches: at a low duty the uP chops
 * the fan supply and the tach line bursts at 0.1-1.4 ms (DS220+ at 15 %: 150 instead of
 * ~70 edges/s), real edges are >= 6 ms apart below 5000 rpm. 3 ms still counts 10000 rpm.
 */
#define TACH_DEBOUNCE_NS	(3 * NSEC_PER_MSEC)

static irqreturn_t syno_tach_irq(int irq, void *data)
{
	struct syno_tach_count *c = data;
	u64 now = ktime_get_ns();

	if (now - c->last_ns < TACH_DEBOUNCE_NS)
		return IRQ_HANDLED;
	c->last_ns = now;
	atomic_inc(&c->n);
	return IRQ_HANDLED;
}

/*
 * Polled tachometers: 1 kHz for a 1 s window (a fan at 3000 rpm, 2 pulses per
 * revolution, still gives 5 samples per level), one window per fan cycle.
 */
#define TACH_SAMPLE_NS	NSEC_PER_MSEC
#define TACH_SAMPLES	1000

static enum hrtimer_restart syno_tach_sample(struct hrtimer *t)
{
	struct syno *ds = container_of(t, struct syno, tach_timer);
	int i;

	for (i = 0; i < NUM_FANS; i++) {
		int v;

		if (!ds->tach_polled[i])
			continue;
		v = gpiod_get_value(ds->tach[i]);
		if (v == 0 && ds->tach_last[i] == 1)
			ds->tach_edges[i]++;
		ds->tach_last[i] = v;
	}
	if (--ds->tach_left) {
		hrtimer_forward_now(t, ns_to_ktime(TACH_SAMPLE_NS));
		return HRTIMER_RESTART;
	}
	for (i = 0; i < NUM_FANS; i++)
		if (ds->tach_polled[i])
			WRITE_ONCE(ds->fan_rpm[i],
				   (long)ds->tach_edges[i] * 60 / max(fan_pulses, 1U));
	WRITE_ONCE(ds->tach_busy, false);
	return HRTIMER_NORESTART;
}

static void syno_fans_poll(struct syno *ds)
{
	unsigned long now = jiffies, elapsed = now - ds->fan_stamp;
	bool polled = false;
	int i;

	if (elapsed < 2 * HZ)
		return;
	for (i = 0; i < NUM_FANS; i++) {
		long n = atomic_xchg(&ds->pulses[i].n, 0);

		polled |= ds->tach_polled[i];
		if (ds->tach[i] && !ds->tach_polled[i])
			WRITE_ONCE(ds->fan_rpm[i],
				   n * 60 * HZ / (long)(elapsed * max(fan_pulses, 1U)));
	}
	ds->fan_stamp = now;
	if (polled && !READ_ONCE(ds->tach_busy)) {
		for (i = 0; i < NUM_FANS; i++) {
			ds->tach_edges[i] = 0;
			ds->tach_last[i] = -1;
		}
		ds->tach_left = TACH_SAMPLES;
		WRITE_ONCE(ds->tach_busy, true);
		hrtimer_start(&ds->tach_timer, ns_to_ktime(TACH_SAMPLE_NS), HRTIMER_MODE_REL);
	}
}

static void syno_poll(struct work_struct *work)
{
	struct syno *ds = container_of(to_delayed_work(work), struct syno, poll);

	syno_bays_poll(ds);
	syno_fans_poll(ds);
	queue_delayed_work(system_freezable_wq, &ds->poll, msecs_to_jiffies(syno_poll_ms()));
}

/* ---------------------------------------------------------------- microcontroller */

/*
 * 16550 registers of the microcontroller UART: 32-bit MMIO with reg-shift 2
 * (r1000, geminilake), or 8-bit I/O ports (avoton, mapped with ioport_map).
 */
static u32 syno_up_in(void __iomem *p, unsigned int reg)
{
	return model->up == UP_PIO ? ioread8(p + reg) : readl(p + (reg << 2));
}

static void syno_up_out(void __iomem *p, unsigned int reg, u32 val)
{
	if (model->up == UP_PIO)
		iowrite8(val, p + reg);
	else
		writel(val, p + (reg << 2));
}

/* Bounded busy wait for an LSR bit, in 10 us steps. */
static void syno_up_wait(void __iomem *p, u32 bit, unsigned int us)
{
	unsigned int i;

	for (i = 0; i < us / 10 && !(syno_up_in(p, UART_LSR) & bit); i++)
		udelay(10);
}

/*
 * Polled write on the microcontroller UART, used only once user space is
 * gone (sys-off prepare hooks). Divisor and line settings are reprogrammed
 * so the byte goes out at 9600 8N1 whatever the tty layer left behind.
 */
static void syno_up_write(struct syno *ds, u8 c)
{
	unsigned int clk = model->up == UP_LPSS ? LPSS_UP_CLK :
			   model->up == UP_PIO ? PIO_UP_CLK : AMD_UP_CLK;
	unsigned int div = DIV_ROUND_CLOSEST(clk, 16 * UP_UART_BAUD);
	void __iomem *p = ds->up;

	if (!p)
		return;
	/*
	 * Let whatever the tty layer queued go out first: changing the divisor
	 * mid-character garbles it. A full 64-byte FIFO at 9600 is ~67 ms.
	 */
	syno_up_wait(p, UART_LSR_TEMT, 100000);
	if (model->up == UP_LPSS) {
		u32 v = BIT(0) | (LPSS_UP_M << 1) | (LPSS_UP_N << 16);

		writel(3, p + LPSS_RESETS);
		writel(v, p + LPSS_CLOCK);
		writel(v | BIT(31), p + LPSS_CLOCK);
	}
	syno_up_out(p, UART_LCR, UART_LCR_DLAB | UART_LCR_WLEN8);
	syno_up_out(p, UART_DLL, div & 0xff);
	syno_up_out(p, UART_DLM, div >> 8);
	syno_up_out(p, UART_LCR, UART_LCR_WLEN8);
	syno_up_wait(p, UART_LSR_THRE, 10000);
	syno_up_out(p, UART_TX, c);
	syno_up_wait(p, UART_LSR_TEMT, 10000);
	mdelay(20);
}

static int syno_restart_prepare(struct sys_off_data *data)
{
	struct syno *ds = data->cb_data;

	if (microp_shutdown) {
		dev_info(ds->dev, "restart: notifying microcontroller\n");
		syno_up_write(ds, 'C');
	}
	return NOTIFY_DONE;
}

static int syno_emergency_restart(struct notifier_block *nb, unsigned long action, void *data)
{
	struct syno *ds = container_of(nb, struct syno, emergency_nb);

	if (microp_shutdown)
		syno_up_write(ds, 'C');	/* atomic context: no logging */
	return NOTIFY_DONE;
}

static void syno_emergency_unregister(void *data)
{
	unregister_emergency_restart_prep_notifier(data);
}

static int syno_power_off_prepare(struct sys_off_data *data)
{
	struct syno *ds = data->cb_data;

	if (microp_shutdown) {
		dev_info(ds->dev, "power-off: notifying microcontroller\n");
		syno_up_write(ds, '1');
	}
	return NOTIFY_DONE;
}

/* ---------------------------------------------------------------- sysfs */

static int attr_bay(struct device_attribute *attr)
{
	return attr->attr.name[3] - '1';
}

static ssize_t bay_power_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct syno *ds = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%d\n", bay_powered(ds, attr_bay(attr)));
}

static ssize_t bay_power_store(struct device *dev, struct device_attribute *attr,
			       const char *buf, size_t count)
{
	struct syno *ds = dev_get_drvdata(dev);
	bool on;
	int ret = kstrtobool(buf, &on);

	if (ret)
		return ret;
	mutex_lock(&ds->lock);
	ret = bay_set_power(ds, attr_bay(attr), on);
	mutex_unlock(&ds->lock);
	return ret ?: count;
}

static ssize_t bay_present_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct syno *ds = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%d\n", bay_present(ds, attr_bay(attr)));
}

#define BAY_ATTRS(n)								\
	static struct device_attribute dev_attr_bay##n##_power =		\
		__ATTR(bay##n##_power, 0644, bay_power_show, bay_power_store);	\
	static struct device_attribute dev_attr_bay##n##_present =		\
		__ATTR(bay##n##_present, 0444, bay_present_show, NULL)
BAY_ATTRS(1);
BAY_ATTRS(2);
BAY_ATTRS(3);
BAY_ATTRS(4);
BAY_ATTRS(5);
BAY_ATTRS(6);

static int vbus_get(struct syno *ds, int port)
{
	return ds->vbus[port] ? gpiod_get_value_cansleep(ds->vbus[port]) : -ENODEV;
}

static int vbus_set(struct syno *ds, int port, bool on)
{
	if (!ds->vbus[port])
		return -ENODEV;
	return gpiod_direction_output(ds->vbus[port], on);
}

/* usb_vbus: all slots ("a b", "a b c" with three, on read; one value for all on write) */
static ssize_t usb_vbus_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct syno *ds = dev_get_drvdata(dev);

	if (ds->vbus[2])
		return sysfs_emit(buf, "%d %d %d\n", vbus_get(ds, 0), vbus_get(ds, 1),
				  vbus_get(ds, 2));
	return sysfs_emit(buf, "%d %d\n", vbus_get(ds, 0), vbus_get(ds, 1));
}

static ssize_t usb_vbus_store(struct device *dev, struct device_attribute *attr,
			      const char *buf, size_t count)
{
	struct syno *ds = dev_get_drvdata(dev);
	bool on;
	int ret = kstrtobool(buf, &on);

	if (ret)
		return ret;
	ret = vbus_set(ds, 0, on);
	if (!ret)
		ret = vbus_set(ds, 1, on);
	if (!ret && ds->vbus[2])
		ret = vbus_set(ds, 2, on);
	return ret ?: count;
}
static DEVICE_ATTR_RW(usb_vbus);

/* usbN_vbus: one slot (DS923+: 1 = GPIO 42, ports 1-2/2-2; 2 = GPIO 40, ports 1-3/2-3) */
static int attr_usb(struct device_attribute *attr)
{
	return attr->attr.name[3] - '1';
}

static ssize_t usb_slot_vbus_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "%d\n", vbus_get(dev_get_drvdata(dev), attr_usb(attr)));
}

static ssize_t usb_slot_vbus_store(struct device *dev, struct device_attribute *attr,
				   const char *buf, size_t count)
{
	bool on;
	int ret = kstrtobool(buf, &on);

	if (ret)
		return ret;
	ret = vbus_set(dev_get_drvdata(dev), attr_usb(attr), on);
	return ret ?: count;
}

static struct device_attribute dev_attr_usb1_vbus =
	__ATTR(usb1_vbus, 0644, usb_slot_vbus_show, usb_slot_vbus_store);
static struct device_attribute dev_attr_usb2_vbus =
	__ATTR(usb2_vbus, 0644, usb_slot_vbus_show, usb_slot_vbus_store);
static struct device_attribute dev_attr_usb3_vbus =
	__ATTR(usb3_vbus, 0644, usb_slot_vbus_show, usb_slot_vbus_store);

static struct attribute *syno_attrs[] = {
	&dev_attr_bay1_power.attr, &dev_attr_bay1_present.attr,
	&dev_attr_bay2_power.attr, &dev_attr_bay2_present.attr,
	&dev_attr_bay3_power.attr, &dev_attr_bay3_present.attr,
	&dev_attr_bay4_power.attr, &dev_attr_bay4_present.attr,
	&dev_attr_bay5_power.attr, &dev_attr_bay5_present.attr,
	&dev_attr_bay6_power.attr, &dev_attr_bay6_present.attr,
	&dev_attr_usb_vbus.attr, &dev_attr_usb1_vbus.attr, &dev_attr_usb2_vbus.attr,
	&dev_attr_usb3_vbus.attr,
	NULL
};

/* bayN_* only for the bays the model has, usb*_vbus only with a VBUS switch */
static umode_t syno_attr_visible(struct kobject *kobj, struct attribute *attr, int n)
{
	struct syno *ds = dev_get_drvdata(kobj_to_dev(kobj));

	if (!strncmp(attr->name, "bay", 3) && attr->name[3] - '1' >= ds->nbays)
		return 0;
	if (!strncmp(attr->name, "bay", 3) && strstr(attr->name, "_present") &&
	    !ds->bay[attr->name[3] - '1'].has_present)
		return 0;		/* presence pin refused by the GPIO driver */
	if (!strncmp(attr->name, "usb", 3) && !ds->vbus[0] && !ds->vbus[1])
		return 0;		/* no VBUS switch (DS415+) */
	if (attr == &dev_attr_usb3_vbus.attr && !ds->vbus[2])
		return 0;		/* two USB slots */
	return attr->mode;
}

static const struct attribute_group syno_group = {
	.attrs = syno_attrs,
	.is_visible = syno_attr_visible,
};
__ATTRIBUTE_GROUPS(syno);

/* ---------------------------------------------------------------- hwmon */

/* fan1/fan2: tachometers; pwm1: duty set by synohwd on the microcontroller */
static umode_t syno_hwmon_visible(const void *data, enum hwmon_sensor_types type,
				   u32 attr, int channel)
{
	const struct syno *ds = data;

	if (type == hwmon_fan)
		return ds->tach[channel] ? 0444 : 0;
	if (type == hwmon_pwm && attr == hwmon_pwm_input)
		return 0644;
	return 0;
}

static int syno_hwmon_read(struct device *dev, enum hwmon_sensor_types type,
			    u32 attr, int channel, long *val)
{
	struct syno *ds = dev_get_drvdata(dev);

	if (type == hwmon_fan) {
		long rpm = READ_ONCE(ds->fan_rpm[channel]);

		if (rpm < 0)
			return -ENODATA;
		*val = attr == hwmon_fan_alarm ? rpm == 0 : rpm;
		return 0;
	}
	*val = READ_ONCE(ds->fan_pwm);
	return 0;
}

static int syno_hwmon_write(struct device *dev, enum hwmon_sensor_types type,
			     u32 attr, int channel, long val)
{
	struct syno *ds = dev_get_drvdata(dev);

	WRITE_ONCE(ds->fan_pwm, clamp_val(val, 0, 255));
	return 0;
}

static const struct hwmon_ops syno_hwmon_ops = {
	.is_visible = syno_hwmon_visible,
	.read = syno_hwmon_read,
	.write = syno_hwmon_write,
};

static const struct hwmon_channel_info * const syno_hwmon_info[] = {
	HWMON_CHANNEL_INFO(fan, HWMON_F_INPUT | HWMON_F_ALARM, HWMON_F_INPUT | HWMON_F_ALARM),
	HWMON_CHANNEL_INFO(pwm, HWMON_PWM_INPUT),
	NULL
};

static const struct hwmon_chip_info syno_hwmon_chip = {
	.ops = &syno_hwmon_ops,
	.info = syno_hwmon_info,
};

/* ---------------------------------------------------------------- I2C */

/* DS415+: an LP3943 LED is lit while its output is released */
static const struct property_entry syno_lp3943_props[] = {
	PROPERTY_ENTRY_BOOL("synology,leds-active-low"),
	{ }
};

static const struct software_node syno_lp3943_swnode = {
	.properties = syno_lp3943_props,
};

/* The S-35390A INT1 output is the one wired to the power-on logic. */
static const struct property_entry syno_rtc_props[] = {
	PROPERTY_ENTRY_BOOL("sii,alarm-int1"),
	{ }
};

static const struct software_node syno_rtc_swnode = {
	.properties = syno_rtc_props,
};

/*
 * r1000: the I2C bus AMDI0010 with _UID 3 carries the RTC and the LED
 * controller, which the BIOS does not describe (v1000: the TCA9555 of the
 * bays and the ADT7490 of the fans).
 */
static bool is_syno_adapter(struct device *dev)
{
	struct i2c_adapter *adap = i2c_verify_adapter(dev);
	struct acpi_device *adev;

	if (!model->rtc_bus_hid || !adap || !adap->dev.parent)
		return false;
	adev = ACPI_COMPANION(adap->dev.parent);
	return adev && acpi_dev_hid_uid_match(adev, model->rtc_bus_hid, model->rtc_bus_uid);
}

/* avoton: the SMBus of the SoC (i2c-i801, a module) carries the LP3943 */
static bool is_led_adapter(struct device *dev)
{
	struct i2c_adapter *adap = i2c_verify_adapter(dev);

	return model->lp3943_bus && adap &&
	       !strncmp(adap->name, model->lp3943_bus, strlen(model->lp3943_bus));
}

/*
 * geminilake: the BIOS describes the RTC in ACPI (RTC35390), but no RTC
 * driver knows that ID, and the S-35390A INT1 pin needs a property. The
 * ACPI client is an empty shell: it is replaced by an "s35390a" client at
 * the same address, with the property.
 */
static bool is_rtc_acpi_client(struct device *dev)
{
	struct i2c_client *client = i2c_verify_client(dev);
	struct acpi_device *adev;

	if (!model->rtc_acpi_hid || !client || client->dev.driver)
		return false;
	adev = ACPI_COMPANION(&client->dev);
	return adev && acpi_dev_hid_uid_match(adev, model->rtc_acpi_hid, NULL);
}

static int match_rtc_acpi_client(struct device *dev, const void *data)
{
	return is_rtc_acpi_client(dev);
}

static int match_adapter(struct device *dev, const void *data)
{
	return is_syno_adapter(dev);
}

static int match_led_adapter(struct device *dev, const void *data)
{
	return is_led_adapter(dev);
}

static int match_client_addr(struct device *dev, void *data)
{
	struct i2c_client *client = i2c_verify_client(dev);

	return client && client->addr == *(unsigned short *)data;
}

/* Create @info on @adap unless the address already has a client. */
static void syno_i2c_add(struct i2c_adapter *adap, struct i2c_board_info *info,
			  const char *what)
{
	struct i2c_client *client;

	if (device_for_each_child(&adap->dev, &info->addr, match_client_addr))
		return;
	client = i2c_new_client_device(adap, info);
	if (IS_ERR(client))
		pr_warn(DRV_NAME ": %s: %pe\n", what, client);
}

/*
 * The clients belong to the adapter, not to this driver: no pointer to them
 * is kept, they go away with the adapter and are created again when it comes
 * back. Only ever run from syno_i2c_work, so never concurrently.
 */
static void syno_i2c_register(struct work_struct *work)
{
	struct i2c_board_info rtc = {
		I2C_BOARD_INFO("s35390a", 0x30),
		.swnode = &syno_rtc_swnode,
	};
	struct i2c_board_info leds = { I2C_BOARD_INFO("atmega1608", 0x60) };
	struct i2c_board_info lp3943 = {
		I2C_BOARD_INFO("synology-lp3943", 0x60),
		.swnode = &syno_lp3943_swnode,
	};
	struct device *dev;

	dev = bus_find_device(&i2c_bus_type, NULL, NULL, match_led_adapter);
	if (dev) {
		syno_i2c_add(i2c_verify_adapter(dev), &lp3943, "LP3943 LEDs");
		put_device(dev);
	}

	dev = bus_find_device(&i2c_bus_type, NULL, NULL, match_rtc_acpi_client);
	if (dev) {
		struct i2c_client *client = i2c_verify_client(dev);
		struct i2c_adapter *adap = i2c_get_adapter(i2c_adapter_id(client->adapter));

		rtc.addr = client->addr;
		if (adap)
			i2c_unregister_device(client);
		put_device(dev);
		if (adap) {
			syno_i2c_add(adap, &rtc, "S-35390A RTC");
			i2c_put_adapter(adap);
		}
	}

	dev = bus_find_device(&i2c_bus_type, NULL, NULL, match_adapter);
	if (!dev)
		return;
	syno_i2c_add(i2c_verify_adapter(dev), &rtc, "S-35390A RTC");
	if (model->atmega_leds)
		syno_i2c_add(i2c_verify_adapter(dev), &leds, "ATmega1608 LEDs");
	if (model->adt7490) {
		struct i2c_board_info adt = { I2C_BOARD_INFO("adt7490", model->adt7490) };

		syno_i2c_add(i2c_verify_adapter(dev), &adt, "ADT7490 fan controller");
	}
	put_device(dev);
}

static DECLARE_WORK(syno_i2c_work, syno_i2c_register);

/*
 * The DesignWare I2C controller normally probes at subsys_initcall, before
 * this driver; if it shows up later, or again after an unbind, add the
 * clients from the work item (not from the notifier itself, which runs inside
 * the adapter's device_add()).
 */
static int syno_i2c_notify(struct notifier_block *nb, unsigned long action, void *data)
{
	if (action == BUS_NOTIFY_ADD_DEVICE &&
	    (is_syno_adapter(data) || is_led_adapter(data) || is_rtc_acpi_client(data)))
		schedule_work(&syno_i2c_work);
	return NOTIFY_DONE;
}

static struct notifier_block syno_i2c_nb = {
	.notifier_call = syno_i2c_notify,
};

/*
 * While the system clock is synchronized (NTP) the kernel writes it to the
 * hardware clock every 11 minutes: on x86 to the CMOS clock, and to rtc0
 * (RTC_SYSTOHC) only if that returns -ENODEV. Here rtc0 is the S-35390A: the
 * system clock is set from it at boot and it powers the NAS on, so it has to
 * be kept right too. The CMOS clock is written as before (the kernel reads it
 * early at boot), then -ENODEV sends the kernel on to rtc0.
 */
static int (*syno_set_cmos)(const struct timespec64 *now) __ro_after_init;

static int syno_set_wallclock(const struct timespec64 *now)
{
	syno_set_cmos(now);
	return -ENODEV;
}

/* ---------------------------------------------------------------- MAC addresses */

#define MAX_NICS	4
static const char * const *syno_nics;	/* the model's nics or nics_alt */
static u8 syno_macs[MAX_NICS][ETH_ALEN];
static unsigned int syno_nmacs;

/* macs=001132aabbcc,001132aabbcd: added by the Synology GRUB ("vender" command) */
static int __init syno_macs_setup(char *str)
{
	while (str && *str && syno_nmacs < MAX_NICS) {
		char *next = strchr(str, ',');

		if (next)
			*next++ = '\0';
		if (strlen(str) == 2 * ETH_ALEN &&
		    !hex2bin(syno_macs[syno_nmacs], str, ETH_ALEN) &&
		    is_valid_ether_addr(syno_macs[syno_nmacs]))
			syno_nmacs++;
		str = next;
	}
	return 1;
}
__setup("macs=", syno_macs_setup);

/* Is pdev the NIC that the nics[] entry nic names? */
static bool syno_nic_match(struct pci_dev *pdev, const char *nic)
{
	struct pci_dev *bridge = pci_upstream_bridge(pdev), *root;
	const char *slash = strchr(nic, '/');
	char port[8];

	if (!slash)
		return !strcmp(pci_name(pdev), nic) ||
		       (bridge && !strcmp(pci_name(bridge), nic));
	root = pcie_find_root_port(pdev);
	if (!bridge || !root || root == bridge ||
	    strlen(pci_name(root)) != slash - nic ||
	    strncmp(pci_name(root), nic, slash - nic))
		return false;
	snprintf(port, sizeof(port), "%02x.%x",
		 PCI_SLOT(bridge->devfn), PCI_FUNC(bridge->devfn));
	return !strcmp(port, slash + 1);
}

/* Are all of these (PCI device names) Ethernet controllers? */
static bool __init syno_nics_present(const char * const *nics)
{
	unsigned int domain, bus, slot, func;
	struct pci_dev *pdev;
	bool nic;

	for (; *nics; nics++) {
		if (sscanf(*nics, "%x:%x:%x.%x", &domain, &bus, &slot, &func) != 4)
			return false;
		pdev = pci_get_domain_bus_and_slot(domain, bus, PCI_DEVFN(slot, func));
		nic = pdev && pdev->class >> 8 == PCI_CLASS_NETWORK_ETHERNET;
		pci_dev_put(pdev);
		if (!nic)
			return false;
	}
	return true;
}

static int syno_netdev_event(struct notifier_block *nb, unsigned long action, void *ptr)
{
	struct net_device *ndev = netdev_notifier_info_to_dev(ptr);
	struct device *parent = ndev->dev.parent;
	struct sockaddr_storage ss = { .ss_family = ndev->type };
	unsigned int i;
	int ret;

	if (action != NETDEV_REGISTER || !parent || !dev_is_pci(parent))
		return NOTIFY_DONE;
	for (i = 0; syno_nics[i] && i < syno_nmacs; i++) {
		if (!syno_nic_match(to_pci_dev(parent), syno_nics[i]))
			continue;
		memcpy(ss.__data, syno_macs[i], ETH_ALEN);
		ret = dev_set_mac_address(ndev, &ss, NULL);
		if (ret)
			pr_warn(DRV_NAME ": %s: MAC address from macs=: %d\n", ndev->name, ret);
		else
			pr_info(DRV_NAME ": %s (%s): MAC address %pM from macs=\n",
				ndev->name, syno_nics[i], syno_macs[i]);
		break;
	}
	return NOTIFY_DONE;
}

static struct notifier_block syno_netdev_nb = {
	.notifier_call = syno_netdev_event,
};

/* ---------------------------------------------------------------- probe */

static void syno_up_release(void *data)
{
	struct pci_dev *pdev = data;

	pm_runtime_put(&pdev->dev);
	pci_dev_put(pdev);
}

/*
 * Map the microcontroller UART for the polled writes at restart/power-off.
 * The LPSS UART is a PCI device that runtime PM may power down when its tty
 * is closed (as it is at power-off): it is kept powered from here on.
 */
static void syno_up_map(struct syno *ds)
{
	struct pci_dev *up;

	if (model->up == UP_AMD) {
		ds->up = devm_ioremap(ds->dev, AMD_UP_BASE, AMD_UP_SIZE);
	} else if (model->up == UP_PIO) {
		/* the port belongs to the 8250 driver (ttyS1): no region request */
		ds->up = devm_ioport_map(ds->dev, PIO_UP_PORT, 8);
	} else {
		up = pci_get_domain_bus_and_slot(0, 0, model->up_devfn ?: LPSS_UP_DEVFN);
		if (up && up->vendor == PCI_VENDOR_ID_INTEL &&
		    pci_resource_len(up, 0) >= LPSS_PRIV + 0x10) {
			pm_runtime_get_sync(&up->dev);
			if (devm_add_action_or_reset(ds->dev, syno_up_release, up))
				return;
			ds->up_pci = up;
			ds->up = devm_ioremap(ds->dev, pci_resource_start(up, 0),
					      LPSS_PRIV + 0x10);
		} else {
			pci_dev_put(up);
		}
	}
	if (!ds->up)
		dev_warn(ds->dev, "microcontroller UART not mapped\n");
}

static void syno_tca_put(void *data)
{
	i2c_put_adapter(data);
}

/*
 * TCA9555 bays: find the adapter (it may probe after this driver: defer), then
 * configure the ports as DSM does. The output ports keep their value: after a
 * warm reboot the bays stay powered, after power-on they are all off.
 */
static int syno_tca_init(struct syno *ds)
{
	struct i2c_adapter *adap;
	struct device *dev;
	int i, out0, out1, ret;

	dev = bus_find_device(&i2c_bus_type, NULL, NULL, match_adapter);
	if (!dev)
		return -EPROBE_DEFER;
	adap = i2c_get_adapter(i2c_adapter_id(i2c_verify_adapter(dev)));
	put_device(dev);
	if (!adap)
		return -EPROBE_DEFER;
	ret = devm_add_action_or_reset(ds->dev, syno_tca_put, adap);
	if (ret)
		return ret;
	ds->tca = adap;
	out0 = syno_tca_read(ds, TCA9555_OUTPUT);
	out1 = syno_tca_read(ds, TCA9555_OUTPUT + 1);
	if (out0 < 0 || out1 < 0) {
		ds->tca = NULL;
		return out0 < 0 ? out0 : out1;
	}
	ret = syno_tca_write(ds, TCA9555_CONFIG, TCA9555_DSM_CONFIG);
	if (!ret)
		ret = syno_tca_write(ds, TCA9555_CONFIG + 1, TCA9555_DSM_CONFIG);
	if (ret) {
		ds->tca = NULL;
		return ret;
	}
	for (i = 0; i < ds->nbays; i++)
		ds->bay[i].has_power = ds->bay[i].has_present = true;
	dev_info(ds->dev, "bays on the TCA9555 at 0x%02x on %s (outputs %02x %02x)\n",
		 model->tca9555, dev_name(&adap->dev), out0, out1);
	return 0;
}

static int syno_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device *hwmon;
	struct gpio_desc *phy_reset;
	struct syno *ds;
	int i, ret;

	ds = devm_kzalloc(dev, sizeof(*ds), GFP_KERNEL);
	if (!ds)
		return -ENOMEM;
	ds->dev = dev;
	ds->nbays = model->bays;
	mutex_init(&ds->lock);
	mutex_init(&ds->tca_lock);
	ds->last_power_on = jiffies - spinup_secs * HZ - 1;
	platform_set_drvdata(pdev, ds);

	/* USB first: the boot device may sit behind these ports. */
	for (i = 0; i < NUM_USB; i++) {
		/* optional: the DS415+ has no VBUS switch */
		ds->vbus[i] = devm_gpiod_get_index_optional(dev, "usb-vbus", i, GPIOD_ASIS);
		/* pinctrl-amd not bound yet: come back later, never give up on USB */
		if (PTR_ERR(ds->vbus[i]) == -EPROBE_DEFER)
			return dev_err_probe(dev, -EPROBE_DEFER, "waiting for %s\n",
					     model->gpio_chip);
		if (IS_ERR(ds->vbus[i])) {
			dev_err(dev, "usb vbus gpio %d: %pe\n", i, ds->vbus[i]);
			ds->vbus[i] = NULL;
			continue;
		}
		if (ds->vbus[i] && usb_vbus) {
			ret = gpiod_direction_output(ds->vbus[i], 1);
			if (ret)
				dev_err(dev, "usb vbus %d on: %d\n", i, ret);
		}
	}

	if (model->tca9555) {
		ret = syno_tca_init(ds);
		if (ret == -EPROBE_DEFER)
			return dev_err_probe(dev, ret, "waiting for the I2C adapter of the bays\n");
		if (ret)
			dev_err(dev, "TCA9555 at 0x%02x: %d, bays not managed\n", model->tca9555, ret);
	}

	for (i = 0; i < ds->nbays && !model->tca9555; i++) {
		struct syno_bay *b = &ds->bay[i];

		b->present = devm_gpiod_get_index(dev, "present", i, GPIOD_IN);
		/* GPIO chip not bound yet (gpio-ich without USB VBUS, DS918+ west community) */
		if (PTR_ERR(b->present) == -EPROBE_DEFER)
			return dev_err_probe(dev, -EPROBE_DEFER, "waiting for %s\n",
					     model->gpio_chip);
		if (IS_ERR(b->present)) {
			dev_err(dev, "bay %d presence gpio: %pe, powered at boot, no hot-plug\n",
				i + 1, b->present);
			b->present = NULL;
		}
		b->has_present = b->present;
		b->power = devm_gpiod_get_index(dev, "power", i, GPIOD_ASIS);
		if (IS_ERR(b->power)) {
			dev_err(dev, "bay %d power gpio: %pe\n", i + 1, b->power);
			b->power = NULL;
			continue;
		}
		/* Keep the current level: a warm reboot leaves bays on. */
		ret = gpiod_direction_output(b->power, gpiod_get_value_cansleep(b->power) > 0);
		if (ret) {
			dev_err(dev, "bay %d power output: %d\n", i + 1, ret);
			b->power = NULL;
		}
		b->has_power = b->power;
	}

	/*
	 * DS415+: reset the NIC PHYs before the first output write in their GPIO
	 * bank (see the top of this file); igb is a module and probes later.
	 */
	phy_reset = devm_gpiod_get_optional(dev, "nic-phy-reset", GPIOD_OUT_HIGH);
	if (IS_ERR(phy_reset)) {
		dev_warn(dev, "NIC PHY reset gpio: %pe\n", phy_reset);
	} else if (phy_reset) {
		msleep(500);
		gpiod_set_value_cansleep(phy_reset, 0);
		dev_info(dev, "NIC PHYs reset\n");
	}

	/* models with a disk LED enable (DS920+, DS918+, DS415+, DS1621+): on, as DSM leaves it */
	ds->disk_led_ctrl = devm_gpiod_get_optional(dev, "disk-led-ctrl", GPIOD_OUT_HIGH);
	if (IS_ERR(ds->disk_led_ctrl)) {
		dev_warn(dev, "disk LED enable gpio: %pe\n", ds->disk_led_ctrl);
		ds->disk_led_ctrl = NULL;
	}

	for (i = 0; i < NUM_FANS; i++) {
		int irq;

		ds->fan_rpm[i] = -1;
		/* DS1621+: the tachometers are read by the ADT7490 */
		ds->tach[i] = devm_gpiod_get_index_optional(dev, "fan-tach", i, GPIOD_IN);
		if (!ds->tach[i])
			continue;
		if (IS_ERR(ds->tach[i])) {
			dev_warn(dev, "fan %d tach gpio: %pe\n", i + 1, ds->tach[i]);
			ds->tach[i] = NULL;
			continue;
		}
		irq = gpiod_to_irq(ds->tach[i]);
		ret = irq < 0 ? irq : devm_request_irq(dev, irq, syno_tach_irq,
						       IRQF_TRIGGER_FALLING,
						       i ? "syno-fan2" : "syno-fan1",
						       &ds->pulses[i]);
		if (ret) {
			dev_info(dev, "fan %d tach irq: %d, polling the gpio\n", i + 1, ret);
			ds->tach_polled[i] = true;
		}
	}
	hrtimer_setup(&ds->tach_timer, syno_tach_sample, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	ds->fan_stamp = jiffies;

	syno_up_map(ds);
	/*
	 * PRIO_DEFAULT: for the *_PREPARE chains any other priority must be unique, and
	 * PRIO_PLATFORM is already taken on the DS923+ (-EBUSY).
	 */
	ret = devm_register_sys_off_handler(dev, SYS_OFF_MODE_RESTART_PREPARE,
					    SYS_OFF_PRIO_DEFAULT, syno_restart_prepare, ds);
	if (!ret)
		ret = devm_register_sys_off_handler(dev, SYS_OFF_MODE_POWER_OFF_PREPARE,
						    SYS_OFF_PRIO_DEFAULT,
						    syno_power_off_prepare, ds);
	if (ret)
		dev_warn(dev, "sys-off handlers: %d\n", ret);
	ds->emergency_nb.notifier_call = syno_emergency_restart;
	if (!register_emergency_restart_prep_notifier(&ds->emergency_nb))
		devm_add_action_or_reset(dev, syno_emergency_unregister, &ds->emergency_nb);

	syno_spinup(ds);

	hwmon = devm_hwmon_device_register_with_info(dev, "synology", ds, &syno_hwmon_chip, NULL);
	if (IS_ERR(hwmon))
		dev_warn(dev, "hwmon: %pe\n", hwmon);

	INIT_DELAYED_WORK(&ds->poll, syno_poll);
	queue_delayed_work(system_freezable_wq, &ds->poll, msecs_to_jiffies(syno_poll_ms()));
	dev_info(dev, "Synology %s platform ready\n", model->name);
	return 0;
}

static void syno_remove(struct platform_device *pdev)
{
	struct syno *ds = platform_get_drvdata(pdev);

	cancel_delayed_work_sync(&ds->poll);
	hrtimer_cancel(&ds->tach_timer);
	/* Bay and USB power are left as they are: unbinding must not cut the disks. */
}

static void syno_shutdown(struct platform_device *pdev)
{
	struct syno *ds = platform_get_drvdata(pdev);
	int bay;

	cancel_delayed_work_sync(&ds->poll);
	hrtimer_cancel(&ds->tach_timer);
	if (system_state != SYSTEM_POWER_OFF)
		return;
	/* The disks are already stopped by sd_shutdown(). */
	for (bay = 0; bay < ds->nbays; bay++) {
		if (!bay_powered(ds, bay))
			continue;
		bay_set_power(ds, bay, false);
		msleep(500);
	}
}

static struct platform_driver syno_driver = {
	.driver = {
		.name = DRV_NAME,
		.dev_groups = syno_groups,
		/* the spin-up sleeps: let other built-in drivers go on meanwhile */
		.probe_type = PROBE_PREFER_ASYNCHRONOUS,
	},
	.probe = syno_probe,
	.remove = syno_remove,
	.shutdown = syno_shutdown,
};

static const struct dmi_system_id syno_dmi[] = {
	{
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology Inc."),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS923+"),
		},
		.driver_data = (void *)&ds923plus,
	},
	{
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology Inc."),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS1522+"),
		},
		.driver_data = (void *)&ds1522plus,
	},
	{
		/* BIOS M.012.00 (#25) */
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology Inc."),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS1621+"),
		},
		.driver_data = (void *)&ds1621plus,
	},
	{
		/* this BIOS (M.412.00) says "Synology", not "Synology Inc." */
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology"),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS920+"),
		},
		.driver_data = (void *)&ds920plus,
	},
	{
		/* BIOS M.034: vendor "Synology", as on the DS920+ */
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology"),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS918+"),
		},
		.driver_data = (void *)&ds918plus,
	},
	{
		/* BIOS M.412: vendor "Synology", as on the DS918+ */
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology"),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS1019+"),
		},
		.driver_data = (void *)&ds1019plus,
	},
	{
		/* BIOS M.901.00: vendor "Synology", as on the DS920+ */
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology"),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS423+"),
		},
		.driver_data = (void *)&ds423plus,
	},
	{
		/* BIOS M.312.00: vendor "Synology", as on the DS920+ */
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Synology"),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "DS220+"),
		},
		.driver_data = (void *)&ds220plus,
	},
	{ }
};
MODULE_DEVICE_TABLE(dmi, syno_dmi);

/*
 * DS415+: the DMI product name is a placeholder ("MohonPeak", as on the
 * DS2415+), or missing when the boot loader passes no EFI tables. The Avoton
 * host bridge with the SiI3132 tells it (the DS2415+ has a Marvell 88SE92xx).
 */
static const struct syno_model * __init syno_avoton_model(void)
{
	const char *product = dmi_get_system_info(DMI_PRODUCT_NAME);

	if (product && strcmp(product, "MohonPeak"))
		return NULL;
	if (pci_dev_present((const struct pci_device_id[]){
			{ PCI_DEVICE(PCI_VENDOR_ID_INTEL, 0x1f0c) }, { } }) &&
	    pci_dev_present((const struct pci_device_id[]){
			{ PCI_DEVICE(0x1095, 0x3132) }, { } }))
		return &ds415plus;
	return NULL;
}

/* Built in only (Kconfig bool): there is no exit path. */
static int __init syno_init(void)
{
	const struct dmi_system_id *id = dmi_first_match(syno_dmi);
	struct platform_device *pdev;
	int ret;

	if (id)
		model = id->driver_data;
	else
		model = syno_avoton_model();
	if (!model && force)
		model = &ds923plus;
	if (!model)
		return -ENODEV;
	if (model->bays > MAX_BAYS)
		return -EINVAL;
	spinup_secs = spinup_delay >= 0 ? spinup_delay : model->spinup_delay;

	/*
	 * The notifier stays registered for good, so the clients come back
	 * whenever the adapter does. The first scan is waited for, so that
	 * the RTC exists (as rtc0: there is no other RTC driver on this board)
	 * before rtc_hctosys runs at late_initcall.
	 */
	ret = bus_register_notifier(&i2c_bus_type, &syno_i2c_nb);
	if (ret)
		pr_warn(DRV_NAME ": i2c bus notifier: %d\n", ret);
	schedule_work(&syno_i2c_work);
	flush_work(&syno_i2c_work);

	if (model->rtc_bus_hid || model->rtc_acpi_hid) {
		syno_set_cmos = x86_platform.set_wallclock;
		x86_platform.set_wallclock = syno_set_wallclock;
	}

	/* NIC drivers are modules: their devices register long after this */
	syno_nics = model->nics;
	if (model->nics_alt && !syno_nics_present(model->nics) &&
	    syno_nics_present(model->nics_alt))
		syno_nics = model->nics_alt;
	if (syno_nics && syno_nmacs) {
		ret = register_netdevice_notifier(&syno_netdev_nb);
		if (ret)
			pr_warn(DRV_NAME ": netdevice notifier: %d\n", ret);
	}

	gpiod_add_lookup_table(model->gpios);
	ret = platform_driver_register(&syno_driver);
	if (ret)
		goto err_table;
	pdev = platform_device_register_simple(DRV_NAME, PLATFORM_DEVID_NONE, NULL, 0);
	if (IS_ERR(pdev)) {
		ret = PTR_ERR(pdev);
		goto err_drv;
	}
	return 0;

	/* the RTC and LED clients stay: they do not depend on the platform device */
err_drv:
	platform_driver_unregister(&syno_driver);
err_table:
	gpiod_remove_lookup_table(model->gpios);
	return ret;
}
module_init(syno_init);

MODULE_AUTHOR("Marco Ziliani <508111+rylos@users.noreply.github.com>");
MODULE_DESCRIPTION("Synology NAS platform (DS923+, DS1522+, DS1621+, DS920+, DS423+, DS918+, DS1019+, DS415+): bays, USB VBUS, fans, RTC/LED devices, microcontroller shutdown");
MODULE_LICENSE("GPL");
