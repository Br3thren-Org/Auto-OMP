"""Tests for team-sys.py: host statistics read from a fake /proc and /sys tree."""
import importlib.util
import os
import shutil
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location("team_sys", os.path.join(ROOT, "team-sys.py"))
ts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ts)

TICK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
MIB = 1 << 20


class Host:
    """A fake root directory with the /proc and /sys files the sampler reads, and a clock."""

    def __init__(self, case):
        self.dir, self.case = tempfile.mkdtemp(prefix="ts"), case
        case.addCleanup(shutil.rmtree, self.dir, True)
        self.now = 100.0
        self.cpu((0, 0))
        self.mem(1000, 500)
        self.put("proc/loadavg", "1.50 2.30 3.00 4/829 123\n")
        self.net(lo=(0, 0))

    def path(self, rel):
        return os.path.join(self.dir, rel)

    def put(self, rel, text):
        os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
        with open(self.path(rel), "w") as f:
            f.write(text)

    def cpu(self, *cores):
        """Each core is (busy ticks, idle ticks) since boot."""
        row = "%s %d 0 0 %d 0 0 0 0 0 0"
        lines = [row % ("cpu ", sum(b for b, _ in cores), sum(i for _, i in cores))]
        lines += [row % ("cpu%d" % n, b, i) for n, (b, i) in enumerate(cores)]
        self.put("proc/stat", "\n".join(lines) + "\nintr 1 2 3\nctxt 9\n")

    def mem(self, total, avail, swap_total=0, swap_free=0):
        self.put("proc/meminfo", "MemTotal: %d kB\nMemFree: 1 kB\nMemAvailable: %d kB\nSwapTotal: %d kB\n"
                                 "SwapFree: %d kB\n" % (total, avail, swap_total, swap_free))

    def proc(self, pid, ticks, pages, cmd, cwd=None, started=1, comm=None, raw=None):
        comm = comm or os.path.basename(cmd.split(" ")[0])
        rest = ["S"] + ["0"] * 10 + [str(int(ticks)), "0"] + ["0"] * 6 + [str(started), "0", str(pages)] + ["0"] * 20
        self.put("proc/%d/stat" % pid, "%d (%s) %s\n" % (pid, comm, " ".join(rest)))
        self.put("proc/%d/cmdline" % pid, raw if raw is not None else cmd.replace(" ", "\0") + "\0" if cmd else "")
        link = self.path("proc/%d/cwd" % pid)
        if os.path.islink(link):
            os.unlink(link)
        if cwd:
            os.symlink(cwd, link)

    def net(self, **ifaces):
        """Each interface is (bytes received, bytes sent) since boot."""
        lines = ["Inter-|   Receive    |  Transmit", " face |bytes packets |bytes packets"]
        lines += ["%6s: %d 5 0 0 0 0 0 0 %d 7 0 0 0 0 0 0" % (n, rx, tx) for n, (rx, tx) in ifaces.items()]
        self.put("proc/net/dev", "\n".join(lines) + "\n")

    def nic(self, name):
        self.put("sys/class/net/%s/device/vendor" % name, "0x8086\n")

    def sampler(self, **kw):
        kw.setdefault("nvidia_smi", "")
        s = ts.Sampler(root=self.dir, clock=lambda: self.now, **kw)
        self.case.addCleanup(s.close)
        return s

    def after(self, s, secs=2.0):
        self.now += secs
        return s.sample()


class CpuAndMemory(unittest.TestCase):
    def test_cpu_is_the_busy_share_since_the_last_sample(self):
        h = Host(self)
        h.cpu((100, 900), (0, 1000))
        s = h.sampler()
        self.assertIsNone(s.sample()["cpu"]["pct"])
        h.cpu((150, 950), (0, 1100))
        cpu = h.after(s)["cpu"]
        self.assertAlmostEqual(cpu["pct"], 25.0)
        self.assertEqual([round(c) for c in cpu["cores"]], [50, 0])
        self.assertEqual(cpu["load"], [1.5, 2.3, 3.0])

    def test_time_waiting_for_io_is_not_busy(self):
        h = Host(self)
        s = h.sampler()
        s.sample()
        h.put("proc/stat", "cpu  0 0 0 50 50 0 0 0 0 0\ncpu0 0 0 0 50 50 0 0 0 0 0\n")
        self.assertEqual(h.after(s)["cpu"]["pct"], 0.0)

    def test_amd_reports_the_package_and_each_chiplet(self):
        h = Host(self)
        chip = "sys/class/hwmon/hwmon4/"
        h.put(chip + "name", "k10temp\n")
        for n, label, milli in ((1, "Tctl", 45875), (3, "Tccd1", 37500), (4, "Tccd2", 34000)):
            h.put(chip + "temp%d_label" % n, label + "\n")
            h.put(chip + "temp%d_input" % n, "%d\n" % milli)
        h.put("sys/class/hwmon/hwmon0/name", "nvme\n")
        h.put("sys/class/hwmon/hwmon0/temp1_label", "Composite\n")
        h.put("sys/class/hwmon/hwmon0/temp1_input", "99000\n")
        cpu = h.sampler().sample()["cpu"]
        self.assertEqual((cpu["temp"], cpu["parts"], cpu["part"]), (45.875, [37.5, 34.0], "ccd"))
        h.put(chip + "temp2_label", "Tdie\n")       # where the chip has both, Tctl carries an offset
        h.put(chip + "temp2_input", "40000\n")
        self.assertEqual(h.sampler().sample()["cpu"]["temp"], 40.0)

    def test_intel_reports_the_package_and_each_core_in_order(self):
        h = Host(self)
        chip = "sys/class/hwmon/hwmon1/"
        h.put(chip + "name", "coretemp\n")
        for n, label, milli in ((1, "Package id 0", 62000), (12, "Core 10", 61000), (3, "Core 2", 55000), (2, "Core 0", 48000)):
            h.put(chip + "temp%d_label" % n, label + "\n")
            h.put(chip + "temp%d_input" % n, "%d\n" % milli)
        cpu = h.sampler().sample()["cpu"]
        self.assertEqual((cpu["temp"], cpu["parts"], cpu["part"]), (62.0, [48.0, 55.0, 61.0], "core"))

    def test_a_host_without_a_cpu_sensor_has_no_temperature(self):
        cpu = Host(self).sampler().sample()["cpu"]
        self.assertEqual((cpu["temp"], cpu["parts"], cpu["part"]), (None, [], ""))

    def threads(self, h, cores, package=lambda cpu: 0):
        """Four logical CPUs whose core ids are `cores`, then the second sample's CPU figures."""
        for cpu, core in enumerate(cores):
            h.put("sys/devices/system/cpu/cpu%d/topology/core_id" % cpu, "%d\n" % core)
            h.put("sys/devices/system/cpu/cpu%d/topology/physical_package_id" % cpu, "%d\n" % package(cpu))
        h.cpu(*[(0, 0)] * len(cores))
        s = h.sampler()
        self.assertEqual(s.sample()["cpu"]["thread_temps"], [])
        h.cpu(*[(1, 1)] * len(cores))
        return h.after(s)["cpu"]

    def coretemp(self, h):
        chip = "sys/class/hwmon/hwmon1/"
        h.put(chip + "name", "coretemp\n")
        for n, label, milli in ((1, "Package id 0", 62000), (2, "Core 0", 48000), (3, "Core 4", 61000)):
            h.put(chip + "temp%d_label" % n, label + "\n")
            h.put(chip + "temp%d_input" % n, "%d\n" % milli)

    def test_intel_gives_each_thread_the_temperature_of_its_core(self):
        h = Host(self)
        self.coretemp(h)
        self.assertEqual(self.threads(h, (0, 4, 0, 4))["thread_temps"], [48.0, 61.0, 48.0, 61.0])
        h = Host(self)
        self.coretemp(h)
        self.assertEqual(self.threads(h, (0, 4, 0, 9))["thread_temps"], [48.0, 61.0, 48.0, None])   # core 9 has no sensor

    def test_threads_have_no_temperature_without_a_sensor_for_each_core(self):
        h = Host(self)       # AMD: a sensor for each chiplet, none for a core
        h.put("sys/class/hwmon/hwmon4/name", "k10temp\n")
        for n, label in ((1, "Tctl"), (3, "Tccd1")):
            h.put("sys/class/hwmon/hwmon4/temp%d_label" % n, label + "\n")
            h.put("sys/class/hwmon/hwmon4/temp%d_input" % n, "40000\n")
        self.assertEqual(self.threads(h, (0, 1, 0, 1))["thread_temps"], [])
        h = Host(self)       # two packages: the first chip's cores cannot be told from the second's
        self.coretemp(h)
        self.assertEqual(self.threads(h, (0, 4, 0, 4), package=lambda cpu: cpu % 2)["thread_temps"], [])
        h = Host(self)       # no topology to map with
        self.coretemp(h)
        h.cpu((0, 0), (0, 0))
        s = h.sampler()
        s.sample()
        h.cpu((1, 1), (1, 1))
        self.assertEqual(h.after(s)["cpu"]["thread_temps"], [])

    def test_memory_used_is_total_minus_available(self):
        h = Host(self)
        h.mem(8_000_000, 6_000_000, 1_000_000, 750_000)
        mem = h.sampler().sample()["mem"]
        self.assertEqual((mem["total"], mem["used"], mem["avail"]), (8_000_000 * 1024, 2_000_000 * 1024, 6_000_000 * 1024))
        self.assertEqual((mem["swap_total"], mem["swap_used"]), (1_000_000 * 1024, 250_000 * 1024))

    def test_a_host_without_proc_gives_nothing(self):
        d = tempfile.mkdtemp(prefix="ts")
        self.addCleanup(shutil.rmtree, d, True)
        self.assertIsNone(ts.Sampler(root=d, nvidia_smi="").sample())


class Processes(unittest.TestCase):
    def test_processes_rank_by_cpu_and_by_memory(self):
        h = Host(self)
        h.proc(10, 0, 100, "/usr/bin/node build.js", cwd="/r/app-plat_a/sites")
        h.proc(11, 0, 5000, "postgres")
        h.proc(12, 0, 10, "sleep 60")
        s = h.sampler()
        self.assertIsNone(s.sample()["procs"]["cpu"][0]["cpu"])
        h.proc(10, 3 * TICK, 100, "/usr/bin/node build.js", cwd="/r/app-plat_a/sites")   # 3 s of CPU in 2 s
        h.proc(11, TICK // 5, 5000, "postgres")
        got = h.after(s)["procs"]
        top = got["cpu"][0]
        self.assertEqual((top["pid"], top["rss"], top["name"], top["cwd"]), (10, 100 * PAGE, "node", "/r/app-plat_a/sites"))
        self.assertAlmostEqual(top["cpu"], 150.0)
        self.assertEqual([p["pid"] for p in got["cpu"]], [10, 11, 12])
        self.assertAlmostEqual(got["cpu"][1]["cpu"], 10.0)
        self.assertEqual([p["pid"] for p in got["mem"]], [11, 10, 12])
        self.assertIsNone(got["mem"][0]["cwd"])

    def test_only_the_top_few_are_kept(self):
        h = Host(self)
        for pid in range(1, 41):
            h.proc(pid, 0, pid, "p%d" % pid)
        got = h.sampler().sample()["procs"]
        self.assertEqual(len(got["mem"]), ts.TOP)
        self.assertEqual(got["mem"][0]["pid"], 40)

    def test_a_kernel_thread_and_an_odd_name_are_parsed(self):
        h = Host(self)
        h.proc(2, 0, 0, "", comm="kworker/0:1-events")
        h.proc(3, 0, 7, "", comm="tmux: server (1) x")
        got = {p["pid"]: p for p in h.sampler().sample()["procs"]["mem"]}
        self.assertEqual(got[2]["name"], "[kworker/0:1-events]")
        self.assertEqual((got[3]["name"], got[3]["rss"]), ("[tmux: server (1) x]", 7 * PAGE))

    def test_a_process_is_named_by_its_program_not_its_arguments(self):
        h = Host(self)
        h.proc(1, 0, 1, "/usr/lib/systemd/systemd --user")
        h.proc(2, 0, 1, "omp --goal x")
        h.proc(3, 0, 1, "x", raw="postgres: checkpointer \0")              # a title the program wrote itself
        h.proc(4, 0, 1, "x", raw="/opt/My App/bin/app\0--flag=/a/b\0")
        h.proc(5, 0, 1, "x", raw="node\0/work/site/node_modules/.bin/astro\0build\0")
        got = {p["pid"]: p["name"] for p in h.sampler().sample()["procs"]["mem"]}
        self.assertEqual(got, {1: "systemd", 2: "omp", 3: "postgres", 4: "app", 5: "node"})

    def test_a_new_process_counts_only_its_own_time(self):
        h = Host(self)
        h.proc(10, 5000, 1, "old")
        s = h.sampler()
        s.sample()
        h.proc(10, TICK, 1, "new", started=2)   # the pid was reused by a process that ran 1 s
        h.proc(11, 2 * TICK, 1, "fresh", started=3)
        got = {p["pid"]: p["cpu"] for p in h.after(s)["procs"]["cpu"]}
        self.assertAlmostEqual(got[10], 50.0)
        self.assertAlmostEqual(got[11], 100.0)

    def test_a_process_that_exits_during_the_scan_is_skipped(self):
        h = Host(self)
        h.proc(10, 0, 1, "stays")
        os.makedirs(h.path("proc/11"))   # listed, but its stat file is already gone
        h.put("proc/12/stat", "12 (torn")
        self.assertEqual([p["pid"] for p in h.sampler().sample()["procs"]["mem"]], [10])


class DiskAndNetwork(unittest.TestCase):
    def test_network_counts_physical_interfaces_only(self):
        h = Host(self)
        h.nic("eth0")
        h.net(lo=(10, 10), eth0=(1000, 2000), veth1=(5, 5), docker0=(5, 5))
        s = h.sampler()
        self.assertIsNone(s.sample()["net"])
        h.net(lo=(10 ** 9, 10 ** 9), eth0=(2_001_000, 502_000), veth1=(10 ** 9, 10 ** 9), docker0=(10 ** 9, 10 ** 9))
        self.assertEqual(h.after(s)["net"], {"rx": 1_000_000.0, "tx": 250_000.0})

    def test_without_a_physical_interface_everything_but_loopback_counts(self):
        h = Host(self)
        h.net(lo=(0, 0), eth0=(0, 0), eth1=(0, 0))
        s = h.sampler()
        s.sample()
        h.net(lo=(999, 999), eth0=(200, 0), eth1=(200, 100))
        self.assertEqual(h.after(s)["net"], {"rx": 200.0, "tx": 50.0})

    def test_disk_is_the_filesystem_holding_the_repo(self):
        h = Host(self)
        self.assertIsNone(h.sampler().sample()["disk"])
        disk = h.sampler(repo=h.dir).sample()["disk"]
        v = os.statvfs(h.dir)
        self.assertEqual(disk["total"], v.f_blocks * v.f_frsize)
        self.assertTrue(0 <= disk["used"] <= disk["total"])
        self.assertTrue(os.path.ismount(disk["path"]))
        self.assertEqual(os.stat(disk["path"]).st_dev, os.stat(h.dir).st_dev)
        self.assertIsNone(h.sampler(repo=h.path("gone")).sample()["disk"])


class Gpus(unittest.TestCase):
    def test_amd_reads_use_memory_and_temperature(self):
        h = Host(self)
        dev = "sys/class/drm/card0/device/"
        h.put(dev + "vendor", "0x1002\n")
        h.put(dev + "gpu_busy_percent", "37\n")
        h.put(dev + "mem_info_vram_used", "%d\n" % (4 * 1024 * MIB))
        h.put(dev + "mem_info_vram_total", "%d\n" % (16 * 1024 * MIB))
        h.put(dev + "hwmon/hwmon2/temp1_input", "46000\n")
        h.put("sys/class/drm/card0-DP-1/status", "connected\n")   # a connector, not a card
        self.assertEqual(h.sampler().sample()["gpus"], [
            {"kind": "amd", "name": "", "util": 37, "mem_used": 4 * 1024 * MIB, "mem_total": 16 * 1024 * MIB, "temp": 46}])

    def test_intel_use_is_the_time_not_idle(self):
        for rel in ("gt/gt0/rc6_residency_ms", "power/rc6_residency_ms", "device/tile0/gt0/gtidle/idle_residency_ms"):
            h = Host(self)
            h.put("sys/class/drm/card1/device/vendor", "0x8086\n")
            h.put("sys/class/drm/card1/" + rel, "1000\n")
            s = h.sampler()
            first = s.sample()["gpus"]
            self.assertEqual([(g["kind"], g["util"], g["mem_total"]) for g in first], [("intel", None, None)], rel)
            h.put("sys/class/drm/card1/" + rel, "2500\n")   # idle for 1.5 of the 2 seconds
            self.assertAlmostEqual(h.after(s)["gpus"][0]["util"], 25.0, msg=rel)
            h.put("sys/class/drm/card1/" + rel, "100\n")    # the counter wrapped
            self.assertIsNone(h.after(s)["gpus"][0]["util"], rel)

    def smi(self, h, out):
        path = h.path("nvidia-smi")
        with open(path, "w") as f:
            f.write("#!/bin/sh\ncat <<'EOF'\n%sEOF\n" % out)
        os.chmod(path, 0o755)
        return path

    def wait_gpus(self, h, s):
        for _ in range(100):
            g = h.after(s)["gpus"]
            if g:
                return g
            time.sleep(0.05)
        self.fail("nvidia-smi never reported")

    def test_nvidia_is_read_from_nvidia_smi_without_blocking(self):
        h = Host(self)
        h.put("sys/class/drm/card0/device/vendor", "0x10de\n")   # the same card: not listed twice
        s = h.sampler(nvidia_smi=self.smi(h, "NVIDIA GeForce RTX 4090, 63, 8123, 24564, 71\nTesla T4, [N/A], 100, 15360, [N/A]\n"))
        self.assertEqual(s.sample()["gpus"], [])   # asked, not waited for
        self.assertEqual(self.wait_gpus(h, s), [
            {"kind": "nvidia", "name": "GeForce RTX 4090", "util": 63, "mem_used": 8123 * MIB, "mem_total": 24564 * MIB, "temp": 71},
            {"kind": "nvidia", "name": "Tesla T4", "util": None, "mem_used": 100 * MIB, "mem_total": 15360 * MIB, "temp": None}])

    def test_a_failing_nvidia_smi_shows_no_card(self):
        h = Host(self)
        path = h.path("nvidia-smi")
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho 'NVIDIA-SMI has failed because it could not communicate with the driver'\nexit 9\n")
        os.chmod(path, 0o755)
        s = h.sampler(nvidia_smi=path)
        for _ in range(20):
            self.assertEqual(h.after(s)["gpus"], [])
            time.sleep(0.02)

    def test_an_nvidia_card_without_nvidia_smi_is_still_listed(self):
        h = Host(self)
        h.put("sys/class/drm/card0/device/vendor", "0x10de\n")
        self.assertEqual(h.sampler().sample()["gpus"], [
            {"kind": "nvidia", "name": "", "util": None, "mem_used": None, "mem_total": None, "temp": None}])


if __name__ == "__main__":
    unittest.main()
