#!/usr/bin/python3 -I
"""Offline tests for synohwd (no hardware needed): python3 -I synohwd/test_synohwd.py (or pytest)"""
import importlib.util
import os
import stat
import tempfile
import threading
import time
import json
import types

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("synohwd", os.path.join(HERE, "synohwd.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

failures = 0


def check(name, got, want):
    global failures
    ok = got == want
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (expected {want!r})"))


class Feed:
    """Hand-driven parser with a fake clock."""

    def __init__(self):
        self.events, self.replies, self.now = [], [], 1000.0
        self.p = m.Parser(self.events.append, self.replies.append)

    def want(self, cmd):
        self.p.expect, self.p.expect_until = cmd, self.now + 1.0

    def bytes(self, data, step=0.0001):
        for b in data:
            self.now += step
            self.p.feed(b, self.now)
        return self

    def wait(self, s):
        self.now += s
        self.p.tick(self.now)
        return self


# --- parser ---
f = Feed(); f.want("D"); f.bytes("D123X")
check("D normal", (f.replies, f.events), (["123"], []))
f = Feed(); f.want("D"); f.bytes("D*2X")
check("D with '*'", f.replies, ["02"])
f = Feed(); f.want("D"); f.bytes("D12a")
check("D without X, then reset 'a'", (f.replies, f.events), ([], ["a"]))
f = Feed(); f.want("D"); f.bytes("D12").wait(0.6).bytes("0")
check("D timed out (0.5 s), then power '0'", (f.replies, f.events), ([], ["0"]))
f = Feed(); f.want("D"); f.bytes("D12"); f.now += 0.6; f.bytes("0")
check("D timed out without tick, power '0'", f.events, ["0"])
f = Feed(); f.bytes("D0")
check("unsolicited 'D': power not lost", f.events, ["D", "0"])
f = Feed(); f.want("D"); f.bytes("D123456789X0")
check("D too long", (f.replies, f.events), ([], ["X", "0"]))
f = Feed(); f.want("R"); f.bytes("+3abc0")
check("valid '+' frame", (f.replies, f.events), (["abc"], ["0"]))
f = Feed(); f.want("R"); f.bytes("+\xff0")
check("frame with absurd length", (f.replies, f.events), ([], ["\xff", "0"]))
f = Feed(); f.want("R"); f.bytes("+0")
check("frame length 0 = power", f.events, ["0"])
f = Feed(); f.want("R"); f.bytes("+a")
check("frame length 'a' = reset", f.events, ["a"])
f = Feed(); f.want("R"); f.bytes("+9ab").wait(0.6).bytes("a")
check("truncated frame, then reset", (f.replies, f.events), ([], ["a"]))
f = Feed(); f.bytes("+3abc")
check("unsolicited '+'", f.events, list("+3abc"))
f = Feed(); f.want("R"); f.bytes("P31_1_****11*1_d***", step=0.001).wait(0.2)
check("unframed id (DS920+)", (f.replies, f.events), (["P31_1_****11*1_d***"], []))
f = Feed(); f.want("R"); f.bytes("P31_1_0")
check("unframed id ended by power '0'", (f.replies, f.events), (["P31_1_"], ["0"]))
f = Feed(); f.want("R"); f.bytes("P31").wait(0.2).bytes("a")
check("unframed id, then reset", (f.replies, f.events), (["P31"], ["a"]))
f = Feed(); f.bytes("P0")
check("unsolicited 'P': power not lost", f.events, ["P", "0"])

# real reader on a pipe, MicroP without UART
r, w = os.pipe()
up = m.MicroP.__new__(m.MicroP); up.fd = r; up.init_common()
ev, err = [], []


def reader():
    try:
        up.reader(ev.append)
    except OSError as e:
        err.append(str(e))


t = threading.Thread(target=reader, daemon=True); t.start()
os.write(w, b"0a")
time.sleep(0.3)
check("reader: events", ev, ["0", "a"])
up.parser.want("D", 1.0); os.write(w, b"D42X"); time.sleep(0.3)
check("reader: D reply", up.reply, "42")
os.close(w); t.join(3)
check("reader: EOF -> exception", (t.is_alive(), err), (False, ["uP UART: end of file"]))

# --- '1' blocking ---
for cmd, ok in [("V10", True), ("V99", True), ("V01", True), ("V10V11", True), ("2", True),
                ("1", False), ("21", False), ("V1", False), ("V101", False), ("LA1", False),
                ("1V10", False), ("", False)]:
    try:
        m.check_cmd(cmd); got = True
    except ValueError:
        got = False
    check(f"check_cmd {cmd!r}", got, ok)

up2 = m.MicroP.__new__(m.MicroP); up2.init_common(); up2.fd = None
try:
    up2.send("21"); refused = False
except ValueError:
    refused = True
check("MicroP.send('21') refused before writing", refused, True)

# --- fan hysteresis (quiet disk table) ---
fan = m.Fan(dict(m.DEFAULTS)); tab = m.FAN_TABLES["low"]["disk"]
seq = [40, 47, 53, 50, 49, 45, 43, 42, 59, 56, 55, 54]
check("hysteresis", [fan.step("disk", x, tab) for x in seq],
      [50, 60, 70, 70, 60, 60, 50, 50, 99, 99, 80, 80])
fan = m.Fan(dict(m.DEFAULTS))
s = {"cpu": 50, "disk": {"bay1": 62}, "nvme": {}, "nic": {}}
duty, crit = fan.duty(s)
check("duty with a disk at 62 °C", (duty, crit is not None), (99, True))

# --- thermal shutdown: 2 consecutive readings ---
th = m.Thermal()
check("thermal: threshold, normal, threshold", [th.update(x) for x in ("c", None, "c")],
      [False, False, False])
check("thermal: second in a row", th.update("c"), True)

# --- absurd temperatures discarded ---
with tempfile.TemporaryDirectory() as d:
    for n, v in ((1, 200000), (2, 45000), (3, -30000)):
        with open(f"{d}/temp{n}_input", "w") as fh:
            fh.write(str(v))
    check("hwmon_temp discards >150 and <-20", m.hwmon_temp(d), 45.0)

# --- fan failure ---
fh_ = m.FanHealth()
check("alarm 1 cycle", fh_.update([1, 0], 0), False)
check("alarm 2 cycles", fh_.update([1, 0], 20), True)
check("alarm cleared", fh_.update([0, 0], 40), False)
fh_.event(100)
check("recent 'f' event", fh_.update([0, 0], 110), True)
check("'f' event after 60 s", fh_.update([0, None], 161), False)

# --- hdparm -C (fake) ---
with tempfile.TemporaryDirectory() as d:
    hp = f"{d}/hdparm"
    with open(hp, "w") as fh:
        fh.write('#!/bin/sh\nprintf "\\n%s:\\n drive state is:  $STATE\\n" "$2"\n')
    os.chmod(hp, stat.S_IRWXU)
    old = os.environ["PATH"]; os.environ["PATH"] = f"{d}:{old}"
    os.environ["STATE"] = "standby"; check("hdparm standby", m.disk_asleep("sda"), True)
    os.environ["STATE"] = "active/idle"; check("hdparm active", m.disk_asleep("sda"), False)
    os.environ["PATH"] = "/nonexistent"; check("hdparm missing", m.disk_asleep("sda"), None)
    os.environ["PATH"] = old

# --- disk LEDs: bay -> ATA port -> kernel trigger ---
check("led empty bay", m.led_target(False, None, None, None), ("none", 0, 0))
check("led disk not detected", m.led_target(True, None, None, None), ("none", 1, 0))
check("led disk ok", m.led_target(True, "sda", 5, "running"), ("ata5", 1, 0))
check("led disk in error", m.led_target(True, "sda", 5, "offline"), ("none", 0, 1))
with tempfile.TemporaryDirectory() as d:
    # fake sysfs: JMB585 (00:01.5) ports ata1..ata5, FCH (00:08.2) ata7, ata8
    jmb = f"{d}/devices/pci0000:00/0000:00:01.5/0000:02:00.0"
    fch = f"{d}/devices/pci0000:00/0000:00:08.2/0000:0c:00.0"
    for c, ports in ((jmb, (1, 2, 3, 4, 5)), (fch, (7, 8))):
        for n in ports:
            os.makedirs(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0")
        os.makedirs(f"{c}/ata_link_x", exist_ok=True)      # non-numeric ata* name
    os.makedirs(f"{d}/block")
    for dev, c, n in (("sda", jmb, 2), ("sdb", fch, 7), ("sdc", fch, 8)):
        os.makedirs(f"{d}/block/{dev}")
        os.symlink(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0", f"{d}/block/{dev}/device")
    with open(f"{fch}/ata8/host8/target8:0:0/8:0:0:0/state", "w") as fh:
        fh.write("offline\n")
    with open(f"{fch}/ata7/host7/target7:0:0/7:0:0:0/state", "w") as fh:
        fh.write("running\n")
    m.SYS_BLOCK = f"{d}/block"
    check("bay_disks", m.bay_disks(), {2: ("sda", 2), 3: ("sdb", 7), 4: ("sdc", 8)})
    check("bay_block_devices", m.bay_block_devices(), {2: "sda", 3: "sdb", 4: "sdc"})
    check("model_bays DS923+", m.model_bays("DS923+"), m.MODEL_BAYS["DS923+"])
    check("model_bays other model", m.model_bays("DS9999+"), m.MODEL_BAYS["DS923+"])
    check("model_bays DS1019+", sorted(m.model_bays("DS1019+")), [1, 2, 3, 4, 5])
    saved, m.BAYS = m.BAYS, m.model_bays("DS1522+")
    check("bay_disks DS1522+", m.bay_disks(), {2: ("sda", 2), 4: ("sdb", 7), 5: ("sdc", 8)})
    m.BAYS = saved

    # fake LEDs and presence
    m.LEDS, m.PLATFORM = f"{d}/leds", f"{d}/platform"
    os.makedirs(m.PLATFORM)
    for b, p in ((1, 0), (2, 1), (3, 1), (4, 1)):
        with open(f"{m.PLATFORM}/bay{b}_present", "w") as fh:
            fh.write(f"{p}\n")
    for b in range(1, 5):
        for col in ("green", "orange"):
            os.makedirs(f"{m.LEDS}/syno:{col}:disk{b}")
            for a, v in (("trigger", "[none] disk-activity ata1 ata2 ata3 ata4 ata5 ata7 ata8"),
                         ("brightness", "9")):
                with open(f"{m.LEDS}/syno:{col}:disk{b}/{a}", "w") as fh:
                    fh.write(v)
    dm = m.Daemon.__new__(m.Daemon)

    def leds():
        return {b: tuple(m.read(f"{m.LEDS}/syno:{c}:disk{b}/{a}")
                         for c, a in (("green", "trigger"), ("green", "brightness"),
                                      ("orange", "brightness")))
                for b in range(1, 5)}

    shown = {}
    dm.led_step(shown, 255)
    check("led_step full brightness", leds(),
          {1: ("none", "0", "0"), 2: ("ata2", "9", "0"), 3: ("ata7", "9", "0"),
           4: ("none", "0", "255")})
    os.unlink(f"{d}/block/sdb/device")                        # disk 3 gone, bay occupied
    dm.led_step(shown, 255)
    check("led_step disk not detected", leds()[3], ("none", "255", "0"))
    shown = {}
    dm.led_step(shown, 40)
    check("led_step dimmed: trigger + brightness", leds()[2], ("ata2", "40", "0"))
    with open(f"{m.LEDS}/syno:green:disk2/trigger", "w") as fh:
        fh.write("[none] disk-activity")                      # kernel without ATA_LEDS
    shown = {}
    dm.led_step(shown, 255)
    check("led_step without ataN trigger: steady green", leds()[2], ("none", "255", "0"))
    os.unlink(f"{m.PLATFORM}/bay2_present")                 # no presence pin (DS415+ bay 4)
    shown = {}
    dm.led_step(shown, 255)
    check("led_step no presence pin, disk found", leds()[2], ("none", "255", "0"))
    os.unlink(f"{m.PLATFORM}/bay1_present")
    shown = {}
    dm.led_step(shown, 255)
    check("led_step no presence pin, no disk", leds()[1], ("none", "0", "0"))
    os.rename(m.LEDS, f"{d}/leds-later")                  # LED driver not bound yet
    shown = {}
    dm.led_step(shown, 255)
    check("led_step without LEDs: nothing marked as set", shown, {})
    os.rename(f"{d}/leds-later", m.LEDS)
    with open(f"{m.LEDS}/syno:orange:disk3/brightness", "w") as fh:
        fh.write("9")                                         # power-on state
    dm.led_step(shown, 255)
    check("led_step: LEDs that appear later are set", leds()[3], ("none", "255", "0"))

# --- synohwd send without the daemon ---
with tempfile.TemporaryDirectory() as d:
    m.CMD_FIFO = f"{d}/cmd"
    m.CTL_SOCK = f"{d}/control.sock"              # none: send falls back to the FIFO

    def send(cmd):
        try:
            m.send(cmd); return "ok"
        except SystemExit as e:
            return str(e)

    check("send without FIFO", "is not running" in send("2"), True)
    os.mkfifo(m.CMD_FIFO, 0o600)
    check("send FIFO without reader (ENXIO)", "nobody reads" in send("2"), True)
    rd = os.open(m.CMD_FIFO, os.O_RDWR)
    check("send with reader", send("V50"), "ok")
    check("send read back", os.read(rd, 64), b"V50\n")
    check("send '1' refused", send("1").startswith("refused"), True)

    try:
        real_write, m.os.write = m.os.write, lambda *_: (_ for _ in ()).throw(BlockingIOError())
        check("send FIFO full", "busy" in send("2"), True)
    finally:
        m.os.write = real_write
    os.close(rd)

# --- control socket ---
with tempfile.TemporaryDirectory() as d:
    import socket, threading
    m.CTL_SOCK = f"{d}/control.sock"
    m.STATUS = f"{d}/status.json"

    class FakeUp:
        def __init__(self):
            self.sent = []

        def send(self, cmd):
            m.check_cmd(cmd)
            self.sent.append(cmd)

    fake = types.SimpleNamespace(up=FakeUp(), stop=threading.Event())
    for name in ("ctl_request", "ctl_conn", "ctl_loop"):
        setattr(fake, name, types.MethodType(getattr(m.Daemon, name), fake))
    t = threading.Thread(target=fake.ctl_loop, daemon=True)
    t.start()
    for _ in range(50):
        if os.path.exists(m.CTL_SOCK):
            break
        time.sleep(0.05)
    check("ctl socket mode 0600", oct(os.stat(m.CTL_SOCK).st_mode & 0o777), "0o600")

    def ctl(*lines):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(5)
            c.connect(m.CTL_SOCK)
            c.sendall("".join(x + "\n" for x in lines).encode())
            buf = b""
            while buf.count(b"\n") < len(lines):
                data = c.recv(4096)
                if not data:
                    break
                buf += data
        return [json.loads(x) for x in buf.decode().splitlines()]

    check("ctl ping", ctl('{"cmd": "ping"}'), [{"ok": True, "schema": 1}])
    check("ctl status before the first write", ctl('{"cmd": "status"}')[0]["ok"], False)
    with open(m.STATUS, "w") as fh:
        json.dump({"fan_duty": 30}, fh)
    check("ctl status", ctl('{"cmd": "status"}'), [{"ok": True, "status": {"fan_duty": 30}}])
    r = ctl('{"cmd": "send", "up": "V40"}', '{"cmd": "send", "up": "1"}', "nonsense",
            '{"cmd": "reboot"}', '{"cmd": "send", "up": 2}', "[1]")
    check("ctl send ok", r[0], {"ok": True})
    check("ctl send '1' refused with the reason", "hard power-off" in r[1]["error"], True)
    check("ctl not JSON", r[2]["ok"] is False and "not JSON" in r[2]["error"], True)
    check("ctl unknown cmd", r[3]["ok"], False)
    check("ctl send without a string", r[4]["ok"], False)
    check("ctl not an object", r[5]["ok"], False)
    check("ctl only the valid command reached the uP", fake.up.sent, ["V40"])

    def send(cmd):
        try:
            m.send(cmd); return "ok"
        except SystemExit as e:
            return str(e)

    m.CMD_FIFO = f"{d}/no-fifo"
    check("synohwd send through the socket", send("2"), "ok")
    check("synohwd send through the socket, read back", fake.up.sent[-1], "2")
    fake.up.send = lambda cmd: (_ for _ in ()).throw(ValueError("uP says no"))
    check("synohwd send: daemon refusal shown", send("2"), "refused: uP says no")
    fake.stop.set()
    t.join(5)
    check("ctl socket removed at exit", os.path.exists(m.CTL_SOCK), False)

# --- malformed uP commands ---
for cmd in ("VV11", "V", "V9", "VX1", "C", "2C", "LA1", "x", "V10 ", "V1a", "VVV"):
    try:
        m.check_cmd(cmd); got = True
    except ValueError:
        got = False
    check(f"check_cmd refuses {cmd!r}", got, False)
for cmd in ("D", "R", "t", "u", "@", "AB", ":;", "V0099"):
    try:
        m.check_cmd(cmd); got = True
    except ValueError:
        got = False
    check(f"check_cmd accepts {cmd!r}", got, True)

# --- duty fail-safe ---
OK = {"cpu": 40.0, "disk": {"bay1": 30.0}, "nvme": {"nvme0": 35.0}, "nic": {}}


def duty_of(s, fan_fail=False, **conf):
    return m.Fan(m.validate_conf(conf)).duty(s, fan_fail)


check("duty all cool", duty_of(OK), (50, None))
check("duty no sensors at all", duty_of({"cpu": None, "disk": {}, "nvme": {}, "nic": {}})[0], 99)
check("duty CPU missing", duty_of({**OK, "cpu": None})[0], 99)
check("duty disk without reading", duty_of({**OK, "disk": {"bay1": 30.0, "bay2": None}})[0], 99)
check("duty NVMe without reading", duty_of({**OK, "nvme": {"nvme0": None}})[0], 99)
check("duty NIC without reading is fine", duty_of({**OK, "nic": {"eth": None}})[0], 50)
check("duty fan failure", duty_of(OK, fan_fail=True), (99, None))
check("duty full mode keeps the critical reason",
      duty_of({**OK, "cpu": 96.0}, fan_mode="full"), (99, "cpu 96°C >= 95°C"))
check("duty 0.0 °C is a reading", duty_of({**OK, "cpu": 0.0, "disk": {"bay1": 0.0}}), (50, None))
fan = m.Fan(dict(m.DEFAULTS))
check("duty recovers after the sensor returns",
      [fan.duty(x)[0] for x in ({**OK, "cpu": None}, OK)], [99, 50])

# --- 0.0 °C readings in sensors() (fake hwmon / sysfs) ---
with tempfile.TemporaryDirectory() as d:
    real_by_name, real_path = m.hwmon_by_name, os.environ["PATH"]
    hw = {}
    for name, files in (("k10temp", {"temp1_input": "0", "temp1_label": "Tctl",
                                     "temp2_input": "50000"}),
                        ("nvme", {"temp1_input": "0", "temp1_label": "Composite",
                                  "temp2_input": "60000"})):
        os.makedirs(f"{d}/{name}")
        for fn, v in files.items():
            with open(f"{d}/{name}/{fn}", "w") as fh:
                fh.write(v)
        hw[name] = [f"{d}/{name}"]
    os.makedirs(f"{d}/ctrl/nvme0"); os.makedirs(f"{d}/ctrl/nvme1")
    os.makedirs(f"{d}/block/sda/device/hwmon/hwmon9"); os.makedirs(f"{d}/block/sdb/device")
    with open(f"{d}/block/sda/device/hwmon/hwmon9/temp1_input", "w") as fh:
        fh.write("0")
    m.hwmon_by_name = lambda n: hw.get(n, [])
    m.SYS_BLOCK, m.NVME_CLASS = f"{d}/block", f"{d}/ctrl"
    os.environ["PATH"] = "/nonexistent"                       # no hdparm
    real_dt = m.DRIVETEMP
    try:
        m.DRIVETEMP = d                                       # drivetemp loaded
        s = m.sensors({1: "sda", 2: "sdb"})
        m.DRIVETEMP = f"{d}/nonexistent"                      # drivetemp not loaded
        s_nomod = m.sensors({1: "sda", 2: "sdb"})
        last = {"bay2": 40.0}                                 # sdb had a sensor before
        m.DRIVETEMP = d
        s_gone = m.sensors({1: "sda", 2: "sdb"}, last)
    finally:
        m.hwmon_by_name, os.environ["PATH"] = real_by_name, real_path
        m.DRIVETEMP = real_dt
    check("sensors: Tctl 0.0 °C kept", s["cpu"], 0.0)
    check("sensors: disk 0.0 °C kept, disk drivetemp does not support left out", s["disk"],
          {"bay1": 0.0})
    check("sensors: drivetemp not loaded = no reading", s_nomod["disk"], {"bay1": 0.0, "bay2": None})
    check("sensors: disk sensor gone = no reading", s_gone["disk"], {"bay1": 0.0, "bay2": None})
    check("sensors: NVMe Composite 0.0 °C kept, controller without hwmon = None",
          sorted(s["nvme"].values(), key=str), [0.0, None])

# --- fans: unreadable tach with the platform hwmon present ---
with tempfile.TemporaryDirectory() as d:
    for fn, v in (("fan1_input", "1200"), ("fan1_alarm", "0")):     # fan2 attributes missing
        with open(f"{d}/{fn}", "w") as fh:
            fh.write(v)
    fans = m.fans_of([d])
    check("fans_of lists both fans", fans,
          [{"fan": 1, "rpm": 1200, "alarm": 0}, {"fan": 2, "rpm": None, "alarm": None}])
    fh_ = m.FanHealth()
    check("unreadable tach: 1 cycle tolerated (ENODATA after probe)",
          fh_.update([f["alarm"] for f in fans], 0), False)
    check("unreadable tach: 2 cycles = failure", fh_.update([f["alarm"] for f in fans], 20), True)
    check("no platform hwmon: no fans", m.fans_of([]), [])
    check("one-fan model (DS220+): only fan1", [f["fan"] for f in m.fans_of([d], m.MODEL_FANS["DS220+"])], [1])

# --- config validation ---
check("conf defaults", m.validate_conf({}), m.DEFAULTS)
bad = {"power_button": True, "fan_period": 0, "fan_min_duty": 12.5, "hysteresis": -1,
       "fan_mode": "turbo", "led_brightness": 1000, "disk_standby_minutes": "20",
       "reset_button": "command:", "wol": 1, "nonsense": 3, "led_activity_hz": 4}
c = m.validate_conf(bad)
check("conf bool for a string -> default", c["power_button"], "poweroff")
check("conf fan_period 0 -> clamped to 5", c["fan_period"], 5)
check("conf float duty -> default", c["fan_min_duty"], 0)
check("conf hysteresis -1 -> 0", c["hysteresis"], 0)
check("conf unknown fan_mode -> default", c["fan_mode"], "low")
check("conf led_brightness 1000 -> 255", c["led_brightness"], 255)
check("conf string minutes -> default", c["disk_standby_minutes"], 0)
check("conf empty command -> default", c["reset_button"], "log")
check("conf int for a bool -> default", c["wol"], False)
check("conf unknown keys dropped", ("nonsense" in c, "led_activity_hz" in c), (False, False))
good = {"power_button": "command:/usr/local/bin/x", "fan_period": 60, "fan_min_duty": 70,
        "fan_mode": "high", "wol": True, "reset_button": "ignore"}
check("conf valid values kept", {k: m.validate_conf(good)[k] for k in good}, good)
check("conf only DEFAULTS keys", set(c), set(m.DEFAULTS))

# --- uP writes: EIO retried, then raised; fail-safe never raises ---
r, w = os.pipe()
up3 = m.MicroP.__new__(m.MicroP); up3.init_common(); up3.fd = w
calls = []


def flaky(fd, data, real=os.write):
    calls.append(data)
    if len(calls) == 1:
        raise OSError(m.errno.EIO, "Input/output error")
    return real(fd, data)


real_write, m.os.write = m.os.write, flaky
try:
    up3.send("V50")
finally:
    m.os.write = real_write
check("send: EIO retried", (len(calls), os.read(r, 16)), (2, b"V50"))
m.os.write = lambda *_: (_ for _ in ()).throw(OSError(m.errno.EIO, "Input/output error"))
try:
    try:
        up3.send("V50"); raised = False
    except OSError:
        raised = True
    check("send: persistent EIO raised", raised, True)
    up3.fail_safe()
    check("fail_safe swallows the error", True, True)
finally:
    m.os.write = real_write
up3.fail_safe()
check("fail_safe writes V99", os.read(r, 16), b"V99")
os.close(r); os.close(w)

# --- status file: broken JSON / missing keys ---
with tempfile.TemporaryDirectory() as d:
    m.STATUS = f"{d}/status.json"
    for content, want in (("{not json", "unreadable"), ('{"time": 1}', "unexpected content")):
        with open(m.STATUS, "w") as fh:
            fh.write(content)
        try:
            m.status(); got = "ok"
        except SystemExit as e:
            got = str(e)
        check(f"status with {content!r}", want in got, True)


# DS920+: Marvell 88SE9235 (01:00.0 behind 00:13.0) ata3..ata6, SoC SATA (00:12.0) ata1, ata2
with tempfile.TemporaryDirectory() as d:
    mv = f"{d}/devices/pci0000:00/0000:00:13.0/0000:01:00.0"
    soc = f"{d}/devices/pci0000:00/0000:00:12.0"
    for c, ports in ((mv, (3, 4, 5, 6)), (soc, (1, 2))):
        for n in ports:
            os.makedirs(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0")
    os.makedirs(f"{d}/block")
    # disks in bay 1 (Marvell port 1 = ata4), the eSATA port (ata6) and bay 4 (SoC port 1 = ata2)
    for dev, c, n in (("sda", mv, 4), ("sdb", mv, 6), ("sdc", soc, 2)):
        os.makedirs(f"{d}/block/{dev}")
        os.symlink(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0", f"{d}/block/{dev}/device")
    saved_blk, saved, m.SYS_BLOCK, m.BAYS = m.SYS_BLOCK, m.BAYS, f"{d}/block", m.model_bays("DS920+")
    check("bay_disks DS920+", m.bay_disks(), {1: ("sda", 4), 4: ("sdc", 2)})
    m.SYS_BLOCK, m.BAYS = saved_blk, saved

# DS920+ revision r1, topology and disks of the report (#26): ASM1061 behind 00:13.0 (ata3-4),
# 88SE9170 behind 00:13.1 (ata5-6)
with tempfile.TemporaryDirectory() as d:
    asm = f"{d}/devices/pci0000:00/0000:00:13.0/0000:01:00.0"
    mv = f"{d}/devices/pci0000:00/0000:00:13.1/0000:02:00.0"
    soc = f"{d}/devices/pci0000:00/0000:00:12.0"
    for c, ports in ((soc, (1, 2)), (asm, (3, 4)), (mv, (5, 6))):
        for n in ports:
            os.makedirs(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0")
    os.makedirs(f"{d}/block")
    for dev, c, n in (("sdb", soc, 1), ("sdc", soc, 2), ("sdd", asm, 3), ("sde", mv, 5)):
        os.makedirs(f"{d}/block/{dev}")
        os.symlink(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0", f"{d}/block/{dev}/device")
    for cls, want in (("0x010601", "DS920+ r1"), ("0x020000", "DS920+")):
        with open(f"{mv}/class", "w") as f:
            f.write(cls + "\n")
        check(f"ds920_board, {cls} behind 00:13.1",
              m.ds920_board(f"{d}/devices/pci0000:00"), want)
    check("ds920_board without the device", m.ds920_board(f"{d}/none"), "DS920+")
    saved_blk, saved, m.SYS_BLOCK, m.BAYS = m.SYS_BLOCK, m.BAYS, f"{d}/block", m.model_bays("DS920+ r1")
    check("bay_disks DS920+ r1", m.bay_disks(),
          {1: ("sdd", 3), 2: ("sde", 5), 3: ("sdb", 1), 4: ("sdc", 2)})
    m.SYS_BLOCK, m.BAYS = saved_blk, saved

# DS415+: AHCI ports right under the SoC SATA functions, the SiI3132 is not a bay; the
# model comes from the board file, the DMI name being a placeholder
with tempfile.TemporaryDirectory() as d:
    s6 = f"{d}/devices/pci0000:00/0000:00:18.0"
    s3 = f"{d}/devices/pci0000:00/0000:00:17.0"
    sil = f"{d}/devices/pci0000:00/0000:00:01.0/0000:01:00.0"
    for c, ports in ((s3, (1, 2, 3, 4)), (s6, (5, 6)), (sil, (7, 8))):
        for n in ports:
            os.makedirs(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0")
    os.makedirs(f"{d}/block")
    # the disks of the report: bay 1 ata5, bay 2 ata6, bay 3 ata1, bay 4 ata2; one on the SiI3132
    for dev, c, n in (("sda", s6, 5), ("sdb", s6, 6), ("sdc", s3, 1), ("sdd", s3, 2), ("sde", sil, 7)):
        os.makedirs(f"{d}/block/{dev}")
        os.symlink(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0", f"{d}/block/{dev}/device")
    saved_blk, saved, m.SYS_BLOCK, m.BAYS = m.SYS_BLOCK, m.BAYS, f"{d}/block", m.model_bays("DS415+")
    check("bay_disks DS415+", m.bay_disks(),
          {1: ("sda", 5), 2: ("sdb", 6), 3: ("sdc", 1), 4: ("sdd", 2)})
    m.SYS_BLOCK, m.BAYS = saved_blk, saved
    board = f"{d}/board"
    with open(board, "w") as fh:
        fh.write('#!/bin/sh\n[ "$1" = MODEL ] && echo "DS415+"\n')
    os.chmod(board, 0o755)
    check("model_name MohonPeak -> board file", m.model_name("MohonPeak", board), "DS415+")
    check("model_name known DMI name", m.model_name("DS920+", board), "DS920+")
    check("model_name no board helper", m.model_name("MohonPeak", f"{d}/none"), "MohonPeak")

# DS916+: bays 1-2 on the Marvell 88SE9215 behind 00:1c.2, bays 3-4 on the SoC SATA; paths and
# disk order as under DSM (disk 1 is ata3); a disk on the eSATA port (ata5) is not a bay
with tempfile.TemporaryDirectory() as d:
    soc = f"{d}/devices/pci0000:00/0000:00:13.0"
    mv = f"{d}/devices/pci0000:00/0000:00:1c.2/0000:03:00.0"
    for c, ports in ((soc, (1, 2)), (mv, (3, 4, 5, 6))):
        for n in ports:
            os.makedirs(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0")
    os.makedirs(f"{d}/block")
    for dev, c, n in (("sda", mv, 3), ("sdb", mv, 4), ("sdc", soc, 1), ("sdd", soc, 2), ("sde", mv, 5)):
        os.makedirs(f"{d}/block/{dev}")
        os.symlink(f"{c}/ata{n}/host{n}/target{n}:0:0/{n}:0:0:0", f"{d}/block/{dev}/device")
    saved_blk, saved, m.SYS_BLOCK, m.BAYS = m.SYS_BLOCK, m.BAYS, f"{d}/block", m.model_bays("DS916+")
    check("bay_disks DS916+", m.bay_disks(),
          {1: ("sda", 3), 2: ("sdb", 4), 3: ("sdc", 1), 4: ("sdd", 2)})
    m.SYS_BLOCK, m.BAYS = saved_blk, saved

# --- DS2415+: twelve bays on three controllers in PCI order; a disk of the expansion unit
# (behind 00:04.0) is not a bay. Expansion unit DX1215: bay = 3 * EMID + SCSI channel + 1 ---
with tempfile.TemporaryDirectory() as d:
    root = f"{d}/devices/pci0000:00"
    c1 = f"{root}/0000:00:01.0/0000:01:00.0/0000:02:02.0/0000:03:00.0"
    c2, c3 = f"{root}/0000:00:02.0/0000:05:00.0", f"{root}/0000:00:03.0/0000:06:00.0"
    ex = f"{root}/0000:00:04.0/0000:07:00.0"
    for c, first in ((c1, 7), (c2, 11), (c3, 15), (ex, 19)):
        for n in range(first, first + 4):
            os.makedirs(f"{c}/ata{n}/host{n}")
    os.makedirs(f"{d}/block")
    # as on the unit: bay 1 on ata7, bay 10 on ata16; expansion bays 4 (ata20) and 8 (ata21, channel 1)
    for dev, c, n, chan in (("sda", c1, 7, 0), ("sdb", c3, 16, 0), ("sdf", ex, 20, 0), ("sdg", ex, 21, 1)):
        os.makedirs(f"{d}/block/{dev}")
        os.makedirs(f"{c}/ata{n}/host{n}/target{n}:{chan}:0/{n}:{chan}:0:0")
        os.symlink(f"{c}/ata{n}/host{n}/target{n}:{chan}:0/{n}:{chan}:0:0", f"{d}/block/{dev}/device")
    hw = f"{d}/hwmon/hwmon6"
    os.makedirs(hw)

    def put(name, value, where=hw):
        with open(f"{where}/{name}", "w") as fh:
            fh.write(f"{value}\n")

    for fn, v in (("name", "synology_dx1215"), ("unit_name", "DX1215"), ("confirmed", 1), ("pwm1", 255),
                  ("fan1_alarm", 0), ("fan2_alarm", 0), ("pmps", "ata19 0\nata20 1\nata21 2\nata22 3")):
        put(fn, v)
    real = (m.SYS_BLOCK, m.BAYS, m.HWMON, m.PRODUCT, m.LEDS, m.PLATFORM, m.disk_temps, m.notify)
    m.SYS_BLOCK, m.BAYS, m.HWMON = f"{d}/block", m.model_bays("DS2415+"), f"{d}/hwmon"
    try:
        check("model bays DS2415+", (sorted(m.BAYS), m.BAYS[5], m.BAYS[12]),
              (list(range(1, 13)), ("00:02.0", 0), ("00:03.0", 3)))
        check("bay_disks DS2415+", m.bay_disks(), {1: ("sda", 7), 10: ("sdb", 16)})
        check("expansion unit", m.expansion_units(),
              [{"key": "DX1215 on ata19", "model": "DX1215", "dir": hw, "disks": {4: "sdf", 8: "sdg"}}])
        check("DS2415+: both fans expected", m.MODEL_FANS.get("DS2415+", 2), 2)

        def level(temps, asleep=(), alarm=False, **conf):
            return m.expansion_level(m.Fan(m.validate_conf(conf)), {"key": "k", "model": "DX1215"},
                                     temps, list(asleep), alarm)
        for name, got, want in (
                ("cool", level({"a": 28.0, "b": 22.0}), (64, "disk temperature", None)),
                ("48 °C", level({"a": 48.0, "b": 22.0}), (128, "disk temperature", None)),
                ("55 °C", level({"a": 55.0}), (255, "disk temperature", None)),
                ("61 °C", level({"a": 61.0}), (255, "disk temperature", "DX1215 disk 61°C >= 61°C")),
                ("no disk", level({}), (128, "no disk temperature", None)),
                ("asleep, never read", level({}, ["a"]), (64, "disks asleep", None)),
                ("one disk without a reading", level({"a": 20.0, "b": None}), (128, "a disk without a reading", None)),
                ("hot disk, one without a reading", level({"a": 56.0, "b": None})[0], 255),
                ("fan alarm", level({"a": 20.0}, alarm=True), (255, "fan alarm", None)),
                ("fan_mode full", level({"a": 20.0}, fan_mode="full"), (255, "fan_mode full", None))):
            check(f"expansion level: {name}", got, want)
        f_ = m.Fan(m.validate_conf({}))
        check("expansion level: hysteresis", [m.expansion_level(f_, {"key": "k", "model": "DX1215"},
              {"a": t}, [], False)[0] for t in (49.0, 46.0, 45.0)], [128, 128, 64])

        # the daemon: sets the level, keeps quiet when nothing changes, reports an alarm once
        ex_d = m.Daemon.__new__(m.Daemon)
        ex_d.conf, ex_d.last_disk, ex_d.exp_health, ex_d.exp_seen = m.validate_conf({}), {}, {}, {}
        ex_d.fan = m.Fan(ex_d.conf)
        ex_d.state = {"expansion": [], "events": []}
        ups, sent, temp = [], [], {"t": 28.0}
        ex_d.up = types.SimpleNamespace(send=ups.append)
        m.notify = lambda ev, *a, **k: sent.append(ev)
        m.disk_temps = lambda disks, last: ({k: temp["t"] for k in disks}, [])
        check("expansion step: full -> low", (ex_d.expansion_step(), m.read(f"{hw}/pwm1")), (None, "64"))
        st = ex_d.state["expansion"][0]
        check("expansion status", (st["pwm"], st["answers"], st["fan_alarm"], st["bays"][8]),
              (64, True, False, {"device": "sdg", "temp": 28.0, "asleep": False}))
        temp["t"] = 62.0
        check("expansion step: too hot", (ex_d.expansion_step(), m.read(f"{hw}/pwm1")),
              ("DX1215 disk 62°C >= 61°C", "255"))
        temp["t"] = 28.0
        put("fan2_alarm", 1)
        ex_d.expansion_step(); ex_d.expansion_step(); ex_d.expansion_step()
        check("expansion step: fan alarm", (m.read(f"{hw}/pwm1"), sent, ups), ("255", ["fan_failure"], ["3"]))
        put("fan2_alarm", 0)
        ex_d.expansion_step()
        check("expansion step: alarm over", (m.read(f"{hw}/pwm1"), sent), ("64", ["fan_failure", "fans_ok"]))
        os.unlink(f"{hw}/pwm1")                                  # reads fail: the unit is off
        ex_d.expansion_step(); ex_d.expansion_step()
        check("expansion step: unit off", (ex_d.state["expansion"][0]["answers"],
              [e[1] for e in ex_d.state["events"]].count("DX1215 on ata19: does not answer"),
              os.path.exists(f"{hw}/pwm1")), (False, 1, False))
        put("pwm1", 64)
        ex_d.expansion_release()
        check("expansion fans when synohwd stops", m.read(f"{hw}/pwm1"), "255")
        # DX517: one PMP, five bays on channels 0-4, FULL from 58 °C
        for fn, v in (("name", "synology_dx517"), ("unit_name", "DX517"), ("pmps", "ata21 0")):
            put(fn, v)
        os.makedirs(f"{d}/block/sdh")
        os.makedirs(f"{ex}/ata21/host21/target21:4:0/21:4:0:0")
        os.symlink(f"{ex}/ata21/host21/target21:4:0/21:4:0:0", f"{d}/block/sdh/device")
        check("expansion unit DX517", m.expansion_units(),
              [{"key": "DX517 on ata21", "model": "DX517", "dir": hw, "disks": {2: "sdg", 5: "sdh"}}])
        check("expansion level: DX517", [m.expansion_level(m.Fan(m.validate_conf({})), {"key": "k", "model": "DX517"},
              {"a": t}, [], False)[::2] for t in (47.0, 48.0, 57.0, 58.0, 61.0)],
              [(64, None), (128, None), (128, None), (255, None), (255, "DX517 disk 61°C >= 61°C")])
        put("confirmed", 0)
        check("unconfirmed unit left alone", m.expansion_units(), [])

        # bay LEDs: only the orange ones are LED devices
        m.PRODUCT, m.LEDS, m.PLATFORM = "DS2415+", f"{d}/leds", f"{d}/none"
        for b in range(1, 13):
            os.makedirs(f"{m.LEDS}/syno:orange:disk{b}")
            put("brightness", 9, f"{m.LEDS}/syno:orange:disk{b}")
        put("state", "offline", f"{d}/block/sdb/device/")
        shown = {}
        ex_d.led_step(shown, 255)
        check("led_step DS2415+", ({b: m.read(f"{m.LEDS}/syno:orange:disk{b}/brightness") for b in (1, 2, 10)},
              len(shown), os.path.exists(f"{m.LEDS}/syno:green:disk1")), ({1: "0", 2: "0", 10: "255"}, 12, False))
    finally:
        (m.SYS_BLOCK, m.BAYS, m.HWMON, m.PRODUCT, m.LEDS, m.PLATFORM, m.disk_temps, m.notify) = real

# --- fan curves per model ---
check("fan tables DS923+", m.model_fan_tables("DS923+") is m.MODEL_FAN_TABLES.get("DS923+", m.model_fan_tables("x")), True)
check("fan tables DS920+ low disk", m.model_fan_tables("DS920+")["low"]["disk"][0], (0, 20))
check("fan tables DS916+ cpu", (m.model_fan_tables("DS916+")["low"]["cpu"], m.model_fan_tables("DS916+")["low"]["cpu_shutdown"]),
      ([(0, 20), (65, 40), (70, 99)], 90))
check("fan tables DS1522+ high cpu shutdown", m.model_fan_tables("DS1522+")["high"]["cpu_shutdown"], 95)
check("m2 DS1522+ ports", m.MODEL_M2["DS1522+"], {1: "00:01.2", 2: "00:01.3"})
check("ds1522 dimmer levels", m.MODEL_LED_DIMMER["DS1522+"]["levels"], (0x7D, 0x4C, 0x41, 0x30))
for name, tables in [("DS923+", m.model_fan_tables("DS923+"))] + list(m.MODEL_FAN_TABLES.items()):
    for mode, t in tables.items():
        for k in ("disk", "nvme", "cpu", "nic"):
            th = [x for x, _ in t[k]]
            check(f"fan table {name} {mode} {k} ordered, below shutdown",
                  th == sorted(th) and th[-1] < t[f"{k}_shutdown"], True)

# --- CPU temperature on Intel (coretemp, DS920+): the package sensor ---
with tempfile.TemporaryDirectory() as d:
    real_by_name = m.hwmon_by_name
    os.makedirs(f"{d}/coretemp")
    for fn, v in {"temp1_input": "41000", "temp1_label": "Package id 0",
                  "temp2_input": "45000", "temp2_label": "Core 0"}.items():
        with open(f"{d}/coretemp/{fn}", "w") as fh:
            fh.write(v)
    m.hwmon_by_name = lambda n: [f"{d}/coretemp"] if n == "coretemp" else []
    try:
        check("sensors: coretemp package", m.sensors({})["cpu"], 41.0)
    finally:
        m.hwmon_by_name = real_by_name


# M.2 slots: slot -> root port -> NVMe controller and namespace (DS920+: slot 1 behind
# 00:14.1, slot 2 behind 00:14.0; nvme0 is in slot 1 here, as seen on a DS920+)
with tempfile.TemporaryDirectory() as d:
    for ctrl, port, fn in (("nvme0", "0000:00:14.1", "0000:05:00.0"), ("nvme1", "0000:00:14.0", "0000:04:00.0")):
        dev = f"{d}/devices/pci0000:00/{port}/{fn}"
        os.makedirs(dev)
        os.makedirs(f"{d}/class/nvme/{ctrl}/{ctrl}n1")
        os.symlink(dev, f"{d}/class/nvme/{ctrl}/device")
    got = m.m2_slots("DS920+", f"{d}/class/nvme")
    check("m2 slot 1", got["1"], {"present": True, "controller": "nvme0", "device": "nvme0n1",
                                  "pci": "0000:05:00.0", "port": "0000:00:14.1"})
    check("m2 slot 2 device", got["2"]["device"], "nvme1n1")
    check("m2 unknown model", m.m2_slots("DS1621+", f"{d}/class/nvme"), {})
with tempfile.TemporaryDirectory() as d:
    # DS918+ with both slots filled, as measured in #15
    for ctrl, port, fn in (("nvme0", "0000:00:13.1", "0000:02:00.0"), ("nvme1", "0000:00:13.2", "0000:03:00.0")):
        dev = f"{d}/devices/pci0000:00/{port}/{fn}"
        os.makedirs(dev)
        os.makedirs(f"{d}/class/nvme/{ctrl}/{ctrl}n1")
        os.symlink(dev, f"{d}/class/nvme/{ctrl}/device")
    got = m.m2_slots("DS918+", f"{d}/class/nvme")
    check("m2 DS918+ slots", (got["1"]["controller"], got["2"]["controller"]), ("nvme0", "nvme1"))
    # DS1019+: slot 1 behind 00:14.1, slot 2 behind 00:13.2 (measured in #24)
    os.makedirs(f"{d}/devices/pci0000:00/0000:00:14.1/0000:05:00.0")
    os.makedirs(f"{d}/class/nvme/nvme2/nvme2n1")
    os.symlink(f"{d}/devices/pci0000:00/0000:00:14.1/0000:05:00.0", f"{d}/class/nvme/nvme2/device")
    got = m.m2_slots("DS1019+", f"{d}/class/nvme")
    check("m2 DS1019+ slots", (got["1"]["controller"], got["2"]["controller"]), ("nvme2", "nvme1"))
    os.remove(f"{d}/class/nvme/nvme2/device")
    os.rename(f"{d}/class/nvme/nvme2", f"{d}/gone2")
    os.remove(f"{d}/class/nvme/nvme1/device")
    os.rename(f"{d}/class/nvme/nvme1", f"{d}/gone")
    check("m2 empty slot", m.m2_slots("DS920+", f"{d}/class/nvme")["2"]["present"], False)


# LED schedule (DSM led_brightness_schedule): index 24 * weekday + hour, Sunday = 0
marco = "112222210000000001111111" + "122222210000000001111111" * 5 + "112222210000000001111111"
dim = m.MODEL_LED_DIMMER["DS923+"]
tm = lambda y, mo, d, h: time.strptime(f"{y}-{mo}-{d} {h}", "%Y-%m-%d %H")
check("led code Sunday 01", m.led_code(marco, tm(2026, 11, 8, 1)), "1")     # 2026-11-08 is a Sunday
check("led code Monday 01", m.led_code(marco, tm(2026, 11, 9, 1)), "2")
check("led code Saturday 01", m.led_code(marco, tm(2026, 11, 14, 1)), "1")
check("led code Wednesday 10", m.led_code(marco, tm(2026, 11, 11, 10)), "0")
check("led code Friday 20", m.led_code(marco, tm(2026, 11, 13, 20)), "1")
check("led code no schedule", m.led_code("", tm(2026, 11, 13, 3)), "0")
check("led level default", m.led_level(dim, "0", 1), 3)
check("led level reduced", m.led_level(dim, "1", 1), 1)
check("led level reduced capped", m.led_level(dim, "1", 7), 3)
check("led level off", m.led_level(dim, "2", 1), 0)
check("conf led_schedule ok", m.validate_conf({"led_schedule": marco})["led_schedule"], marco)
check("conf led_schedule bad char", m.validate_conf({"led_schedule": "3" * 168})["led_schedule"], "")
check("conf led_schedule short", m.validate_conf({"led_schedule": "0" * 167})["led_schedule"], "")
check("conf led_reduced_level clamp", m.validate_conf({"led_reduced_level": 9})["led_reduced_level"], 7)
with tempfile.TemporaryDirectory() as d:
    os.makedirs(f"{d}/devices/i2c-1/1-0060")
    os.makedirs(f"{d}/bus")
    with open(f"{d}/devices/i2c-1/1-0060/name", "w") as f:
        f.write("atmega1608\n")
    os.symlink(f"{d}/devices/i2c-1/1-0060", f"{d}/bus/1-0060")
    check("i2c bus of atmega1608", m.i2c_bus_of("atmega1608", f"{d}/bus"), 1)
    check("i2c bus of missing", m.i2c_bus_of("LED3943:00", f"{d}/bus"), None)
    os.makedirs(f"{d}/devices/pci/i2c-3")
    with open(f"{d}/devices/pci/i2c-3/name", "w") as f:
        f.write("SMBus I801 adapter at 0000:00:1f.1\n")
    os.symlink(f"{d}/devices/pci/i2c-3", f"{d}/bus/i2c-3")
    check("i2c bus of adapter name", m.i2c_bus_of("SMBus I801 adapter", f"{d}/bus"), 3)
    check("i2c bus of client, adapters listed", m.i2c_bus_of("atmega1608", f"{d}/bus"), 1)
    check("ds920 dimmer", m.MODEL_LED_DIMMER["DS920+"]["levels"], dim["levels"])

# dimmer_step writes only on a change
dmn = m.Daemon.__new__(m.Daemon)
dmn.conf = dict(m.DEFAULTS, led_schedule=marco, led_reduced_level=1)
dmn.dimmer = dim
dmn.state = {"led_level_now": None, "led_mode_now": None}
writes = []
real_bus, real_write = m.i2c_bus_of, m.i2c_write_byte
m.i2c_bus_of = lambda name: 1
m.i2c_write_byte = lambda *a: writes.append(a)
try:
    dmn.dimmer_step(tm(2026, 11, 9, 3))          # Monday 03: off
    dmn.dimmer_step(tm(2026, 11, 9, 4))          # still off: no write
    dmn.dimmer_step(tm(2026, 11, 9, 7))          # reduced
    dmn.dimmer_step(tm(2026, 11, 9, 9))          # normal
    check("dimmer writes", writes, [(1, 0x2E, 0, 0x7D), (1, 0x2E, 0, 0x49), (1, 0x2E, 0, 0x2E)])
    check("dimmer state", (dmn.state["led_level_now"], dmn.state["led_mode_now"]), (3, "normal"))

    # DS1522+: nothing at 0x2E, the dimmer at 0x2F takes the bare value
    def no_2e(bus, addr, reg, value):
        if addr == 0x2E:
            raise OSError(6, "No such device or address")
        writes.append((bus, addr, reg, value))
    writes.clear()
    m.i2c_write_byte = no_2e
    dmn.dimmer = m.MODEL_LED_DIMMER["DS1522+"]
    dmn.state = {"led_level_now": None, "led_mode_now": None}
    dmn.dimmer_step(tm(2026, 11, 9, 9))
    check("ds1522 dimmer at 0x2F", (writes, dmn.state["led_level_now"]), ([(1, 0x2F, None, 0x30)], 3))
    dmn.dimmer = dim
    dmn.state = {"led_level_now": None, "led_mode_now": None}
    try:
        dmn.dimmer_step(tm(2026, 11, 9, 9))
        check("no fallback on other models", "written", "OSError")
    except OSError:
        check("no fallback on other models", len(writes), 1)
finally:
    m.i2c_bus_of, m.i2c_write_byte = real_bus, real_write


def test_all():
    """pytest entry point: the checks above run at import time."""
    assert failures == 0, f"{failures} FAILED"


if __name__ == "__main__":
    print("ALL OK" if not failures else f"{failures} FAILED")
    raise SystemExit(1 if failures else 0)
