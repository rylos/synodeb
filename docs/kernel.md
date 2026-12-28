# Kernel

The kernel is a kernel.org release with Debian's configuration of that branch and the synodeb
drivers for the supported models. One kernel package serves every model.

Until November 2026 the packages were named after the first supported model:
`linux-image-ds923*` and `synology-ds923`, kernels `<version>-ds923`. Their transitional
packages were published until December 2026; a system still on those names moves over with
`sudo apt install synodeb linux-image-synodeb`.
The platform driver was renamed at the same time, from `synology_ds923` to `synology_nas`:
kernel parameters in `/etc/default/synodeb` (e.g. `synology_nas.spinup_delay=8`) take the new
prefix.

## Series

There are two, named as on [kernel.org](https://www.kernel.org/category/releases.html):

| metapackage | series | |
|---|---|---|
| `linux-image-synodeb-longterm` | longterm (6.18.y), projected end of life December 2028 | **default**, also installed as `linux-image-synodeb` |
| `linux-image-synodeb-stable` | the newest stable branch (7.3.y, then 7.4.y…) | newer features, each branch maintained for a few months only |

To follow the stable series: `sudo apt install linux-image-synodeb-stable` (plus
`linux-headers-synodeb-stable` if you build modules). With both installed, the DOM boots the
newest stable kernel; remove `linux-image-synodeb-stable` to go back to longterm.

## Updates

New releases of both series are built and published automatically, usually within a day of
their release on kernel.org. Install them with `sudo apt update && sudo apt full-upgrade`, then
reboot. A kernel update is never installed automatically, because it writes the DOM: when to
install one is up to you, and staying on a kernel for months is fine. To keep `full-upgrade`
from installing a new kernel together with the other updates, hold the metapackages of your
series, e.g. `sudo apt-mark hold linux-image-synodeb-longterm linux-headers-synodeb-longterm`
(`-stable` for the stable series; `linux-image-synodeb` follows them),
and `apt-mark unhold` them when you want to update. The repository
keeps the two newest kernels of each series.

[`kernels.json`](https://rylos.github.io/synodeb/kernels.json) lists every published kernel
with the synodeb changes to the kernel sources and the CVEs fixed upstream since the previous
kernel of its series (from the kernel's own CVE list), so a NAS manager can show what an
update brings before you install it. Its format is described in `tools/kernels-json.py`.
Almost every stable release fixes some CVEs: the list says what was fixed, not whether it
matters for a NAS.

The DOM keeps two kernels: if the new one does not boot, the next boot starts the previous one
and you get a notification. A normal boot never writes the DOM. A kernel update writes about
25 MB to the DOM; Synology does not publish its endurance, but even MLC flash should last
thousands of updates.

## Rolling the root back to a snapshot

The kernels on the DOM come from `/boot` of the running root. A btrfs snapshot taken before a
kernel update holds the older kernels and their `/lib/modules` only: booting it with the newer
kernel on the DOM leaves the kernel without its modules (no network, no disk or GPU drivers).
Before rebooting into a snapshot, mount it and copy its kernels to the DOM:

```sh
sudo synodeb-dom sync --root /mnt/snapshot
```

It copies the two kernels that root had chosen (its `/boot/vmlinuz` and `vmlinuz.old` links),
only if their modules are in it, makes DEBIAN the default boot entry and arms a kernel trial
when DEBIAN_OLD is there. The DOM is not touched when the snapshot lacks the modules of its
kernel, e.g. with `/boot` on a separate partition. To boot, the snapshot must then take the
place of the subvolume the boot entries name (`rootflags=subvol=@rootfs`, see
`sudo synodeb-dom status`).

## Headers and modules

For DKMS modules install `linux-headers-synodeb` (or `linux-headers-synodeb-stable`): it follows the
kernel of its series. ZFS (`zfs-dkms`) works with the longterm series only, until OpenZFS supports
the newest stable branch.

If a locally built module is refused with "Key was rejected by service", the firmware reports
Secure Boot as enabled (`journalctl -k -b | grep secureboot` shows `secureboot mode enabled`; seen
on the DS920+) and the kernel then accepts only modules signed with its own key. Set this in
`/etc/default/synodeb`, keeping any parameter already there:

```sh
CMDLINE="efi=noruntime"
```

then run `sudo synodeb-dom setup` and reboot. The kernel no longer reads the Secure Boot state from
the firmware, so it loads unsigned modules; EFI variables (`efibootmgr`) are not available with it.
A DS220+ runs ZFS this way
([#21](https://github.com/rylos/synodeb/issues/21#issuecomment-8129359761)).

## RAID arrays and kernel 7.x

RAID arrays created by a 7.x kernel record their logical block size in the md superblock, and a
stock 6.18 kernel refuses to assemble them. The synodeb longterm kernel carries a small patch
that reads and keeps that field, so these arrays work with both series. Moving such disks to
another machine needs a kernel newer than 6.18 there.

## Harmless boot messages

`journalctl -b -p err` shows a few errors on every boot that need no action:

| message | cause |
|---|---|
| `integrity: Problem loading X.509 certificate -74`, `Error adding keys to platform keyring UEFI:db` | the certificates in the firmware's UEFI `db` cannot be parsed. They are not needed: the synodeb modules are signed with a key built into the kernel |
| `md_update_sb: can't update sb for read-only array mdN` | an md array starts read-only until its first write; it then becomes active (`clean` in `mdadm --detail`) |
| `systemd[1]: bpf-restrict-fs: Failed to load BPF object: No such process` | the kernel is built without debug information, so without BTF. Only `RestrictFileSystems=` in a unit needs it; no unit of Debian trixie or synodeb uses it |
| `x86/cpu: SGX disabled or unsupported by BIOS` | the firmware leaves Intel SGX off (Gemini Lake, Apollo Lake); nothing in synodeb uses it |
| `blkmapd: open pipe file /run/rpc_pipefs/nfs/blocklayout failed` | `nfs-blkmap.service` from `nfs-common`, for pNFS block layout, which is not used. Same on any Debian; `sudo systemctl mask nfs-blkmap` silences it |
