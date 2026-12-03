#!/bin/bash
# tests/vm/stage1-qemu.sh: the stage1 boot method with a real stage-1 initramfs and a real synodeb kernel,
# under QEMU (no KVM needed, TCG). Runs in a debian:trixie container (use the Docker context of a build
# host: DOCKER_CONTEXT=name tests/vm/stage1-qemu.sh) and prints what it measured; the serial logs are
# printed in full. Needs network (the published synodeb kernel and packages from the apt repository).
#   1. the published kernel's configuration: lockdown, kexec, drivers
#   2. mkinitramfs -d /usr/share/synodeb/stage1 (the real one): size, contents
#   3. QEMU, the stage-1 kernel and initramfs started as the DOM's GRUB would (-kernel, -initrd), a root
#      disk with /boot/stage2 made by synodeb-dom sync: new kernel starts (trial), a new kernel that
#      panics falls back to the old one at the next boot, lockdown=integrity refuses the kexec
#   4. the same without busybox in the stage-1 initramfs (klibc tools only, as on a NAS without busybox) and
#      with /boot on a disk of its own: the new kernel starts, the trial is written to that disk, a new kernel
#      that panics falls back. Exits 1 if that case fails.
# It does not test Secure Boot firmware (no OVMF) or a signed kernel.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
if [ -z "${IN_CONTAINER:-}" ]; then
    tar -C "$ROOT" -c pkg tests/vm | docker ${DOCKER_CONTEXT:+--context "$DOCKER_CONTEXT"} run --rm -i -e IN_CONTAINER=1 debian:trixie \
        bash -c 'mkdir /work && tar -x -C /work && bash /work/tests/vm/stage1-qemu.sh'
    exit
fi
W=/work
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates gnupg initramfs-tools kexec-tools busybox-static \
    qemu-system-x86 e2fsprogs cpio xz-utils mdadm kmod python3 file >/dev/null
install -D -m 644 $W/pkg/synodeb/usr/share/keyrings/synodeb-archive-keyring.gpg /usr/share/keyrings/synodeb-archive-keyring.gpg
cp $W/pkg/synodeb/etc/apt/sources.list.d/synodeb.sources /etc/apt/sources.list.d/
apt-get update -qq
apt-get install -y -qq --no-install-recommends linux-image-synodeb-longterm >/dev/null 2>&1 || apt-get install -y --no-install-recommends linux-image-synodeb-longterm
V=$(cd /lib/modules && echo ./*synodeb* | cut -d' ' -f1); V=${V#./}
echo "== kernel $V"
echo "== 1. configuration of the published kernel"
grep -E '^(# )?CONFIG_(LOCK_DOWN|SECURITY_LOCKDOWN_LSM|KEXEC|SYNOLOGY_NAS|EXT4_FS|SATA_AHCI|EFI_RUNTIME_MAP|INTEGRITY_PLATFORM_KEYRING|SIGNED_PE_FILE|MODULE_SIG_FORCE)' /boot/config-$V || true
# the synodeb package files (no maintainer scripts): hooks, stage-1 directory, synodeb-dom
cp -a $W/pkg/synodeb/. /
echo "UUID=11111111-2222-3333-4444-555555555555 / ext4 defaults 0 1" > /etc/fstab
mkdir -p /out
echo "== 2. mkinitramfs -d /usr/share/synodeb/stage1"
# MODULES=dep reads the device of / : in a container that is an overlay file system and mkinitramfs
# stops ("workaround is MODULES=most"); tried first, then with MODULES=most (what the VM below uses)
# the configuration directory is made by synodeb-dom's own stage1_conf (the stage-1 directory plus the scripts of
# the installed system), which is what mkinitramfs -d gets on a NAS
die() { echo "$*"; exit 1; }
# shellcheck disable=SC2034  # used by stage1_conf
STAGE1CONF=/usr/share/synodeb/stage1 INITCONF=/etc/initramfs-tools
eval "$(sed -n '/^stage1_conf() {/,/^}/p' /usr/sbin/synodeb-dom)"
if declare -F stage1_conf > /dev/null; then stage1_conf
else echo "-- no stage1_conf in synodeb-dom: mkinitramfs -d gets the stage-1 directory as it is"; S1CONF=$STAGE1CONF; fi
set +e
mkinitramfs -d "$S1CONF" -o /out/stage1-initrd.dep "$V" 2>&1 | tail -4
echo "MODULES=dep in this container: mkinitramfs rc=${PIPESTATUS[0]}"
cp -a "$S1CONF" /tmp/s1
sed -i 's/^MODULES=dep/MODULES=most/' /tmp/s1/initramfs.conf
mkinitramfs -d /tmp/s1 -o /out/stage1-initrd.vm "$V" 2>&1 | tail -4
echo "MODULES=most: mkinitramfs rc=${PIPESTATUS[0]}"
set -e
ls -l /boot/vmlinuz-"$V" /out/stage1-initrd.vm
echo "-- stage-1 initramfs (MODULES=most): files of interest"
lsinitramfs /out/stage1-initrd.vm | grep -E 'sbin/kexec|scripts/local-bottom/synodeb|scripts/init-premount/synodeb|scripts/local-premount/synodeb|/(vfat|usb-storage|xhci-pci|ahci|nvme|ext4)\.ko' | sed -n '1,30p'
echo "-- the initramfs the kernel package made with the plain Debian configuration (MODULES=most), for comparison"
ls -l /boot/initrd.img-"$V"
lsinitramfs /boot/initrd.img-"$V" | grep -c . | sed 's/^/files in it: /'
lsinitramfs /out/stage1-initrd.vm | grep -c . | sed 's/^/files in the stage-1 one: /'

echo "-- run order of init-premount in the stage-1 initramfs (scripts/init-premount/ORDER)"
rc5=0
order_has() { # INITRD SCRIPT: the script is in the run order of its directory
    rm -rf /tmp/unpack; mkdir /tmp/unpack; unmkinitramfs "$1" /tmp/unpack
    o=$(find /tmp/unpack -path '*scripts/init-premount/ORDER' | head -1); echo "ORDER file: ${o:-none}"; cat "${o:-/dev/null}"
    grep -q "$2" "${o:-/dev/null}"
}
if order_has /out/stage1-initrd.vm synodeb-trial; then echo "ok: init-premount ORDER lists synodeb-trial"; else echo "FAIL: init-premount ORDER does not list synodeb-trial: the DOM trial of the stage-1 pair never runs"; rc5=1; fi
echo "== 3. QEMU"
# /out/stage1-initrd.vm: the stage-1 initramfs of step 2 (MODULES=most: the VM has other hardware)
tiny() { # OUT BEHAVIOUR: an initramfs that says which kernel it is and then powers off or crashes
    d=$(mktemp -d); mkdir -p $d/bin $d/proc $d/dev
    cp /usr/bin/busybox $d/bin/; for a in sh mount echo cat sed uname poweroff sleep; do ln -s busybox $d/bin/$a; done
    cat > $d/init <<EOT
#!/bin/sh
mount -t proc proc /proc; mount -t devtmpfs dev /dev
echo "STAGE2-BOOTED kernel=\$(uname -r) slot=\$(sed -n 's/.*synodeb.stage2=\([a-z]*\).*/\1/p' /proc/cmdline) $2"
echo "STAGE2-CMDLINE \$(cat /proc/cmdline)"
if [ "$2" = crash ]; then echo "STAGE2 crashing"; echo c > /proc/sysrq-trigger; sleep 30; fi
poweroff -f
EOT
    chmod +x $d/init; (cd $d && find . | cpio -o -H newc --quiet | gzip -9) > "$1"
}
mkdir -p /tmp/bootbk; cp -a /boot/. /tmp/bootbk/
site() { # NEW-BEHAVIOUR (ok|crash): /boot with two fake versions, stage2.conf by synodeb-dom sync, root disk image in /tmp/root-$1.img
    find /boot -mindepth 1 -delete; cp -a /tmp/bootbk/. /boot/
    for v in 6.18.98-1-synodeb 6.18.99-1-synodeb; do cp /boot/vmlinuz-$V /boot/vmlinuz-$v; done
    tiny /boot/initrd.img-6.18.98-1-synodeb ok; tiny /boot/initrd.img-6.18.99-1-synodeb "$1"
    ln -sfn vmlinuz-6.18.99-1-synodeb /boot/vmlinuz; ln -sfn vmlinuz-6.18.98-1-synodeb /boot/vmlinuz.old
    ln -sfn initrd.img-6.18.99-1-synodeb /boot/initrd.img; ln -sfn initrd.img-6.18.98-1-synodeb /boot/initrd.img.old
    printf 'BOOT_METHOD="stage1"\nCMDLINE="panic=2"\n' > /etc/default/synodeb
    # the board script of the DS923+ gives the console of its UART (MMIO, not in this VM): a stub that gives the VM's
    printf '#!/bin/sh\n[ "$1" = CONSOLE ] && { echo console=ttyS0,115200n8; exit 0; }\n[ "$1" = BOOT_METHODS ] && { echo "direct stage1"; exit 0; }\nexit 1\n' > /tmp/board-stub; chmod +x /tmp/board-stub
    SYNODEB_TEST_BOARD=/tmp/board-stub SYNODEB_TEST_READY=1 sh /usr/sbin/synodeb-dom sync
    rd=/tmp/rootdir-$1; rm -rf $rd; mkdir -p $rd/boot $rd/dev $rd/proc $rd/sys $rd/etc
    cp -a /boot/stage2 $rd/boot/; cp /boot/vmlinuz-6.18.9[89]-1-synodeb /boot/initrd.img-6.18.9[89]-1-synodeb $rd/boot/
    echo "-- stage2.conf"; cat $rd/boot/stage2/stage2.conf; echo "-- trial: $(cat $rd/boot/stage2/trial)"
    rm -f /tmp/root-$1.img
    mke2fs -q -t ext4 -d $rd -U 11111111-2222-3333-4444-555555555555 /tmp/root-$1.img 200M
}
state() { echo "-- state on the disk after the run: default=[$(debugfs -R 'cat /boot/stage2/default' $1 2>/dev/null)] trial=[$(debugfs -R 'cat /boot/stage2/trial' $1 2>/dev/null)]"; }
qemu() { # IMAGE EXTRA-APPEND LOG [kernel-initrd]: the stage-1 kernel and initramfs as the DOM's GRUB starts them
    timeout "${QTIMEOUT:-900}" qemu-system-x86_64 -machine q35 -cpu max -m 1536 -nographic \
        -kernel /boot/vmlinuz-$V -initrd "${4:-/out/stage1-initrd.vm}" \
        -append "root=UUID=11111111-2222-3333-4444-555555555555 ro console=ttyS0,115200n8 panic=2 softlockup_panic=1 synodeb.entry=DEBIAN synodeb.boot=stage1 macs=001132000001 sn=TESTSN $2" \
        -drive file="$1",if=none,id=d0,format=raw -device ahci,id=ahci -device ide-hd,drive=d0,bus=ahci.0 \
        ${QBOOT:+-drive file="$QBOOT",if=none,id=d1,format=raw -device ide-hd,drive=d1,bus=ahci.1} \
        > "$3" 2>&1 || true
}
echo "== 3a. new kernel starts (trial), kernel that boots"
site ok; t0=$(date +%s); qemu /tmp/root-ok.img "" /out/qemu-ok.log; t1=$(date +%s)
grep -E 'synodeb stage1|STAGE2' /out/qemu-ok.log; state /tmp/root-ok.img; echo "-- wall time (TCG, relative only): $((t1 - t0)) s"
echo "== 3b. new kernel panics: the next boot starts the old one"
site crash; qemu /tmp/root-crash.img "" /out/qemu-crash.log
grep -E 'synodeb stage1|STAGE2|Kernel panic' /out/qemu-crash.log; state /tmp/root-crash.img
echo "== 3c. lockdown=integrity: kexec_file_load of an unsigned kernel is refused, no kexec_load retry"
site ok; QTIMEOUT=240 qemu /tmp/root-ok.img "lockdown=integrity" /out/qemu-lockdown.log
grep -E 'synodeb stage1|kexec|Lockdown|locked down|STAGE2|not permitted' /out/qemu-lockdown.log | sed -n '1,20p'
echo "== 3d. the same tiny stage-2 started directly (no stage 1): relative boot time"
t0=$(date +%s); timeout 600 qemu-system-x86_64 -machine q35 -cpu max -m 1536 -nographic -kernel /boot/vmlinuz-$V \
    -initrd /boot/initrd.img-6.18.98-1-synodeb -append "console=ttyS0,115200n8 panic=2" > /out/qemu-direct.log 2>&1 || true; t1=$(date +%s)
grep STAGE2-BOOTED /out/qemu-direct.log; echo "-- wall time (TCG, relative only): $((t1 - t0)) s"

echo "== 4. no busybox in the stage-1 initramfs (klibc tools only), /boot on a disk of its own"
# BUSYBOX=n: mkinitramfs uses klibc even though busybox-static is installed here (a NAS may have none)
cp -a "$S1CONF" /tmp/s1nb
sed -i 's/^MODULES=dep/MODULES=most/' /tmp/s1nb/initramfs.conf; echo "BUSYBOX=n" >> /tmp/s1nb/initramfs.conf
mkinitramfs -d /tmp/s1nb -o /out/stage1-initrd.nobb "$V" 2>&1 | tail -4
nbb=$(lsinitramfs /out/stage1-initrd.nobb | grep -c -E '(^|/)busybox$' || true)
echo "-- busybox in the initramfs: $nbb; awk/head in it: $(lsinitramfs /out/stage1-initrd.nobb | grep -c -E '(^|/)(awk|head)$' || true)"
lsinitramfs /out/stage1-initrd.nobb | grep -E '(^|/)(mount|rm|blkid|kexec)$' | sed 's/^/   /'
rc4=0
[ "$nbb" = 0 ] || { echo "FAIL: the initramfs still has busybox, the case does not test what it says"; rc4=1; }
sepboot() { # NEW-BEHAVIOUR: root disk without /boot content + a /boot disk (stage2 and kernels at its root)
    site "$1" > /dev/null
    rd=/tmp/rootdir-$1; bd=/tmp/bootdir-$1; rm -rf $bd; mkdir -p $bd
    cp -a $rd/boot/. $bd/; find "${rd:?}/boot" -mindepth 1 -delete
    sed -i 's#=boot/#=#' $bd/stage2/stage2.conf
    printf 'UUID=11111111-2222-3333-4444-555555555555 / ext4 ro 0 1\nUUID=66666666-7777-8888-9999-000000000000 /boot ext4 ro 0 2\n' > $rd/etc/fstab
    rm -f /tmp/root-$1.img /tmp/boot-$1.img
    mke2fs -q -t ext4 -d $rd -U 11111111-2222-3333-4444-555555555555 /tmp/root-$1.img 100M
    mke2fs -q -t ext4 -d $bd -U 66666666-7777-8888-9999-000000000000 /tmp/boot-$1.img 100M
    echo "-- stage2.conf on the /boot disk"; cat $bd/stage2/stage2.conf
}
check() { if grep -q -E "$2" "$3"; then echo "ok: $1"; else echo "FAIL: $1"; rc4=1; fi; }
echo "== 4a. new kernel starts from the separate /boot, the trial is written there"
sepboot ok; QTIMEOUT=240 QBOOT=/tmp/boot-ok.img qemu /tmp/root-ok.img "" /out/qemu-nobb-ok.log /out/stage1-initrd.nobb
grep -E 'synodeb stage1|STAGE2|Usage: mount' /out/qemu-nobb-ok.log || true
echo "-- state on the /boot disk after the run: default=[$(debugfs -R 'cat /stage2/default' /tmp/boot-ok.img 2>/dev/null)] trial=[$(debugfs -R 'cat /stage2/trial' /tmp/boot-ok.img 2>/dev/null)]"
check "no busybox, separate /boot: the new kernel started" 'STAGE2-BOOTED kernel=.* slot=new ok' /out/qemu-nobb-ok.log
[ "$(debugfs -R 'cat /stage2/trial' /tmp/boot-ok.img 2>/dev/null)" = trying ] && echo "ok: trial=trying written to the /boot disk" || { echo "FAIL: trial=trying not written to the /boot disk"; rc4=1; }
echo "== 4b. a new kernel that panics: the next boot starts the old one"
sepboot crash; QTIMEOUT=240 QBOOT=/tmp/boot-crash.img qemu /tmp/root-crash.img "" /out/qemu-nobb-crash.log /out/stage1-initrd.nobb
QTIMEOUT=240 QBOOT=/tmp/boot-crash.img qemu /tmp/root-crash.img "" /out/qemu-nobb-crash2.log /out/stage1-initrd.nobb
{ grep -E 'synodeb stage1|STAGE2' /out/qemu-nobb-crash.log /out/qemu-nobb-crash2.log || true; } | cut -c1-200
check "no busybox: the new kernel was started and panicked" 'STAGE2-BOOTED kernel=.* slot=new crash' /out/qemu-nobb-crash.log
check "no busybox: the next boot started the old kernel" 'STAGE2-BOOTED kernel=.* slot=old ok' /out/qemu-nobb-crash2.log
echo "== 4 result: $([ $rc4 = 0 ] && echo PASS || echo FAIL)"
echo "== serial logs"
for f in ok crash lockdown direct nobb-ok nobb-crash nobb-crash2; do echo "----- qemu-$f.log"; cat /out/qemu-$f.log; done
[ $rc5 = 0 ] || echo "== ORDER check FAILED"
exit $((rc4 + rc5))
