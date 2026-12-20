"""CPU and GPU sensors on Windows through LibreHardwareMonitorLib (bundled, MPL-2.0).

The library is loaded into this Python process with pythonnet (.NET Framework 4.7.2+,
which ships with Windows 10/11). Nothing else has to run in the background.

- GPU load, temperatures, clocks, power, VRAM and fan work as a normal user (AMD: ADL).
- CPU temperatures and package power need admin rights plus the PawnIO driver
  (the installer installs PawnIO and makes the app start elevated without a prompt).

Sensors are looked up once, then only Update() + .Value are read each second.
"""
import re
from pathlib import Path

GPU_TYPES = ("GpuAmd", "GpuNvidia", "GpuIntel")

# (key, sensor type, candidate names in order of preference)
GPU_SENSORS = [
    ("util", "Load", ["GPU Core", "D3D 3D"]),
    ("mem_util", "Load", ["GPU Memory Controller"]),
    ("temp", "Temperature", ["GPU Core"]),
    ("hotspot", "Temperature", ["GPU Hot Spot"]),
    ("mem_temp", "Temperature", ["GPU Memory", "GPU Memory Junction"]),
    ("clock_core", "Clock", ["GPU Core", "GPU Shader"]),
    ("clock_mem", "Clock", ["GPU Memory"]),
    ("power_w", "Power", ["GPU Package", "GPU PPT", "GPU Board Power", "GPU Power", "GPU Core"]),
    ("vram_used_mb", "SmallData", ["GPU Memory Used", "D3D Dedicated Memory Used"]),
    ("vram_total_mb", "SmallData", ["GPU Memory Total", "D3D Dedicated Memory Total"]),
    ("fan", "Control", ["GPU Fan"]),
    ("fan_rpm", "Fan", ["GPU Fan"]),
]
CPU_SENSORS = [
    ("temp", "Temperature", ["Core (Tctl/Tdie)", "Core (Tctl)", "Core (Tdie)", "CPU Package",
                             "Core Max", "Package"]),
    ("power_w", "Power", ["Package", "CPU Package"]),
]
# LHM sensor name -> the short label the page shows for "CPU temperature"
CPU_TEMP_LABELS = {"Core (Tctl/Tdie)": "Tctl", "Core (Tctl)": "Tctl", "Core (Tdie)": "Tdie",
                   "CPU Package": "Package", "Package": "Package", "Core Max": "Core max"}
CCD_RE = re.compile(r"^CCD ?(\d+) \(Tdie\)$")
CORE_CLOCK_RE = re.compile(r"^(?:Core|CPU Core) #(\d+)$")


class Lhm:
    def __init__(self, lhm_dir: Path):
        self.error = None
        self.cpu = self.gpu = None
        self.cpu_name = None
        self.cpu_temp_label = "Tctl"
        self.gpu_static = {}
        self._gpu_map = {}
        self._cpu_map = {}
        self._ccds = []          # [(label, sensor)]
        self._core_clocks = []   # sensors, in core order
        try:
            self._open(Path(lhm_dir))
        except Exception as e:   # keep the dashboard running on psutil data alone
            self.error = f"{type(e).__name__}: {e}"

    # ------------------------------------------------------------ setup
    def _open(self, lhm_dir):
        dll = lhm_dir / "LibreHardwareMonitorLib.dll"
        if not dll.is_file():
            raise FileNotFoundError(dll)
        from pythonnet import load
        try:
            load("netfx")
        except RuntimeError:
            pass   # already loaded (e.g. by the window)
        import clr
        from System import AppDomain, ResolveEventHandler
        from System.Reflection import Assembly, AssemblyName

        # python.exe has no app.config binding redirects, so resolve the library's
        # dependencies (System.Memory etc.) from its own folder whatever version is asked for.
        def resolve(_sender, args):
            p = lhm_dir / (AssemblyName(args.Name).Name + ".dll")
            return Assembly.LoadFrom(str(p)) if p.is_file() else None
        self._resolver = ResolveEventHandler(resolve)   # keep a reference alive
        AppDomain.CurrentDomain.AssemblyResolve += self._resolver

        clr.AddReference(str(dll))
        from LibreHardwareMonitor.Hardware import Computer
        c = Computer()
        c.IsCpuEnabled = True
        c.IsGpuEnabled = True
        c.Open()
        self.computer = c

        gpus = []
        for hw in c.Hardware:
            hw.Update()
            t = str(hw.HardwareType)
            if t == "Cpu" and self.cpu is None:
                self.cpu = hw
            elif t in GPU_TYPES:
                gpus.append(hw)
        if self.cpu:
            self.cpu_name = str(self.cpu.Name)
            self._cpu_map = self._pick(self.cpu, CPU_SENSORS)
            if "temp" in self._cpu_map:
                self.cpu_temp_label = CPU_TEMP_LABELS.get(str(self._cpu_map["temp"].Name), "Tctl")
            clocks = []
            for s in self.cpu.Sensors:
                st, name = str(s.SensorType), str(s.Name)
                if st == "Temperature" and (m := CCD_RE.match(name)):
                    self._ccds.append((f"Tccd{m[1]}", s))
                elif st == "Clock" and (m := CORE_CLOCK_RE.match(name)):
                    clocks.append((int(m[1]), s))
            self._core_clocks = [s for _, s in sorted(clocks, key=lambda x: x[0])]
        if gpus:
            self.gpu = max(gpus, key=self._gpu_rank)   # the discrete card, not the iGPU
            self._gpu_map = self._pick(self.gpu, GPU_SENSORS)
            tot = self._val(self._gpu_map.get("vram_total_mb"))
            self.gpu_static = {
                "name": str(self.gpu.Name),
                "vendor": str(self.gpu.HardwareType).replace("Gpu", "").lower(),   # amd, nvidia, intel
                "integrated": self._is_igpu(self.gpu),
                "vram_total_gb": round(tot / 1024, 2) if tot else None,
                "has_hotspot": "hotspot" in self._gpu_map,
                "has_throttle": False,   # LHM doesn't report throttle reasons
            }

    @staticmethod
    def _pick(hw, table):
        by = {}
        for s in hw.Sensors:
            by.setdefault((str(s.SensorType), str(s.Name)), s)
        out = {}
        for key, stype, names in table:
            for n in names:
                if (stype, n) in by:
                    out[key] = by[(stype, n)]
                    break
        return out

    def _gpu_rank(self, hw):
        """Prefer AMD/NVIDIA over Intel, then the most dedicated VRAM."""
        vram = 0.0
        for s in hw.Sensors:
            if str(s.SensorType) == "SmallData" and str(s.Name) in ("GPU Memory Total",
                                                                    "D3D Dedicated Memory Total"):
                vram = max(vram, self._val(s) or 0)
        return (str(hw.HardwareType) != "GpuIntel", not self._is_igpu(hw), vram)

    @staticmethod
    def _is_igpu(hw):
        """Graphics built into the CPU (Intel UHD/Iris, Ryzen's Radeon Graphics)."""
        name = str(hw.Name)
        if str(hw.HardwareType) == "GpuIntel":
            return not re.search(r"Arc\(TM\) [A-Z]\d", name)   # Arc A770, B580...: cards
        return name.endswith("(TM) Graphics") or name == "AMD Radeon Graphics"

    @staticmethod
    def _val(sensor):
        if sensor is None:
            return None
        v = sensor.Value
        return None if v is None else float(v)

    # ------------------------------------------------------------ per second
    def read_cpu(self):
        """{'temp', 'temps': {'Tctl', 'Tccd1'..}, 'power_w', 'core_clocks': [MHz per core]}"""
        if not self.cpu:
            return {}
        try:
            self.cpu.Update()
        except Exception:
            return {}
        def v(sensor):   # 0 means "no reading" (no driver / no admin), never a real value here
            x = self._val(sensor)
            return x if x else None
        temp = v(self._cpu_map.get("temp"))
        temps = {self.cpu_temp_label: round(temp, 1)} if temp is not None else {}
        for label, s in self._ccds:
            t = v(s)
            if t is not None:
                temps[label] = round(t, 1)
        p = v(self._cpu_map.get("power_w"))
        return {
            "temp": round(temp, 1) if temp is not None else None,
            "temps": temps,
            "power_w": round(p, 1) if p is not None else None,
            "core_clocks": [round(c) for c in (v(s) for s in self._core_clocks) if c],
        }

    def read_gpu(self):
        if not self.gpu:
            return {}
        try:
            self.gpu.Update()
        except Exception:
            return {}
        r = {k: self._val(s) for k, s in self._gpu_map.items()}

        def rnd(x, d=0):
            return None if x is None else (round(x) if d == 0 else round(x, d))
        used = r.get("vram_used_mb")
        return {
            "util": rnd(r.get("util")),
            "mem_util": rnd(r.get("mem_util")),
            "temp": rnd(r.get("temp")),
            "hotspot": rnd(r.get("hotspot")),
            "mem_temp": rnd(r.get("mem_temp")),
            "vram_used_gb": round(used / 1024, 2) if used is not None else None,
            "clock_core": rnd(r.get("clock_core")),
            "clock_mem": rnd(r.get("clock_mem")),
            "power_w": rnd(r.get("power_w"), 1),
            "power_limit_w": None,   # not exposed for AMD cards
            "fan": rnd(r.get("fan")),
            "fan_rpm": rnd(r.get("fan_rpm")),
            "pstate": None,          # NVIDIA-on-Linux only
            "throttle": None,        # not reported (has_throttle false); AMD hot spot shown instead
        }

    def close(self):
        try:
            self.computer.Close()
        except Exception:
            pass
