#!/usr/bin/env python3
"""Host statistics for the overview's system panel, read from /proc and /sys (Linux only).

  team-sys.py [<repo> [seconds]]    one sample as JSON, with rates over that many seconds (default 1)

Sampler.sample() gives the totals now and the rates since the call before it, so the first call has
no rates. It never waits for another program: nvidia-smi runs in the background and its last answer
is used. Any local process can choose its own command line and directory, so whatever displays a
sample must sanitize its strings (the overview does).
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import time

TOP = 12                # processes kept for each order
NVIDIA_S = 4.0          # seconds between nvidia-smi runs
NVIDIA_MAX_S = 10.0     # a run that takes longer is killed
MIB = 1 << 20
VENDOR = {"0x1002": "amd", "0x10de": "nvidia", "0x8086": "intel"}
# Milliseconds an Intel GPU has spent idle: i915, i915 before its per-GT files, then xe.
IDLE_MS = ("gt/gt*/rc6_residency_ms", "power/rc6_residency_ms", "device/tile*/gt*/gtidle/idle_residency_ms")
NVIDIA_QUERY = ("--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits")
CPU_CHIPS = ("k10temp", "zenpower", "coretemp")
# A sensor label's prefix and what it measures: AMD reports each chiplet (CCD), Intel each core.
CPU_PARTS = (("Tccd", "ccd"), ("Core ", "core"))


def read(path, limit=1 << 16):
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def num(path):
    try:
        return int(read(path, 64).strip())
    except ValueError:
        return None


def mount_of(path):
    """The mount point of the filesystem holding `path`, or None if it cannot be read."""
    try:
        path = os.path.realpath(path)
        dev = os.stat(path).st_dev
        while True:
            up = os.path.dirname(path)
            if up == path or os.stat(up).st_dev != dev:
                return path
            path = up
    except OSError:
        return None


def parse_nvidia(text):
    def val(x, mul=1):
        try:
            return int(float(x)) * mul
        except ValueError:
            return None     # "[N/A]": the card does not report it
    out = []
    for line in text.splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) == 5:
            out.append({"kind": "nvidia", "name": f[0][7:] if f[0].startswith("NVIDIA ") else f[0], "util": val(f[1]),
                        "mem_used": val(f[2], MIB), "mem_total": val(f[3], MIB), "temp": val(f[4])})
    return out


class Sampler:
    def __init__(self, repo=None, root="/", clock=time.monotonic, nvidia_smi=None):
        self.proc, self.sys = os.path.join(root, "proc"), os.path.join(root, "sys")
        self.repo, self.clock = repo, clock
        self.tick, self.page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        self.smi = shutil.which("nvidia-smi") if nvidia_smi is None else nvidia_smi
        self.mount = mount_of(repo) if repo else None
        self.cards = self.find_cards()
        self.temp, self.temp_parts, self.temp_part = self.find_cpu_temps()
        self.thread_core = self.find_thread_cores()
        self.at = None                                   # when the previous sample was taken
        self.cpu0, self.procs0, self.net0 = {}, {}, None
        self.nv, self.nv_run, self.nv_at = [], None, None

    def close(self):
        """Stop an nvidia-smi run that has not finished."""
        run, self.nv_run = self.nv_run, None
        if run is not None:
            run.kill()
            run.wait()
            run.stdout.close()

    def sample(self):
        """One snapshot, or None on a host without /proc."""
        stat = read(os.path.join(self.proc, "stat"))
        if not stat.startswith("cpu"):
            return None
        now = self.clock()
        dt = now - self.at if self.at is not None else 0
        self.at = now
        return {"cpu": self.cpu(stat, dt), "mem": self.mem(), "disk": self.disk(), "net": self.net(dt),
                "gpus": self.gpus(now, dt), "procs": self.procs(dt)}

    def cpu(self, stat, dt):
        cur = {}
        for line in stat.splitlines():
            if not line.startswith("cpu"):
                break
            f = line.split()
            try:
                v = [int(x) for x in f[1:9]]   # user nice system idle iowait irq softirq steal
            except ValueError:
                continue
            if len(v) >= 5:
                cur[f[0]] = (sum(v) - v[3] - v[4], sum(v))
        old, self.cpu0 = self.cpu0, cur

        def pct(k):
            a, b = old.get(k, (0, 0)), cur[k]
            return 100.0 * max(0, b[0] - a[0]) / (b[1] - a[1]) if b[1] > a[1] else 0.0
        try:
            load = [float(x) for x in read(os.path.join(self.proc, "loadavg"), 64).split()[:3]]
        except ValueError:
            load = []
        part = {n: m / 1000.0 for n, m in ((n, num(f)) for n, f in self.temp_parts) if m is not None}
        out = {"pct": None, "cores": [], "load": load, "temp": num(self.temp) if self.temp else None,
               "parts": [part[n] for n in sorted(part)], "part": self.temp_part, "thread_temps": []}
        if out["temp"] is not None:
            out["temp"] /= 1000.0
        if dt > 0 and "cpu" in cur:
            cores = sorted((k for k in cur if k[3:].isdigit()), key=lambda k: int(k[3:]))
            out.update(pct=pct("cpu"), cores=[pct(k) for k in cores])
            if self.temp_part == "core" and self.thread_core:
                # A "Core N" sensor is numbered by core id, which the threads of that core share.
                out["thread_temps"] = [part.get(self.thread_core.get(int(k[3:]))) for k in cores]
        return out

    def find_thread_cores(self):
        """{logical CPU: its core id} on a host with one CPU package, else {}: core ids repeat in each package."""
        cores, packages = {}, set()
        for d in glob.glob(os.path.join(self.sys, "devices/system/cpu/cpu[0-9]*")):
            n, core = os.path.basename(d)[3:], num(os.path.join(d, "topology/core_id"))
            if n.isdigit() and core is not None:
                cores[int(n)] = core
                packages.add(num(os.path.join(d, "topology/physical_package_id")))
        return cores if len(packages) == 1 else {}

    def find_cpu_temps(self):
        """(the file with the package's temperature, its parts as (number, file), what a part is)."""
        for chip in sorted(glob.glob(os.path.join(self.sys, "class/hwmon/hwmon*"))):
            if read(os.path.join(chip, "name"), 32).strip() not in CPU_CHIPS:
                continue
            labels = {read(f, 64).strip(): f[:-len("label")] + "input" for f in glob.glob(os.path.join(chip, "temp*_label"))}
            # Tctl can carry an offset for fan control; Tdie, where the chip has it, is the real figure.
            whole = labels.get("Tdie") or labels.get("Tctl") or next(
                (labels[k] for k in sorted(labels) if k.startswith("Package id")), None)
            for prefix, part in CPU_PARTS:
                parts = sorted((int(k[len(prefix):]), f) for k, f in labels.items()
                               if k.startswith(prefix) and k[len(prefix):].isdigit())
                if parts:
                    return whole, parts, part
            if whole:
                return whole, [], ""
        return None, [], ""

    def mem(self):
        v = {}
        for line in read(os.path.join(self.proc, "meminfo"), 4096).splitlines():
            k, _, rest = line.partition(":")
            if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                try:
                    v[k] = int(rest.split()[0]) * 1024
                except (ValueError, IndexError):
                    pass
        if "MemTotal" not in v or "MemAvailable" not in v:
            return None
        swap = v.get("SwapTotal", 0)
        return {"total": v["MemTotal"], "used": v["MemTotal"] - v["MemAvailable"], "avail": v["MemAvailable"],
                "swap_total": swap, "swap_used": max(0, swap - v.get("SwapFree", 0))}

    def disk(self):
        if not self.mount:
            return None
        try:
            v = os.statvfs(self.repo)
        except OSError:
            return None
        return {"path": self.mount, "total": v.f_blocks * v.f_frsize, "used": (v.f_blocks - v.f_bfree) * v.f_frsize}

    def net(self, dt):
        cur = {}
        for line in read(os.path.join(self.proc, "net/dev")).splitlines()[2:]:
            name, _, rest = line.partition(":")
            f = rest.split()
            try:
                cur[name.strip()] = (int(f[0]), int(f[8]))
            except (ValueError, IndexError):
                pass
        # A container's traffic also crosses its bridge and the host's card: count the cards only.
        names = [n for n in cur if os.path.exists(os.path.join(self.sys, "class/net", n, "device"))] \
            or [n for n in cur if n != "lo"]
        tot = (sum(cur[n][0] for n in names), sum(cur[n][1] for n in names)) if cur else None
        old, self.net0 = self.net0, tot
        if old is None or tot is None or dt <= 0:
            return None
        return {"rx": max(0, tot[0] - old[0]) / dt, "tx": max(0, tot[1] - old[1]) / dt}

    def procs(self, dt):
        cur, rows = {}, []
        try:
            names = os.listdir(self.proc)
        except OSError:
            names = []
        for d in names:
            if not d.isdigit():
                continue
            try:
                with open(os.path.join(self.proc, d, "stat"), "rb") as f:
                    s = f.read(1024)
            except OSError:
                continue            # it exited while we were listing
            end = s.rfind(b")")     # the name may hold spaces and brackets
            f = s[end + 2:].split()
            try:
                started, ticks, rss = int(f[19]), int(f[11]) + int(f[12]), int(f[21]) * self.page
            except (ValueError, IndexError):
                continue
            if end < 0:
                continue
            pid, cpu = int(d), None
            cur[pid] = (started, ticks)
            if dt > 0:
                old = self.procs0.get(pid)     # a pid seen with another start time is a new process
                cpu = 100.0 * max(0, ticks - (old[1] if old and old[0] == started else 0)) / self.tick / dt
            rows.append((pid, cpu, rss, s[s.find(b"(") + 1:end]))
        self.procs0 = cur
        full = {}

        def detail(p):
            if p[0] not in full:
                full[p[0]] = {"pid": p[0], "cpu": p[1], "rss": p[2], "name": self.name(p[0], p[3]), "cwd": self.cwd(p[0])}
            return full[p[0]]
        return {"cpu": [detail(p) for p in sorted(rows, key=lambda p: (-(p[1] or 0), p[0]))[:TOP]],
                "mem": [detail(p) for p in sorted(rows, key=lambda p: (-p[2], p[0]))[:TOP]]}

    def name(self, pid, comm):
        """The program a process runs: the file it was started as, without its arguments."""
        arg0 = read(os.path.join(self.proc, str(pid), "cmdline"), 256).split("\0")[0]
        if not arg0:
            return "[%s]" % comm.decode("utf-8", "replace")     # a kernel thread
        if arg0.startswith("/"):
            return os.path.basename(arg0) or arg0
        return arg0.split(" ")[0].rstrip(":") or arg0           # "postgres: checkpointer" is a title, not a path

    def cwd(self, pid):
        try:
            return os.readlink(os.path.join(self.proc, str(pid), "cwd"))
        except OSError:
            return None             # another user's process

    def find_cards(self):
        cards, base = [], os.path.join(self.sys, "class/drm")
        try:
            names = sorted(os.listdir(base))
        except OSError:
            return cards
        for n in names:
            if not (n.startswith("card") and n[4:].isdigit()):
                continue            # card0-DP-1 is a connector
            card = os.path.join(base, n)
            kind = VENDOR.get(read(os.path.join(card, "device/vendor"), 16).strip().lower())
            if not kind or (kind == "nvidia" and self.smi):
                continue
            idle = []
            if kind == "intel":
                idle = next((x for x in (sorted(glob.glob(os.path.join(card, p))) for p in IDLE_MS) if x), [])
            temp = sorted(glob.glob(os.path.join(card, "device/hwmon/hwmon*/temp1_input")))
            cards.append({"kind": kind, "dev": os.path.join(card, "device"), "idle": idle, "idle0": None,
                          "temp": temp[0] if temp else None})
        return cards

    def gpus(self, now, dt):
        out = []
        for c in self.cards:
            util = num(os.path.join(c["dev"], "gpu_busy_percent"))
            if c["idle"]:
                cur = [num(p) for p in c["idle"]]
                old, c["idle0"] = c["idle0"], cur
                util = None
                if dt > 0 and old and None not in old + cur and all(b >= a for a, b in zip(old, cur)):
                    # Busy while any of its engines is: the least idle one decides.
                    util = max(0.0, min(100.0, 100.0 - min(b - a for a, b in zip(old, cur)) / (dt * 10.0)))
            temp = num(c["temp"]) if c["temp"] else None
            out.append({"kind": c["kind"], "name": "", "util": util,
                        "mem_used": num(os.path.join(c["dev"], "mem_info_vram_used")),
                        "mem_total": num(os.path.join(c["dev"], "mem_info_vram_total")),
                        "temp": temp // 1000 if temp is not None else None})
        return out + self.nvidia(now)

    def nvidia(self, now):
        if not self.smi:
            return []
        run = self.nv_run
        if run is not None:
            if run.poll() is None:
                if now - self.nv_at > NVIDIA_MAX_S:
                    run.kill()
            else:
                text = run.stdout.read(1 << 16).decode("utf-8", "replace")
                run.stdout.close()
                self.nv, self.nv_run = parse_nvidia(text) if run.returncode == 0 else [], None
        if self.nv_run is None and (self.nv_at is None or now - self.nv_at >= NVIDIA_S):
            try:
                self.nv_run = subprocess.Popen((self.smi,) + NVIDIA_QUERY, stdin=subprocess.DEVNULL,
                                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                self.nv_at = now
            except OSError:
                self.smi, self.nv = "", []
        return self.nv


def main(argv):
    try:
        secs = float(argv[1]) if len(argv) > 1 else 1.0
    except ValueError:
        secs = -1
    if len(argv) > 2 or secs < 0:
        print("usage: team-sys.py [<repo> [seconds]]", file=sys.stderr)
        return 2
    s = Sampler(argv[0] if argv else None)
    if s.sample() is None:
        print("team-sys.py: no /proc on this host", file=sys.stderr)
        return 1
    time.sleep(secs)
    json.dump(s.sample(), sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
