#!/bin/bash
# tests/test-stage1.sh DOM.img: synodeb-dom with BOOT_METHOD=stage1 against a copy of a DOM image made by
# make-test-dom.sh (GRUB 2 + ext2, or MODEL=DS415+: GRUB legacy + FAT), after synodeb-setup.sh has left it
# as DSM does: the stage-1 pair on the DOM, the installed kernels in /boot/stage2, the kernel trial on the
# disks, and above all that a kernel update does not write the DOM. mkinitramfs is replaced by a stub (the
# real one is run by tests/vm/stage1-qemu.sh). Runs in a privileged debian:trixie container (loop devices).
# Exits 1 if any check fails.
set -euo pipefail
if [ -z "${IN_CONTAINER:-}" ]; then
    ROOT=$(cd "$(dirname "$0")/.." && pwd)
    DOM=$(realpath "$1")
    exec docker run --rm --privileged -e IN_CONTAINER=1 -v "$ROOT":/work:ro -v "$DOM":/dom.img:ro debian:trixie bash /work/tests/test-stage1.sh
fi
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq && apt-get install -y -qq fdisk dosfstools e2fsprogs util-linux python3 >/dev/null
for i in $(seq 0 31); do [ -e /dev/loop$i ] || mknod -m 660 /dev/loop$i b 7 $i; done
cp /dom.img /tmp/dom.img
part() { sfdisk -d /tmp/dom.img 2>/dev/null | awk -F"[=,]" -v n="$1" "/start=/{ if (++i == n) { gsub(/ /, \"\"); print \$2, \$4 } }"; }
read -r s1 z1 < <(part 1); read -r s2 z2 < <(part 2)
SYNODEB_TEST_DOM1=$(losetup -f --show -o $((s1 * 512)) --sizelimit $((z1 * 512)) /tmp/dom.img)
SYNODEB_TEST_DOM2=$(losetup -f --show -o $((s2 * 512)) --sizelimit $((z2 * 512)) /tmp/dom.img)
export SYNODEB_TEST_DOM1 SYNODEB_TEST_DOM2
W=/work/pkg/synodeb
D="sh $W/usr/sbin/synodeb-dom"
M=/tmp/m; mkdir -p $M
FAILS=0
check() { if eval "$2"; then echo "== OK: $1"; else echo "== FAIL: $1"; FAILS=$((FAILS + 1)); fi; }
conf() { mount -o ro $SYNODEB_TEST_DOM1 $M && cp $M/EFI/boot/SynoBootLoader.conf /tmp/conf && { [ ! -f $M/EFI/boot/synodeb-trial ] || cat $M/EFI/boot/synodeb-trial; } > /tmp/trial; umount $M; }
p2() { mount -o ro $SYNODEB_TEST_DOM2 $M && rm -rf /tmp/l && mkdir /tmp/l && for f in vmlinuz vmlinuz.old initrd.img initrd.img.old VERSION VERSION.old METHOD; do [ ! -f $M/synodeb/$f ] || cp $M/synodeb/$f /tmp/l/; done; umount $M; }
dom_sums() { { sha256sum < $SYNODEB_TEST_DOM1; sha256sum < $SYNODEB_TEST_DOM2; } | tr -d ' \n-'; }
kernel() { head -c 4M /dev/urandom > /boot/vmlinuz-$1; head -c 8M /dev/urandom > /boot/initrd.img-$1; }
s2() { cat /boot/stage2/$1 2>/dev/null || true; }

# the board of this NAS: DMI name (GRUB 2 image) or the Avoton host bridge and SiI3132 (legacy image)
conf; LEGACY=0; grep -q "^default[[:space:]]" /tmp/conf && LEGACY=1; echo "== GRUB legacy: $LEGACY"
mkdir -p /tmp/sys/class/dmi/id /tmp/sys/bus/pci/devices/0000:00:00.0 /tmp/sys/bus/pci/devices/0000:01:00.0
if [ $LEGACY = 1 ]; then
    echo MohonPeak > /tmp/sys/class/dmi/id/product_name
    echo 0x8086 > /tmp/sys/bus/pci/devices/0000:00:00.0/vendor; echo 0x1f0c > /tmp/sys/bus/pci/devices/0000:00:00.0/device
    echo 0x1095 > /tmp/sys/bus/pci/devices/0000:01:00.0/vendor; echo 0x3132 > /tmp/sys/bus/pci/devices/0000:01:00.0/device
else
    echo 'DS923+' > /tmp/sys/class/dmi/id/product_name
fi
export SYNODEB_TEST_SYS=/tmp/sys SYNODEB_TEST_BOARDS=$W/usr/share/synodeb/boards SYNODEB_TEST_BOARD=$W/usr/lib/synodeb/board
export SYNODEB_TEST_BOOTK=$W/usr/lib/synodeb/boot-kernels SYNODEB_TEST_STAGE1CONF=$W/usr/share/synodeb/stage1
export SYNODEB_TEST_READY=1 SYNODEB_TEST_CMDLINE=/tmp/cmdline
mkdir -p /tmp/bin /boot /etc/default /var/lib/synodeb
cat > /tmp/bin/mkinitramfs <<'EOT'
#!/bin/sh
# stub: mkinitramfs -d CONFDIR -o OUT VERSION
[ "$1" = -d ] && [ "$3" = -o ] || exit 2
echo "$*" >> /tmp/mkinitramfs.log
( cd "$2" && find . -type f -perm -u+x | sort ) > /tmp/mkinitramfs.conf.list
head -c 3M /dev/urandom > "$4"
EOT
chmod +x /tmp/bin/mkinitramfs
export SYNODEB_TEST_MKINITRAMFS=/tmp/bin/mkinitramfs
# scripts of the installed system that the stage-1 initramfs must run
mkdir -p /tmp/initconf/scripts/init-premount /tmp/initconf/scripts/local-premount
printf '#!/bin/sh\n' > /tmp/initconf/scripts/init-premount/synodeb-trial; printf '#!/bin/sh\n' > /tmp/initconf/scripts/local-premount/synodeb-degraded
chmod +x /tmp/initconf/scripts/*/synodeb-*
export SYNODEB_TEST_INITCONF=/tmp/initconf
echo "UUID=1234 / ext4 defaults 0 1" > /etc/fstab
echo 'BOOT_METHOD="stage1"' > /etc/default/synodeb
kernel 6.18.1-1-synodeb; kernel 6.18.2-2-synodeb
ln -sf vmlinuz-6.18.2-2-synodeb /boot/vmlinuz; ln -sf vmlinuz-6.18.1-1-synodeb /boot/vmlinuz.old
ln -sf initrd.img-6.18.2-2-synodeb /boot/initrd.img; ln -sf initrd.img-6.18.1-1-synodeb /boot/initrd.img.old

check "stage1 refused when the board file does not list it" "mkdir -p /tmp/b1; for f in $W/usr/share/synodeb/boards/*.conf; do sed '/^BOOT_METHODS=/d' \$f > /tmp/b1/\$(basename \$f); done; ! SYNODEB_TEST_BOARDS=/tmp/b1 \$D sync > /tmp/refuse.out 2>&1 && grep -q 'not available on this NAS' /tmp/refuse.out"
check "BOOT_METHOD=other refused" "cp /etc/default/synodeb /tmp/df.good; echo BOOT_METHOD=x > /etc/default/synodeb; ! \$D sync > /tmp/bad.out 2>&1; cp /tmp/df.good /etc/default/synodeb; grep -q 'direct or stage1' /tmp/bad.out"

before=$(dom_sums)
export PATH=/tmp/bin:$PATH
check "stage1-update builds the stage-1 initramfs (mkinitramfs -d the stage-1 directory) and the DOM gets the pair" "$D stage1-update > /tmp/u.out 2>&1 && grep -q -e '-d /var/lib/synodeb/stage1-conf -o initrd.img-6.18.2-2-synodeb.tmp 6.18.2-2-synodeb' /tmp/mkinitramfs.log && p2 && cmp -s /tmp/l/vmlinuz /boot/vmlinuz-6.18.2-2-synodeb && cmp -s /tmp/l/initrd.img /var/lib/synodeb/stage1/initrd.img-6.18.2-2-synodeb && [ \"\$(cat /tmp/l/METHOD)\" = stage1 ]"
check "the configuration directory of mkinitramfs has the stage-1 files and the scripts of the installed system (only scripts found there get a run order)" "grep -q '^./hooks/synodeb-stage1\$' /tmp/mkinitramfs.conf.list && grep -q '^./scripts/local-bottom/synodeb-stage1\$' /tmp/mkinitramfs.conf.list && grep -q '^./scripts/init-premount/synodeb-trial\$' /tmp/mkinitramfs.conf.list && grep -q '^./scripts/local-premount/synodeb-degraded\$' /tmp/mkinitramfs.conf.list"
check "one stage-1 pair at first (DEBIAN_OLD is the same kernel, no DOM trial armed)" "conf && [ ! -s /tmp/trial ] && [ ! -f /tmp/l/vmlinuz.old ]"
check "sync writes /boot/stage2/stage2.conf, nothing to the DOM" "$D sync > /tmp/s.out 2>&1 && [ -f /boot/stage2/stage2.conf ] && p2 && [ ! -f /tmp/l/vmlinuz.old ]"
check "stage2.conf is the contract: KERNEL, INITRD, CMDLINE name files (relative to the file system root)" "( . /boot/stage2/stage2.conf; [ -f /\$KERNEL ] && [ -f /\$INITRD ] && cmp -s /\$KERNEL /boot/vmlinuz-6.18.2-2-synodeb && case \"\$CMDLINE\" in 'root=UUID=1234 ro panic=30 softlockup_panic=1 raid=noautodetect console='*) true ;; *) false ;; esac && [ \"\${KERNEL_OLD:-}\" = boot/vmlinuz-6.18.1-1-synodeb ] )"
check "setup writes the DEBIAN entries with synodeb.boot=stage1 and makes DEBIAN the default" "$D setup > /tmp/setup.out 2>&1 && conf && grep -c 'synodeb.boot=stage1' /tmp/conf | grep -qx 2 && grep -q 'synodeb.entry=DEBIAN synodeb.boot=stage1' /tmp/conf && grep -q 'synodeb.entry=DEBIAN_OLD synodeb.boot=stage1' /tmp/conf"
check "setup refuses a DOM with no stage-1 pair" "mount $SYNODEB_TEST_DOM2 $M && mv $M/synodeb/METHOD $M/synodeb/METHOD.x && umount $M && ! $D setup > /tmp/nopair.out 2>&1 && grep -q 'stage1-update' /tmp/nopair.out; mount $SYNODEB_TEST_DOM2 $M && mv $M/synodeb/METHOD.x $M/synodeb/METHOD; umount $M"
check "status names the method and the installed kernels" "$D status > /tmp/st.out 2>&1 && grep -q 'boot method: stage1' /tmp/st.out && grep -q 'installed kernels (/boot/stage2): new 6.18.2-2-synodeb' /tmp/st.out && ! grep -q '^note:' /tmp/st.out"

# kernel update: the new kernel becomes the new one, the previous stays old; the DOM is not written
kernel 6.18.3-3-synodeb
ln -sf vmlinuz-6.18.3-3-synodeb /boot/vmlinuz; ln -sf vmlinuz-6.18.2-2-synodeb /boot/vmlinuz.old
ln -sf initrd.img-6.18.3-3-synodeb /boot/initrd.img; ln -sf initrd.img-6.18.2-2-synodeb /boot/initrd.img.old
conf; before=$(dom_sums)
check "sync of a new kernel" "$D sync > /tmp/s2.out 2>&1"
check "a kernel update does not write the DOM (both partitions byte-identical)" "[ \"\$(dom_sums)\" = \"$before\" ]"
check "new and old in stage2.conf, trial armed on the disks" "( . /boot/stage2/stage2.conf; [ \"\$KERNEL\" = boot/vmlinuz-6.18.3-3-synodeb ] && [ \"\$KERNEL_OLD\" = boot/vmlinuz-6.18.2-2-synodeb ] && [ \"\$INITRD_OLD\" = boot/initrd.img-6.18.2-2-synodeb ] ) && [ \"\$(s2 trial)\" = armed ] && [ \"\$(s2 default)\" = '' ]"
check "sync again: nothing to do (trial not re-armed after the stage-1 script took it)" "echo trying > /boot/stage2/trial && $D sync > /tmp/s3.out 2>&1 && [ \"\$(s2 trial)\" = trying ] && ! grep -q 'new kernel or initrd' /tmp/s3.out"
check "boot-ok of the new kernel (stage2=new, trying): trial removed, DOM untouched" "echo 'root=x synodeb.stage1=DEBIAN synodeb.stage2=new' > /tmp/cmdline && $D boot-ok > /tmp/ok.out 2>&1 && [ ! -f /boot/stage2/trial ] && [ \"\$(dom_sums)\" = \"$before\" ] && grep -q confirmed /tmp/ok.out"
# a kernel that failed: the stage-1 script has set default old and left trying; boot-ok on the old one
kernel 6.18.4-4-synodeb
ln -sf vmlinuz-6.18.4-4-synodeb /boot/vmlinuz; ln -sf vmlinuz-6.18.3-3-synodeb /boot/vmlinuz.old
ln -sf initrd.img-6.18.4-4-synodeb /boot/initrd.img; ln -sf initrd.img-6.18.3-3-synodeb /boot/initrd.img.old
$D sync > /tmp/s4.out 2>&1
echo old > /boot/stage2/default; echo trying > /boot/stage2/trial
check "boot-ok running the old kernel after a failed trial: old stays the default, marker removed" "echo 'root=x synodeb.stage1=DEBIAN synodeb.stage2=old' > /tmp/cmdline && $D boot-ok > /tmp/ok2.out 2>&1 && [ \"\$(s2 default)\" = old ] && [ ! -f /boot/stage2/trial ] && grep -q 'did not boot' /tmp/ok2.out"
kernel 6.18.5-5-synodeb
ln -sf vmlinuz-6.18.5-5-synodeb /boot/vmlinuz; ln -sf vmlinuz-6.18.4-4-synodeb /boot/vmlinuz.old
ln -sf initrd.img-6.18.5-5-synodeb /boot/initrd.img; ln -sf initrd.img-6.18.4-4-synodeb /boot/initrd.img.old
check "update while old is the default: not tried, no trial armed" "$D sync > /tmp/s5.out 2>&1 && [ ! -f /boot/stage2/trial ] && grep -q 'is not tried' /tmp/s5.out"
before=$(dom_sums)
check "default debian: new again, trial cleared, DOM untouched (its default entry is the stage-1 pair already)" "$D default debian > /tmp/d1.out 2>&1 && [ \"\$(s2 default)\" = new ] && [ ! -f /boot/stage2/trial ] && [ \"\$(dom_sums)\" = \"$before\" ]"
check "default debian-old: the old kernel on the disks, DOM untouched" "$D default debian-old > /tmp/d2.out 2>&1 && [ \"\$(s2 default)\" = old ] && [ \"\$(dom_sums)\" = \"$before\" ]"
$D default debian > /dev/null 2>&1
check "default dsm still switches the DOM entry" "$D default dsm > /tmp/d3.out 2>&1 && conf && grep -q -e \"default 1\" -e \"set default='1'\" /tmp/conf; $D default debian >/dev/null 2>&1"
check "status --json: method, stage2, and the schema 1 fields" "$D status --json | python3 -c \"import json,sys; d=json.load(sys.stdin); assert d['schema']==1 and d['method']=='stage1' and d['stage2']['default']=='new' and d['stage2']['kernels']['DEBIAN']['release']=='6.18.5-5-synodeb' and d['stage2']['kernels']['DEBIAN_OLD']['release']=='6.18.4-4-synodeb' and d['entries'][-2:]==['DEBIAN','DEBIAN_OLD'] and d['kernels']['DEBIAN']['release']=='6.18.2-2-synodeb', d\""

# a new stage-1 kernel: the DOM gets it as DEBIAN with the previous pair as DEBIAN_OLD, on a DOM kernel trial
check "stage1-update with a newer kernel: new stage-1 pair on the DOM, previous one as DEBIAN_OLD, DOM trial armed" "$D stage1-update > /tmp/u2.out 2>&1 && p2 && cmp -s /tmp/l/vmlinuz /boot/vmlinuz-6.18.5-5-synodeb && cmp -s /tmp/l/vmlinuz.old /boot/vmlinuz-6.18.2-2-synodeb && conf && grep -qx armed /tmp/trial"
check "stage1-update again: nothing to rebuild" "n=\$(wc -l < /tmp/mkinitramfs.log); $D stage1-update > /tmp/u3.out 2>&1 && [ \"\$(wc -l < /tmp/mkinitramfs.log)\" = \"\$n\" ]"
check "Synology lines untouched" "conf; sed -n \"/^### synodeb begin/q;p\" /tmp/conf | grep -v -e '^default' -e '^fallback' -e '^set default' -e '^set fallback' > /tmp/a; mount -o ro $SYNODEB_TEST_DOM1 $M; grep -v -e '^default' -e '^fallback' -e '^set default' -e '^set fallback' $M/EFI/boot/SynoBootLoader.conf.dsm > /tmp/b; umount $M; sed -i -e :a -e '/^\\n*\$/{\$d;N;ba' -e '}' /tmp/a /tmp/b; cmp -s /tmp/a /tmp/b"

# back to the direct method
echo > /etc/default/synodeb
check "direct: status notes the stage1 entries, sync copies the installed kernels to the DOM and drops the METHOD mark" "$D status > /tmp/st2.out 2>&1; grep -q 'direct boot method' /tmp/st2.out && $D sync > /tmp/s6.out 2>&1 && p2 && [ ! -f /tmp/l/METHOD ] && cmp -s /tmp/l/vmlinuz /boot/vmlinuz-6.18.5-5-synodeb"
check "direct: setup rewrites the entries without synodeb.boot=stage1" "$D setup > /tmp/setup2.out 2>&1 && conf && ! grep -q 'synodeb.boot' /tmp/conf"
check "direct: stage1-update refused" "! $D stage1-update > /tmp/u4.out 2>&1 && grep -q 'not stage1' /tmp/u4.out"
losetup -d $SYNODEB_TEST_DOM1 $SYNODEB_TEST_DOM2
if [ $FAILS = 0 ]; then echo "== all checks passed"; else echo "== $FAILS checks failed"; exit 1; fi
