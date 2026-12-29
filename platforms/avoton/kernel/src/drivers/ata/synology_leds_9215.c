// SPDX-License-Identifier: GPL-2.0
/*
 * Bay LEDs of the Synology DS2415+ (Atom C2538, platform "avoton").
 *
 * The twelve bays are on three Marvell 88SE9215 AHCI controllers, four ports
 * each, in PCI order. Their LEDs hang off the GPIO pins of the controllers,
 * reached through an index/data window in the AHCI BAR (0xa8 address, 0xac
 * data). The firmware leaves the pins unconfigured, so all bay LEDs are dark
 * until this driver sets them up. Measured on a DS2415+:
 *
 *  - pins 0-3, function "link and activity of port 0-3": the green LEDs,
 *    driven by the controller itself, not by software;
 *  - pins 4-7, function "follow the output register": the orange LEDs of
 *    port 0-3, output bit 4 + port, high = lit;
 *  - the orange LEDs also need GPIO 49 of the SoC (gpio_ich) high. While it
 *    is high, an orange pin that is not driven lights up, so the pins of all
 *    controllers are driven low before GPIO 49 goes high, and it goes low
 *    again when the driver leaves.
 *
 * bay = 4 * controller + port + 1. LEDs: syno:orange:disk1..12, on or off.
 * The LEDs of an expansion unit belong to synology_eunit_9705.
 *
 * The BIOS has placeholder DMI strings (or no DMI, without the EFI tables):
 * the board is told by its PCI devices as well, see leds_find_pci().
 */

#include <linux/device.h>
#include <linux/dmi.h>
#include <linux/gpio/consumer.h>
#include <linux/gpio/machine.h>
#include <linux/io.h>
#include <linux/leds.h>
#include <linux/libata.h>
#include <linux/module.h>
#include <linux/pci.h>
#include <linux/platform_device.h>
#include <linux/spinlock.h>

#include "ahci.h"

#define DRV_NAME	"synology-leds-9215"
#define NUM_CTRLS	3
#define NUM_PORTS	4
#define NUM_BAYS	(NUM_CTRLS * NUM_PORTS)

/* index/data window in the AHCI BAR, and the GPIO registers behind it */
#define MV_WIN_ADDR	0xa8
#define MV_WIN_DATA	0xac
#define MV_GPIO_OUT	0x07071020
#define MV_GPIO_OE	0x07071024	/* active low */
#define MV_GPIO_FUNC	0x07071058	/* 3 bits per pin */
/* pins 0-3: link/activity of ports 0-3; pins 4-7: follow MV_GPIO_OUT */
#define MV_FUNC_LEDS	0x00b6d8d1
#define MV_ORANGE(port)	BIT(4 + (port))

struct bay_ctrl {
	void __iomem *mmio;		/* ahci's mapping of its BAR */
	spinlock_t lock;		/* the window, and orange */
	u32 orange;			/* output bits that are on */
};

struct bay_led {
	struct led_classdev cdev;
	struct bay_ctrl *ctrl;
	unsigned int port;
	char name[24];
};

struct bay_leds {
	struct bay_ctrl ctrl[NUM_CTRLS];
	struct bay_led led[NUM_BAYS];
	struct gpio_desc *enable;	/* GPIO 49 */
};

static struct pci_dev *leds_pci[NUM_CTRLS];
static struct platform_device *leds_pdev;

/* Write one GPIO register; the index is put back. Caller holds c->lock. */
static void ctrl_write(struct bay_ctrl *c, u32 reg, u32 val)
{
	u32 idx = readl(c->mmio + MV_WIN_ADDR);

	writel(reg, c->mmio + MV_WIN_ADDR);
	writel(val, c->mmio + MV_WIN_DATA);
	writel(idx, c->mmio + MV_WIN_ADDR);
	readl(c->mmio + MV_WIN_ADDR);	/* flush */
}

static void ctrl_setup(struct bay_ctrl *c)
{
	unsigned long flags;

	spin_lock_irqsave(&c->lock, flags);
	ctrl_write(c, MV_GPIO_OUT, c->orange);
	ctrl_write(c, MV_GPIO_OE, 0);
	ctrl_write(c, MV_GPIO_FUNC, MV_FUNC_LEDS);
	spin_unlock_irqrestore(&c->lock, flags);
}

static void orange_set(struct led_classdev *cdev, enum led_brightness value)
{
	struct bay_led *led = container_of(cdev, struct bay_led, cdev);
	struct bay_ctrl *c = led->ctrl;
	unsigned long flags;

	spin_lock_irqsave(&c->lock, flags);
	if (value)
		c->orange |= MV_ORANGE(led->port);
	else
		c->orange &= ~MV_ORANGE(led->port);
	ctrl_write(c, MV_GPIO_OUT, c->orange);
	spin_unlock_irqrestore(&c->lock, flags);
}

static int leds_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct bay_leds *bl;
	int i, ret;

	bl = devm_kzalloc(dev, sizeof(*bl), GFP_KERNEL);
	if (!bl)
		return -ENOMEM;

	/* the device links order this after the probe of ahci */
	for (i = 0; i < NUM_CTRLS; i++) {
		struct device_driver *drv = leds_pci[i]->dev.driver;
		struct ata_host *host = pci_get_drvdata(leds_pci[i]);
		struct ahci_host_priv *hpriv;

		if (!drv || strcmp(drv->name, "ahci") || !host)
			return dev_err_probe(dev, -ENODEV, "%s not bound to ahci\n",
					     pci_name(leds_pci[i]));
		hpriv = host->private_data;
		bl->ctrl[i].mmio = hpriv->mmio;
		spin_lock_init(&bl->ctrl[i].lock);
	}

	/* low until every orange pin is driven; nothing written if it is not there yet */
	bl->enable = devm_gpiod_get(dev, "enable", GPIOD_OUT_LOW);
	if (IS_ERR(bl->enable))
		return dev_err_probe(dev, PTR_ERR(bl->enable), "orange LED enable GPIO\n");

	for (i = 0; i < NUM_CTRLS; i++)
		ctrl_setup(&bl->ctrl[i]);
	platform_set_drvdata(pdev, bl);

	for (i = 0; i < NUM_BAYS; i++) {
		struct bay_led *led = &bl->led[i];

		led->ctrl = &bl->ctrl[i / NUM_PORTS];
		led->port = i % NUM_PORTS;
		snprintf(led->name, sizeof(led->name), "syno:orange:disk%d", i + 1);
		led->cdev.name = led->name;
		led->cdev.max_brightness = 1;
		led->cdev.brightness_set = orange_set;
		ret = devm_led_classdev_register(dev, &led->cdev);
		if (ret)
			return dev_err_probe(dev, ret, "%s\n", led->name);
	}
	gpiod_set_value_cansleep(bl->enable, 1);
	dev_info(dev, "LEDs of bays 1-%d on %s, %s, %s\n", NUM_BAYS,
		 pci_name(leds_pci[0]), pci_name(leds_pci[1]), pci_name(leds_pci[2]));
	return 0;
}

/* The green LEDs keep working: the controllers stay set up. */
static void leds_remove(struct platform_device *pdev)
{
	struct bay_leds *bl = platform_get_drvdata(pdev);

	gpiod_set_value_cansleep(bl->enable, 0);
}

/* the controllers may have lost their GPIO setup in a suspend */
static int leds_resume(struct device *dev)
{
	struct bay_leds *bl = dev_get_drvdata(dev);
	int i;

	for (i = 0; i < NUM_CTRLS; i++)
		ctrl_setup(&bl->ctrl[i]);
	gpiod_set_value_cansleep(bl->enable, 1);
	return 0;
}

static DEFINE_SIMPLE_DEV_PM_OPS(leds_pm, NULL, leds_resume);

static struct platform_driver leds_driver = {
	.driver = {
		.name = DRV_NAME,
		.pm = pm_sleep_ptr(&leds_pm),
	},
	.probe = leds_probe,
	.remove = leds_remove,
};

static struct gpiod_lookup_table leds_gpios = {
	.dev_id = DRV_NAME,
	.table = {
		GPIO_LOOKUP("gpio_ich", 49, "enable", GPIO_ACTIVE_HIGH),
		{ }
	},
};

/*
 * The host bridge of the Avoton SoC loads the module, with or without DMI.
 * DMI "MohonPeak" is Intel's name of the reference board, used by Synology's
 * Avoton models and by other boards.
 */
static const struct pci_device_id leds_pci_ids[] = {
	{ PCI_DEVICE(PCI_VENDOR_ID_INTEL, 0x1f0c) },
	{ }
};
MODULE_DEVICE_TABLE(pci, leds_pci_ids);

static void leds_put_pci(void)
{
	int i;

	for (i = 0; i < NUM_CTRLS; i++) {
		pci_dev_put(leds_pci[i]);
		leds_pci[i] = NULL;
	}
}

/*
 * The DS2415+: exactly three 88SE9215 (the bays) and one 88SE9235 (the
 * expansion port), as synology_eunit_9705 tells it. pci_get_device() returns
 * them in bus order, the order of the bays.
 */
static bool leds_find_pci(void)
{
	struct pci_dev *p = NULL;
	int n = 0, exp = 0;

	if (!pci_dev_present(leds_pci_ids))
		return false;
	while ((p = pci_get_device(PCI_VENDOR_ID_MARVELL_EXT, 0x9235, p)))
		exp++;
	while ((p = pci_get_device(PCI_VENDOR_ID_MARVELL_EXT, 0x9215, p))) {
		if (n < NUM_CTRLS)
			leds_pci[n] = pci_dev_get(p);
		n++;
	}
	if (n == NUM_CTRLS && exp == 1)
		return true;
	leds_put_pci();
	return false;
}

static int __init leds_init(void)
{
	const char *product = dmi_get_system_info(DMI_PRODUCT_NAME);
	int i, ret;

	if ((product && strcmp(product, "MohonPeak")) || !leds_find_pci())
		return -ENODEV;

	gpiod_add_lookup_table(&leds_gpios);
	leds_pdev = platform_device_register_simple(DRV_NAME, PLATFORM_DEVID_NONE, NULL, 0);
	if (IS_ERR(leds_pdev)) {
		ret = PTR_ERR(leds_pdev);
		goto err_put;
	}
	/* probe once ahci has bound the controllers, again after a rebind */
	for (i = 0; i < NUM_CTRLS; i++) {
		if (!device_link_add(&leds_pdev->dev, &leds_pci[i]->dev,
				     DL_FLAG_AUTOPROBE_CONSUMER)) {
			ret = -EINVAL;
			goto err_dev;
		}
	}
	ret = platform_driver_register(&leds_driver);
	if (ret)
		goto err_dev;
	return 0;

err_dev:
	platform_device_unregister(leds_pdev);
err_put:
	gpiod_remove_lookup_table(&leds_gpios);
	leds_put_pci();
	return ret;
}

static void __exit leds_exit(void)
{
	platform_driver_unregister(&leds_driver);
	platform_device_unregister(leds_pdev);
	gpiod_remove_lookup_table(&leds_gpios);
	leds_put_pci();
}

module_init(leds_init);
module_exit(leds_exit);

MODULE_DESCRIPTION("Bay LEDs of the Synology DS2415+ (Marvell 88SE9215 GPIOs)");
MODULE_LICENSE("GPL");
