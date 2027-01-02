# synodeb

<h3 align="center">
Debian 13 on Synology DS920+, DS923+ and DS423+, with the NAS hardware working:<br>
fans, LEDs, buttons, beeper, power schedule, UPS, watchdog, every bay and both M.2 slots.
</h3>

synodeb turns a Synology NAS into a plain **Debian trixie** server. A Linux kernel (6.18 LTS,
or the newest stable 7.3) with drivers for the NAS is started by its own boot loader, and the
official **Debian installer** runs over **SSH**. You choose disks, RAID, LVM and filesystems as
on any Debian machine. DSM can stay on its own disks, and one command switches between the two.

> [!TIP]
> **Want a web interface? Use synodeb with [rynas](https://github.com/rylos/rynas)**, the NAS
> manager made to work with it: storage, shares, snapshots, backups and Docker apps from the
> browser, with the NAS hardware fully integrated. It is now a **release candidate**:
> [install it in three commands](#web-interface-rynas).

<p align="center">
  <img src="docs/img/setup-menu.png" alt="synodeb-setup.sh menu on DSM" width="49%">
  <img src="docs/img/ssh-installer.png" alt="The Debian installer over SSH" width="49%">
</p>

> [!WARNING]
> Replacing the operating system of a NAS is risky. **You use synodeb at your own risk**: back
> up your data first, and keep the DOM backup that the setup script makes.

This project is not affiliated with, endorsed or supported by Synology Inc. "Synology",
"DiskStation" and "DSM" are trademarks of Synology Inc.

## Supported models

| model | CPU | status |
|---|---|---|
| **DS923+** | AMD Ryzen R1600 | supported, fully tested |
| **DS920+** | Intel Celeron J4125 | supported, fully tested |
| DS423+ | Intel Celeron J4125 | community: tested on the hardware by a user |
| DS1522+ | AMD Ryzen R1600 | work in progress: installed by users, last checks open |
| DS918+ | Intel Celeron J3455 | community: tested on the hardware by users |
| DS415+ | Intel Atom C2538 | work in progress: installed by a user, last checks open |
| DS2415+ | Intel Atom C2538 | work in progress: installed on a user's unit, boots from the DOM |
| DS220+ | Intel Celeron J4025 | community: tested on the hardware by a user (installer not tried yet) |
| DS1019+ | Intel Celeron J3455 | work in progress: not tried on a unit yet |
| DS916+ | Intel Pentium N3710 | work in progress: runs on a user's unit, but it restarted by itself with four disks ([#31](https://github.com/rylos/synodeb/pull/31)), cause not known yet |

`synodeb-setup.sh` refuses a model that is work in progress unless you add `--experimental`: only
do that if you can recover the NAS and want to help with testing. The DS720+ and DS1621+ are being
prepared ([#27](https://github.com/rylos/synodeb/issues/27),
[#25](https://github.com/rylos/synodeb/issues/25)).

More models are planned in [#7](https://github.com/rylos/synodeb/discussions/7): if you own one
and want to help, say hello there. [Adding a model](docs/porting.md) lists what a new model needs.

## What works

On the supported models:

- **Boot** from the internal DOM through the Synology boot loader; DSM stays bootable.
- **Disks**: every SATA bay with DSM-style staggered spin-up, hot-plug and activity LEDs; both
  M.2 NVMe slots with the DSM power limit.
- **Network**: the onboard ports; on the DS923+ also the E10G22-T1-Mini 10 GbE card.
- **Front panel**: power and status LEDs, beeper, power button (clean shutdown), reset button,
  LED brightness on a schedule (DS920+ and DS923+).
- **Fans** on the DSM curves, with failure alerts.
- **Power**: power off and reboot, power on after an AC loss, scheduled power on, hardware
  watchdog.
- **UPS** over USB with a DSM-like Safe Mode; optional network UPS server.
- **Kernel updates** from the synodeb apt repository; a kernel that does not boot falls back to
  the previous one by itself.
- **Notifications** by e-mail, Telegram or ntfy (SMART, RAID, fans, UPS, failed services).
- **DSM volumes** readable from Debian, to copy the data over.
- **Hardware video transcoding** on the DS920+ (Intel iGPU, VA-API/QSV).

## Quick start

You need DSM 7 with SSH enabled (*Control Panel → Terminal & SNMP*), an administrator account
and internet access.

1. **Back up your data.**
2. **On DSM**, over SSH:

   ```sh
   curl -fsSLO https://raw.githubusercontent.com/rylos/synodeb/main/synodeb-setup.sh
   sudo bash synodeb-setup.sh install
   ```

   It backs up the DOM, asks before writing it and prints how to connect to the installer.
   **Copy the DOM backup off the NAS.**
3. **Reboot** (`sudo reboot`). After 2-3 minutes one long beep: the installer is ready.
4. **Connect** with the command and one-time password the script printed, choose
   *Start installer* and install Debian. Leave the DOM (the 128 MB disk) alone; to keep DSM,
   install on a disk DSM does not use. A pause of several minutes at 15% of the last step is
   normal.
5. The NAS reboots into Debian: `ssh <user>@<address>`.
6. **Recommended:** add the [web interface](#web-interface-rynas).

Until the installation completes, any reboot brings DSM back. Details, partitioning advice
and troubleshooting: [docs/install.md](docs/install.md).

**Switching:** from Debian `sudo synodeb-dom default dsm && sudo reboot`, from DSM
`sudo bash synodeb-setup.sh boot debian && sudo reboot`.

## Web interface: rynas

synodeb runs the hardware; [**rynas**](https://github.com/rylos/rynas) (release candidate) turns the
Debian system into a NAS you manage from the browser. It is free software, optional, and the
recommended companion of synodeb.

<p align="center">
  <a href="https://github.com/rylos/rynas"><img src="https://raw.githubusercontent.com/rylos/rynas/main/docs/screenshots/storage.png" alt="The storage page of rynas, with the bays of the NAS" width="80%"></a><br>
  <sub>Demo data on simulated hardware</sub>
</p>

It detects synodeb by itself, with nothing to configure:

- **Hardware**: the chassis with its bays, fan modes, LEDs and power schedule.
- **Notifications**: the synodeb alerts (disks, RAID, fans, UPS, failed services) arrive in rynas,
  which sends them on; while it is not running, synodeb uses its own channels.
- **Kernel updates**: you choose when to install the kernels synodeb publishes.
- **The rest of a NAS**: RAID with drives of mixed sizes, SMB and NFS shares, snapshots, encrypted
  backups, a file manager, Docker apps, users and HTTPS.

On the installed Debian:

```sh
sudo curl -fsSL -o /etc/apt/sources.list.d/rynas.sources \
  https://raw.githubusercontent.com/rylos/rynas/main/packaging/apt/rynas.sources
sudo apt update
sudo apt install rynas
```

Then open `https://<address>:8443/` and sign in with an administrator account of the NAS (the browser
warns once about the certificate). Problems with rynas go to
[its own issues](https://github.com/rylos/rynas/issues).

## Documentation

- [Installation](docs/install.md): steps, choosing disks, keeping DSM, `synodeb-setup.sh`
- [On the installed system](docs/usage.md): commands, configuration, UPS, notifications
- [Kernel](docs/kernel.md): series, updates, headers and DKMS
- [Boot method stage1](docs/stage1.md): an optional way to boot: a small kernel on the DOM starts the installed one with kexec
- [How it works and building](docs/development.md): DOM, drivers, build, CI, models
- [Serial console](docs/serial.md), for debugging
- [Adding a model](docs/porting.md): what a new model needs, support tiers
- Hardware notes per platform: [r1000](platforms/r1000/README.md) (DS923+, DS1522+),
  [geminilake](platforms/geminilake/README.md) (DS920+, DS423+, DS220+),
  [apollolake](platforms/apollolake/README.md) (DS918+, DS1019+),
  [avoton](platforms/avoton/README.md) (DS415+),
  [braswell](platforms/braswell/README.md) (DS916+)

## Known limitations

- No root on an encrypted volume (it cannot be unlocked without a console); encrypt data
  volumes instead.
- ZFS only with the longterm kernel; if its modules are refused, see
  [Headers and modules](docs/kernel.md#headers-and-modules).
- Expansion units: the DX1215 works on the DS2415+ (fans by the temperature of its disks, fan
  alarms, bay LEDs), the DX517 on the DS918+. Others: experimental driver, not confirmed.
- The NAS is reached over the network only; the serial console is for debugging.

Problems go to the [issues](https://github.com/rylos/synodeb/issues), questions and ideas to the
[discussions](https://github.com/rylos/synodeb/discussions).

## Related projects

- [abb-agent](https://github.com/rylos/abb-agent): an agent for Synology Active Backup for
  Business that runs on any Linux distribution and kernel, with no kernel module to build.

## Support the project

synodeb is developed in spare time. Supporting more models needs the hardware to test on, and
donations go towards that. You can buy me a beer 🍺 at this Ethereum address (ETH or any token
on Ethereum and on networks with the same addresses: Base, Arbitrum, Optimism, Polygon, BNB
Chain…):

```
0xF4dd2D015b913E30429974c2b82e15df5b92fB19
```

## License

GPL-2.0-only. See [LICENSE](LICENSE).
