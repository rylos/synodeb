# Boot method stage1 (optional)

By default the DOM starts the installed kernel itself (**direct**): a kernel update or an initramfs
rebuild is copied to the DOM. With **stage1** the DOM holds a small stage-1 kernel and initramfs that
start the installed kernel with `kexec`, and a kernel update writes `/boot/stage2/` on the disks.
Direct stays the default.

Stage1 starts two kernels, so the boot takes longer. Under QEMU without KVM the same stage 2 took 26 s
through stage1 and 6 s started directly. On a DS2415+ a reboot with stage1 took 86 s from the reboot
command to an SSH login.

The `BOOT_METHODS` line of a board file lists the methods a model may use. Stage1 was run on a DS2415+
(Avoton, with a local board file; the one in this repository lists the direct method only), not on a
DS923+. The Avoton models are work in progress (`--experimental`).

## How it works

On the DOM, `/synodeb` holds the stage-1 kernel and initramfs, new and previous, under the same file
names, boot entries (`DEBIAN`, `DEBIAN_OLD`) and kernel trial as the direct method. The installed
kernels stay in `/boot`; `/boot/stage2/` records the new and the previous one and has a kernel trial of
its own.

The stage-1 kernel is the newest installed synodeb kernel, so the driver that powers the bays and USB is
the one the direct method uses. Its initramfs is built on the NAS by
`mkinitramfs -d` on a copy of `/usr/share/synodeb/stage1` with the installed system's DOM trial and btrfs
degraded-mount scripts added. The standard initramfs-tools hooks run, so it may find the
root as the installed system's initramfs does (only an ext4 root on one disk was run).
`scripts/local-bottom/synodeb-stage1` then mounts `/boot` if it is separate, reads
`/boot/stage2/stage2.conf` and starts the kernel it names. If it cannot start one, the stage-1 kernel
carries on with its normal boot.

`/boot/stage2/stage2.conf` is shell syntax: `KERNEL=`, `INITRD=` and `CMDLINE=` (paths relative to the
file system that holds `stage2/`), plus `KERNEL_OLD=` and `INITRD_OLD=` for the previous kernel.

## Use it

Install `kexec-tools`, set `BOOT_METHOD="stage1"` in `/etc/default/synodeb`, run `synodeb-dom sync`,
`synodeb-dom stage1-update` and `synodeb-dom setup` as root in that order, and reboot.
On a new installation run `synodeb-setup.sh` with `install --boot stage1`.
To go back to direct, set `BOOT_METHOD="direct"` and run `synodeb-dom setup` and `synodeb-dom sync` as root.

`stage1-update` rebuilds the stage-1 initramfs when a newer kernel is installed, when `/etc/fstab`,
`/etc/mdadm/mdadm.conf`, `/etc/crypttab` or `/etc/default/synodeb` is newer than it, or with
`--rebuild`. `apt` does not run it: after a change of the root layout run it by hand.
`synodeb-dom status` shows both layers.

## Secure Boot

The stage-1 script loads the kernel with `kexec_file_load` first (`kexec -s`), then with `kexec_load`.
The configuration of the published kernel 6.18.66-19-synodeb has `CONFIG_LOCK_DOWN_KERNEL_FORCE_NONE=y`
and no `CONFIG_LOCK_DOWN_IN_EFI_SECURE_BOOT`, the option that locks a Debian kernel down when the
firmware reports Secure Boot. A kernel locked down some other way (`lockdown=integrity` in `CMDLINE`)
refuses `kexec_load` and accepts only a signed image from `kexec_file_load`. Under QEMU an unsigned
stage-2 kernel was refused that way, the script did not retry with `kexec_load`, and the stage-1 kernel
carried on with its normal boot. synodeb kernels are not signed. What the DS923+ firmware does with
Secure Boot is not verified.

## To check on a DS923+

- Does a new installation with the stage1 boot method make a DOM backup, and does the installed system come up?
- Does the stage-1 kernel see the disks (the serial console shows the stage-1 message that it starts the new kernel), and how long is the boot compared with direct?
- After a kernel update, does the status command show a trial armed on the disks, and are both DOM partitions unchanged (checksums before and after)?
- If the NAS loses power during the first boot of a new kernel, does the next boot start the previous kernel?
- Does setting the default to debian-old start the previous kernel after a reboot, and does debian bring the new one back?
- What does "Administer Secure Boot" in the firmware setup show, and does the boot work with it enabled?
- Does a restore from the backup give back the DOM of the first step byte for byte?
