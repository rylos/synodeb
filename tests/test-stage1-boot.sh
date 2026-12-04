#!/bin/bash
# tests/test-stage1-boot.sh: the stage-1 initramfs script (scripts/local-bottom/synodeb-stage1) against a fake
# root with a recording kexec: which kernel starts in each state of the kernel trial, the command line it gets,
# and what happens when kexec_file_load is refused (lockdown or signature) or kexec is missing.
# No root, no containers, no kernel. Exits 1 if any check fails.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT=$ROOT/pkg/synodeb/usr/share/synodeb/stage1/scripts/local-bottom/synodeb-stage1
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
FAILS=0
check() { if eval "$2"; then echo "== OK: $1"; else echo "== FAIL: $1"; FAILS=$((FAILS + 1)); fi; }

# the script sources /scripts/functions (initramfs-tools): a stub with the log helpers is enough
mkdir -p "$T/bin"
cat > "$T/scripts-functions" <<'EOT'
log_success_msg() { :; }
log_warning_msg() { :; }
EOT
sed "s#^\. /scripts/functions#. $T/scripts-functions#" "$SCRIPT" > "$T/script.sh"
# a recording kexec: -s (kexec_file_load) and -c (kexec_load) can be made to fail with a message; -e ends the script
cat > "$T/kexec" <<'EOT'
#!/bin/sh
# printf, not echo: where sh is bash, echo takes the "-e" of kexec -e as its own option and prints nothing
printf '%s\n' "$*" >> "$KEXEC_LOG"
case "$1" in
-e) kill -TERM $PPID; exit 0 ;;   # kexec -e does not return: it ends the script
-s) [ -z "${FAIL_S:-}" ] || { echo "kexec_file_load failed: $FAIL_S" >&2; exit 1; } ;;
-c) [ -z "${FAIL_C:-}" ] || { echo "kexec_load failed: $FAIL_C" >&2; exit 1; } ;;
esac
exit 0
EOT
chmod +x "$T/kexec"

new_root() { # state: a fake root with /boot/stage2 and two kernels
    rm -rf "$T/root"; mkdir -p "$T/root/boot/stage2" "$T/root/etc"
    for v in 6.18.2 6.18.1; do : > "$T/root/boot/vmlinuz-$v"; : > "$T/root/boot/initrd.img-$v"; done
    cat > "$T/root/boot/stage2/stage2.conf" <<'EOT'
# written by synodeb-dom sync (boot method stage1), read by the stage-1 initramfs
KERNEL=boot/vmlinuz-6.18.2
INITRD=boot/initrd.img-6.18.2
CMDLINE="root=UUID=1234 ro panic=30 softlockup_panic=1 raid=noautodetect console=tty0"
KERNEL_OLD=boot/vmlinuz-6.18.1
INITRD_OLD=boot/initrd.img-6.18.1
VERSION=6.18.2
EOT
    : > "$T/kexec.log"
    echo "root=UUID=1234 ro synodeb.entry=DEBIAN synodeb.boot=stage1 macs=001132aabbcc sn=SN123" > "$T/cmdline"
}
run() { # extra environment: variables on the command line; output in $T/out
    # (the script runs under a wrapper shell: bash would report it ended by the stub's kexec -e)
    ( env rootmnt="$T/root" SYNODEB_TEST_CMDLINE="$T/cmdline" SYNODEB_TEST_KEXEC="$T/kexec" KEXEC_LOG="$T/kexec.log" \
        SYNODEB_TEST_NOREMOUNT=1 "$@" sh -c 'sh "$1"; exit $?' sh "$T/script.sh" > "$T/out" 2>&1 ) 2>/dev/null
}
loads() { grep -c -e '^-s -l' -e '^-c -l' "$T/kexec.log"; }
last() { grep -e '^-s -l' -e '^-c -l' "$T/kexec.log" | tail -n 1; }
st() { cat "$T/root/boot/stage2/$1" 2>/dev/null; }

new_root
run; rc=$?
check "no trial: the new kernel, kexec_file_load, then kexec -e (which ends the script)" "[ $rc = 143 ] && [ \$(loads) = 1 ] && last | grep -q -- '^-s -l .*/boot/vmlinuz-6.18.2 --initrd=.*/boot/initrd.img-6.18.2 ' && tail -n 1 $T/kexec.log | grep -qx -- '-e'"
check "command line: the stored one, synodeb.stage1 (the DOM entry), synodeb.stage2=new, macs= and sn= of the loader" "last | grep -q -- 'root=UUID=1234 ro panic=30 softlockup_panic=1 raid=noautodetect console=tty0 synodeb.stage1=DEBIAN macs=001132aabbcc sn=SN123 synodeb.stage2=new$'"
check "the stage-1 only words (synodeb.boot, synodeb.entry) are not passed on" "! last | grep -q -e 'synodeb.boot' -e 'synodeb.entry'"

new_root; echo armed > "$T/root/boot/stage2/trial"
run
check "trial armed: marked trying, new kernel, hung_task_panic=1 for this boot" "[ \"\$(st trial)\" = trying ] && last | grep -q 'vmlinuz-6.18.2' && last | grep -q 'hung_task_panic=1$'"
: > "$T/kexec.log"
run
check "trying found (that boot did not confirm): old kernel, default old" "last | grep -q 'vmlinuz-6.18.1' && last | grep -q 'synodeb.stage2=old' && [ \"\$(st default)\" = old ] && [ \"\$(st trial)\" = trying ]"
: > "$T/kexec.log"
run
check "after the fallback the old kernel stays the default" "last | grep -q 'vmlinuz-6.18.1' && ! last | grep -q hung_task_panic"
echo armed > "$T/root/boot/stage2/trial"; : > "$T/kexec.log"
run
check "default old and a new trial armed: old starts, no trial started" "last | grep -q 'vmlinuz-6.18.1' && [ \"\$(st trial)\" = armed ]"

new_root; echo trying > "$T/root/boot/stage2/trial"; rm -f "$T/root/boot/stage2/"*old* ; sed -i '/_OLD=/d' "$T/root/boot/stage2/stage2.conf"
run
check "trying but no previous kernel on record: the new one starts" "last | grep -q 'vmlinuz-6.18.2'"

new_root; echo armed > "$T/root/boot/stage2/trial"; rm "$T/root/boot/vmlinuz-6.18.2"
run; rc=$?
check "armed trial but the kernel file is missing: the trial is cancelled (nothing was tried)" "[ ! -f $T/root/boot/stage2/trial ]"
new_root; rm "$T/root/boot/vmlinuz-6.18.2"
run; rc=$?
check "kernel file missing: nothing loaded, the script returns 0 (this kernel boots the root)" "[ $rc = 0 ] && [ \$(loads) = 0 ] && grep -q 'files missing' $T/out"

new_root
run FAIL_S="Operation not permitted"
check "kexec_file_load refused for lockdown or signature: no kexec_load retry, returns 0" "[ \$(grep -c '^-c' $T/kexec.log) = 0 ] && ! grep -qx -- '-e' $T/kexec.log && grep -q 'not retrying' $T/out"
new_root
run FAIL_S="Exec format error"
check "kexec_file_load fails otherwise: kexec_load is tried and its kernel starts" "grep -q '^-c -l' $T/kexec.log && tail -n 1 $T/kexec.log | grep -qx -- '-e'"
new_root; echo armed > "$T/root/boot/stage2/trial"
run FAIL_S="Exec format error" FAIL_C="Invalid argument"
check "both fail: returns 0, no kexec -e, the trial armed for this boot is cancelled" "! grep -qx -- '-e' $T/kexec.log && grep -q 'booting this kernel' $T/out && [ ! -f $T/root/boot/stage2/trial ]"
new_root; echo armed > "$T/root/boot/stage2/trial"
run FAIL_S="Operation not permitted"
check "refused for lockdown with a trial armed: trial cancelled, the stage-1 kernel boots the root" "[ ! -f $T/root/boot/stage2/trial ] && grep -q 'kernel trial cancelled' $T/out"

new_root; echo "root=UUID=1234 ro" > "$T/cmdline"
run
check "no synodeb.boot=stage1 (any other boot): the script does nothing" "[ ! -s $T/kexec.log ] && [ ! -s $T/out ]"
new_root; rm -r "$T/root/boot/stage2"
run; rc=$?
check "no /boot/stage2: returns 0 and says so" "[ $rc = 0 ] && [ \$(loads) = 0 ] && grep -q 'booting this kernel' $T/out"

if [ $FAILS = 0 ]; then echo "== all checks passed"; else echo "== $FAILS checks failed"; exit 1; fi
