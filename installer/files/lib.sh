# synodeb installer: helpers shared by early and finish (busybox sh in the installer)

# The DOM partitions by their volume ids (the same on every DS920+/DS923+), else partitions 1
# and 2 of the USB disk f400:f400 (Avoton, DS916+: other ids, synoboot2 is FAT)
DOM_P1=10EE-589C                               # synoboot1, FAT: EFI/boot/SynoBootLoader.conf
DOM_P2=45e5b07d-4783-4867-a369-f99c0cd1e610    # synoboot2, ext2 or FAT: kernel + initrd
DOM_MNT=/run/synodeb-dom
DOM_LOCK=/hd-media
LOG=/var/log/synodeb-installer.log

log() { echo "synodeb: $*" >> $LOG; logger -t synodeb -- "$*" 2>/dev/null || true; }

# --- front-panel microcontroller (uP), 9600 8N1: on r1000 (DS923+) the UART at MMIO
# 0xFEDCA000, on geminilake (DS920+) LPSS UART 0, PCI 00:18.0 (8086:31bc), on apollolake
# (DS918+, DS1019+) LPSS UART 1, PCI 00:18.1 (8086:5abe), on braswell (DS916+) LPSS UART 2,
# PCI 00:1e.4 (8086:228c), on avoton (DS415+) ttyS1,
# I/O 0x2f8 (MohonPeak board: by its DMI name, or by its Avoton host bridge 8086:1f0c when the
# boot loader leaves the kernel without DMI) ---
up_dev() {
    if [ "$(cat /sys/class/dmi/id/product_name 2>/dev/null)" = MohonPeak ] ||
        [ "$(cat /sys/bus/pci/devices/0000:00:00.0/vendor /sys/bus/pci/devices/0000:00:00.0/device 2>/dev/null | tr '\n' :)" = 0x8086:0x1f0c: ]; then
        [ "$(cat /sys/class/tty/ttyS1/port 2>/dev/null)" = 0x2F8 ] && { echo /dev/ttyS1; return 0; }
        return 1
    fi
    for t in /sys/class/tty/ttyS*; do
        b=$(tr a-f A-F < "$t/iomem_base" 2>/dev/null)
        [ "$b" = 0XFEDCA000 ] && { echo "/dev/${t##*/}"; return 0; }
        for f in 0000:00:18.0:0x31bc 0000:00:18.1:0x5abe 0000:00:1e.4:0x228c; do
            case "$(readlink -f "$t/device" 2>/dev/null)" in
            */${f%:*}/*)
                [ "$(cat /sys/bus/pci/devices/${f%:*}/vendor /sys/bus/pci/devices/${f%:*}/device 2>/dev/null | tr '\n' :)" = "0x8086:${f##*:}:" ] &&
                    { echo "/dev/${t##*/}"; return 0; } ;;
            esac
        done
    done
    return 1
}
# up CMD...: '4' power LED on, '9' status LED green blinking, '8' green, ':' orange,
# '2' short beep, '3' long beep, 'V50' fans at 50 %
up() {
    d=$(up_dev) || return 0
    stty -F "$d" 9600 raw -echo 2>/dev/null || true
    # the busybox sleep of the installer takes whole seconds only
    for c in "$@"; do printf '%s' "$c" > "$d" 2>/dev/null; sleep 0.3 2>/dev/null || sleep 1; done
}

# --- DOM ---
dom_modules() { modprobe vfat 2>/dev/null; modprobe nls_cp437 2>/dev/null; modprobe nls_ascii 2>/dev/null; }
dom_disk() { # the USB disk f400:f400 (sdX)
    for b in /sys/class/block/sd*; do
        [ -e "$b/device" ] && [ ! -e "$b/partition" ] || continue
        u=$(readlink -f "$b/device")
        while [ -n "$u" ] && [ "$u" != /sys ]; do
            if [ -f "$u/idVendor" ]; then
                [ "$(cat "$u/idVendor")" = f400 ] && [ "$(cat "$u/idProduct")" = f400 ] &&
                    { echo "${b##*/}"; return 0; }
                break
            fi
            u=${u%/*}
        done
    done
    return 1
}
dom_dev() { # 1|2: device of synoboot1/synoboot2
    case $1 in 1) id=$DOM_P1 ;; *) id=$DOM_P2 ;; esac
    blkid -U "$id" 2>/dev/null && return 0
    d=$(dom_disk) && [ -b "/dev/$d$1" ] && { echo "/dev/$d$1"; return 0; }
    return 1
}
dom_fs() { # device: vfat or ext2
    fs=$(blkid -o value -s TYPE "$1" 2>/dev/null)
    case "$fs" in vfat|ext2) echo "$fs" ;; *) return 1 ;; esac
}
dom_mount() { # 1|2
    dev=$(dom_dev "$1") || return 1
    dom_modules
    fs=$(dom_fs "$dev") || return 1
    mkdir -p $DOM_MNT
    mount -t "$fs" "$dev" $DOM_MNT 2>/dev/null
}
dom_umount() { sync; umount $DOM_MNT 2>/dev/null; }
# make the menu entry titled $1 the default of the DOM GRUB
dom_default() {
    conf=$DOM_MNT/EFI/boot/SynoBootLoader.conf
    dom_mount 1 || { log "DOM synoboot1 not found"; return 1; }
    # entries counted as synodeb-setup.sh and synodeb-dom do: lines starting with menuentry
    # (GRUB 2), or with title (GRUB legacy, Avoton)
    lg=0
    grep -q '^set default=' "$conf" || ! grep -q '^default[[:space:]]' "$conf" || lg=1
    n=0; idx=
    while read -r l; do
        if [ $lg = 1 ]; then
            case "$l" in title\ *|title"	"*)
                t=$(printf '%s\n' "${l#title}" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
                [ "$t" = "$1" ] && { idx=$n; break; }
                n=$((n + 1)) ;;
            esac
        else
            case "$l" in
            "menuentry \"$1\""*) idx=$n; break ;;
            "menuentry "*) n=$((n + 1)) ;;
            esac
        fi
    done < "$conf"
    if [ $lg = 1 ]; then
        dx="s/^default[[:space:]].*/default $idx/" dok="^default $idx\$"
    else
        dx="s/^set default='[0-9]*'/set default='$idx'/" dok="^set default='$idx'"
    fi
    rc=1
    if [ -n "$idx" ] && sed "$dx" "$conf" > "$conf.tmp" &&
       grep -q "$dok" "$conf.tmp" && mv -f "$conf.tmp" "$conf"; then
        rc=0; log "DOM default entry: $1 ($idx)"
    else
        rm -f "$conf.tmp"; log "could not make $1 the DOM default"
    fi
    dom_umount
    return $rc
}

# While the installer runs, both DOM partitions are mounted read-only on /hd-media: partman
# takes them for installation media, leaves the DOM out of guided partitioning and locks its
# partitions in manual partitioning. finish unmounts them before it writes the DOM.
dom_protect() {
    dom_modules
    for n in 1 2; do
        dev=$(dom_dev $n) || { log "DOM synoboot$n not found: not locked"; continue; }
        ! grep -q "^$dev $DOM_LOCK " /proc/mounts || continue
        fs=$(dom_fs "$dev") || { log "DOM $dev: unknown file system, not locked"; continue; }
        mkdir -p $DOM_LOCK
        if mount -t "$fs" -o ro "$dev" $DOM_LOCK 2>/dev/null; then
            log "DOM $dev locked (read-only on $DOM_LOCK)"
        else
            log "could not mount $dev on $DOM_LOCK: the DOM is not locked in the partitioner"
        fi
    done
}
dom_unprotect() {
    i=0
    while grep -q " $DOM_LOCK " /proc/mounts; do
        umount $DOM_LOCK 2>/dev/null && continue
        i=$((i + 1)); [ $i -lt 5 ] || return 1
        sleep 1
    done
}

# --- network ---
# synodeb-setup.sh picks the installer's port by DSM's MAC address (netcfg/choose_interface)
# and passes that port's PCI address (synodeb.netdev). On models whose kernel does not yet
# give the NICs the MAC addresses DSM uses (macs= from the boot loader; Avoton: the NICs carry
# a placeholder), no port would match: give DSM's address to the port at that PCI address,
# before netcfg runs. Nothing to do when a port has it already (DS920+, DS923+).
cmdline_arg() { tr ' ' '\n' < /proc/cmdline | sed -n "s|^$1=||p" | head -n 1; }
net_dsm_mac() {
    mac=$(cmdline_arg netcfg/choose_interface | tr 'A-F' 'a-f')
    pci=$(cmdline_arg synodeb.netdev)
    case "$mac" in ??:??:??:??:??:??) ;; *) return 0 ;; esac
    i=0 ifc=
    while [ $i -lt 20 ]; do
        for d in /sys/class/net/*; do
            [ "$(cat "$d/address" 2>/dev/null)" = "$mac" ] && { log "port ${d##*/} has DSM's MAC $mac"; return 0; }
        done
        [ -z "$pci" ] || for d in /sys/bus/pci/devices/"$pci"/net/*; do [ -e "$d" ] && ifc=${d##*/}; done
        [ -z "$ifc" ] || break
        # its driver not loaded yet: load it by the device's modalias
        [ $i != 5 ] || [ -z "$pci" ] || modprobe "$(cat /sys/bus/pci/devices/"$pci"/modalias 2>/dev/null)" 2>/dev/null || true
        sleep 1; i=$((i + 1))
    done
    if [ -z "$ifc" ]; then
        log "no port with DSM's MAC $mac and no port at PCI ${pci:-?}: netcfg may find no interface"
        return 0
    fi
    was=$(cat "/sys/class/net/$ifc/address" 2>/dev/null)
    if ip link set dev "$ifc" address "$mac" 2>/dev/null; then
        log "port $ifc (PCI $pci): MAC $was replaced by DSM's $mac"
    else
        log "port $ifc (PCI $pci): could not set DSM's MAC $mac (it has $was)"
    fi
}

# What the installer knew when it gave up waiting for SSH, kept on synoboot2 so that
# 'synodeb-setup.sh status' can show it under DSM: our log, the network state, the kernel
# log and the end of the installer's syslog. Masked, since owners post this log: the SSH
# password, the serial number, the MAC list of the command line, the last three bytes of every
# MAC address (the vendor part stays) and the IPv6 addresses (they can contain the MAC).
FAIL_LOG=synodeb/installer-fail.log
HEX2='[0-9a-fA-F]\{2\}'
mask() {
    sed -e 's/password\(-again\)\{0,1\}=[^ ]*/password\1=***/g' -e 's/\(^\| \)sn=[^ ]*/\1sn=***/g' \
        -e 's/\(^\| \)macs=[^ ]*/\1macs=***/g' -e "s/\(${HEX2}[:-]${HEX2}[:-]${HEX2}\)[:-]${HEX2}[:-]${HEX2}[:-]${HEX2}/\1:**:**:**/g" \
        -e 's/inet6 [^ ]*/inet6 ***/g'
}
save_fail_log() {
    dom_unprotect || { log "could not unmount the DOM from $DOM_LOCK: no log kept"; return 1; }
    dom_mount 2 || { log "DOM synoboot2 not found: no log kept"; return 1; }
    mkdir -p "$DOM_MNT/synodeb"
    {
        echo "synodeb installer: no SSH after 8 minutes ($(date 2>/dev/null))"
        echo "== /proc/cmdline"; cat /proc/cmdline
        echo "== $LOG"; cat $LOG 2>/dev/null
        echo "== ip addr"; ip addr 2>&1
        echo "== ip route"; ip route 2>&1
        echo "== network devices"
        for d in /sys/class/net/*; do
            echo "${d##*/} $(readlink -f "$d/device" 2>/dev/null) $(cat "$d/address" 2>/dev/null) $(cat "$d/operstate" 2>/dev/null) carrier=$(cat "$d/carrier" 2>/dev/null)"
        done
        echo "== dmesg"; dmesg 2>&1 | tail -n 1500
        echo "== /var/log/syslog (end)"; tail -n 1500 /var/log/syslog 2>/dev/null
    } | mask > "$DOM_MNT/$FAIL_LOG" 2>/dev/null
    log "log kept on synoboot2:/$FAIL_LOG"
    dom_umount
}

# Block devices under the new system: the devices of its mounts on /target and of the active
# swaps, then down through partitions (md0p1 -> md0) and slaves (dm -> md -> sd), one name
# per line. MOUNTS, SWAPS and SYSBLK can be pointed elsewhere (tests).
target_blockdevs() {
    queue=$( { awk -v t=/target '$2 == t || index($2, t "/") == 1 { print $1 }' "${MOUNTS:-/proc/mounts}"
               awk 'NR > 1 { print $1 }' "${SWAPS:-/proc/swaps}"; } |
             while read -r d; do case $d in /*) basename "$(readlink -f "$d")" ;; esac; done | tr "\n" " ")
    seen=" "
    while [ -n "$queue" ]; do
        n=${queue%% *}
        case $queue in *" "*) queue=${queue#* } ;; *) queue= ;; esac
        [ -n "$n" ] || continue
        case $seen in *" $n "*) continue ;; esac
        seen="$seen$n "
        p=${SYSBLK:-/sys/class/block}/$n
        [ -e "$p" ] || continue
        echo "$n"
        [ ! -e "$p/partition" ] || queue="$queue $(basename "$(dirname "$(readlink -f "$p")")")"
        for s in "$p"/slaves/*; do [ ! -e "$s" ] || queue="$queue ${s##*/}"; done
    done
}

# mdadm.conf body from "mdadm --detail --scan" ($1) and target_blockdevs ($2): the arrays
# the new system uses as ARRAY lines, the others (DSM's, assembled by the installer)
# commented out, so that "AUTO -all" keeps them stopped.
md_conf_arrays() {
    printf '%s\n' "$1" | while IFS= read -r line; do
        case $line in ARRAY\ *) ;; *) continue ;; esac
        dev=${line#ARRAY }; dev=${dev%% *}
        n=$(basename "$(readlink -f "$dev")")
        if printf '%s\n' "$2" | grep -qx "$n"; then
            printf '%s\n' "$line"
        else
            printf '# not used by this system: %s\n' "$line"
        fi
    done
}
