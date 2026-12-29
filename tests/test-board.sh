#!/bin/sh
# tests/test-board.sh — /usr/lib/synodeb/board against fake sysfs trees: models chosen by DMI
# name, by DMI placeholder plus PCI devices, and by PCI devices alone (no DMI).
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
B=$ROOT/pkg/synodeb/usr/lib/synodeb/board
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export SYNODEB_TEST_BOARDS=$ROOT/pkg/synodeb/usr/share/synodeb/boards
fail=0
pci() { # tree slot vendor device
    mkdir -p "$1/bus/pci/devices/$2"
    echo "0x$3" > "$1/bus/pci/devices/$2/vendor"
    echo "0x$4" > "$1/bus/pci/devices/$2/device"
}
dmi() { mkdir -p "$1/class/dmi/id"; echo "$2" > "$1/class/dmi/id/product_name"; }
check() { # name tree expected-model
    got=$(SYNODEB_TEST_SYS=$2 sh "$B" MODEL 2>/dev/null) || got=none
    if [ "$got" = "$3" ]; then echo "ok   $1: $got"; else echo "FAIL $1: $got, expected $3"; fail=1; fi
}
# DS920+ by its DMI name
dmi "$T/ds920" "DS920+"; pci "$T/ds920" 0000:00:00.0 8086 31f0
check "DMI name" "$T/ds920" "DS920+"
# DS918+ by its DMI name
dmi "$T/ds918" "DS918+"; pci "$T/ds918" 0000:00:00.0 8086 5af0
check "DMI name DS918+" "$T/ds918" "DS918+"
# DS1019+ by its DMI name (same SoC as the DS918+)
dmi "$T/ds1019" "DS1019+"; pci "$T/ds1019" 0000:00:00.0 8086 5af0
check "DMI name DS1019+" "$T/ds1019" "DS1019+"
# DS916+ by its DMI name
dmi "$T/ds916" "DS916+"; pci "$T/ds916" 0000:00:00.0 8086 2280
check "DMI name DS916+" "$T/ds916" "DS916+"
# DS415+: placeholder DMI name, Avoton host bridge and SiI3132
dmi "$T/ds415" MohonPeak; pci "$T/ds415" 0000:00:00.0 8086 1f0c; pci "$T/ds415" 0000:01:00.0 1095 3132
check "MohonPeak + PCI" "$T/ds415" "DS415+"
# DS415+ without DMI (boot loader that does not pass the EFI tables)
pci "$T/nodmi" 0000:00:00.0 8086 1f0c; pci "$T/nodmi" 0000:01:00.0 1095 3132
check "no DMI, PCI only" "$T/nodmi" "DS415+"

# DS2415+: MohonPeak with three 88SE9215 and one 88SE9235, with and without DMI
for t in ds2415 ds2415-nodmi; do
    pci "$T/$t" 0000:00:00.0 8086 1f0c; pci "$T/$t" 0000:07:00.0 1b4b 9235
    for s in 03 05 06; do pci "$T/$t" "0000:$s:00.0" 1b4b 9215; done
done
dmi "$T/ds2415" MohonPeak
check "MohonPeak + Marvell" "$T/ds2415" "DS2415+"
check "no DMI, Marvell" "$T/ds2415-nodmi" "DS2415+"
# another Avoton board: one Marvell controller only, no SiI3132: no board file
dmi "$T/avoton" MohonPeak; pci "$T/avoton" 0000:00:00.0 8086 1f0c; pci "$T/avoton" 0000:01:00.0 1b4b 9235
check "MohonPeak, neither model" "$T/avoton" none
# the DS2415+ controllers in another number: not a DS2415+
for t in two four twoexp; do
    dmi "$T/$t" MohonPeak; pci "$T/$t" 0000:00:00.0 8086 1f0c; pci "$T/$t" 0000:07:00.0 1b4b 9235
    for s in 03 05; do pci "$T/$t" "0000:$s:00.0" 1b4b 9215; done
done
check "two 88SE9215" "$T/two" none
for s in 06 08; do pci "$T/four" "0000:$s:00.0" 1b4b 9215; done
check "four 88SE9215" "$T/four" none
pci "$T/twoexp" 0000:06:00.0 1b4b 9215; pci "$T/twoexp" 0000:08:00.0 1b4b 9235
check "two 88SE9235" "$T/twoexp" none
# no DMI and only one of the PCI devices: not a DS415+
pci "$T/half" 0000:01:00.0 1095 3132
check "no DMI, SiI3132 only" "$T/half" none
# any other machine (QEMU): no board file, not the DS923+ one
dmi "$T/qemu" "Standard PC (Q35 + ICH9, 2009)"; pci "$T/qemu" 0000:00:00.0 8086 29c0
check "unknown DMI name" "$T/qemu" none
exit $fail
