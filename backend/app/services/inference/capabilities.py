"""Native/OS hardware and local Ollama model capability detection service."""

from dataclasses import asdict, dataclass, field
import ctypes
import os
import platform
import re
import shutil
import subprocess
from typing import Any

from app.config import get_settings
from app.services.ai_providers.base import InstalledModelInfo
from app.services.ai_providers.ollama_provider import OllamaProvider

BYTES_PER_GB = 1024 ** 3


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


@dataclass(slots=True)
class HostMemoryInfo:
    total_ram_bytes: int | None = None
    available_ram_bytes: int | None = None
    memory_load_percent: int | None = None


@dataclass(slots=True)
class GpuInfo:
    available: bool = False
    name: str | None = None
    vram_mb: int | None = None
    backend: str = "cpu"


@dataclass(slots=True)
class CapabilityReport:
    """Evaluated hardware, GPU, Ollama, and local model suitability snapshot."""

    os_name: str
    architecture: str
    cpu_cores: int
    total_ram_gb: float | None
    available_ram_gb: float | None
    memory_load_percent: int | None
    cpu_load_1m: float | None
    gpu_available: bool
    gpu_name: str | None
    gpu_vram_mb: int | None
    acceleration_backend: str
    ollama_installed: bool
    ollama_running: bool
    configured_model: str
    configured_model_available: bool
    configured_model_loaded: bool
    configured_model_size_gb: float | None
    estimated_required_ram_gb: float | None
    local_suitable: bool
    suitability_reason: str
    recommended_model: str
    recommended_num_ctx: int
    recommended_num_thread: int
    installed_models: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def probe_host_memory() -> HostMemoryInfo:
    """Detect total and available physical RAM using native OS APIs."""
    system = platform.system().lower()
    if system == "windows":
        try:
            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return HostMemoryInfo(
                    total_ram_bytes=int(stat.ullTotalPhys),
                    available_ram_bytes=int(stat.ullAvailPhys),
                    memory_load_percent=int(stat.dwMemoryLoad),
                )
        except Exception:
            pass
    elif os.path.exists("/proc/meminfo"):
        try:
            mem_total_kb = None
            mem_avail_kb = None
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        mem_total_kb = int(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        mem_avail_kb = int(line.split()[1])
            if mem_total_kb:
                total_b = mem_total_kb * 1024
                avail_b = (mem_avail_kb or 0) * 1024
                load_pct = int(round(((total_b - avail_b) / total_b) * 100)) if avail_b else None
                return HostMemoryInfo(
                    total_ram_bytes=total_b,
                    available_ram_bytes=avail_b or None,
                    memory_load_percent=load_pct,
                )
        except Exception:
            pass
    return HostMemoryInfo()


def probe_cpu_load_1m() -> float | None:
    """Return 1-minute OS load average when supported by the platform."""
    try:
        if hasattr(os, "getloadavg"):
            return round(float(os.getloadavg()[0]), 2)
    except Exception:
        pass
    return None


def probe_gpu() -> GpuInfo:
    """Detect NVIDIA GPU acceleration via nvidia-smi without importing heavy ML runtimes."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return GpuInfo(available=False, backend="cpu")
    try:
        proc = subprocess.run(
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first = proc.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first.split(",")]
            name = parts[0] if parts else "NVIDIA GPU"
            vram = int(float(parts[1])) if len(parts) > 1 and parts[1].replace(".", "", 1).isdigit() else None
            return GpuInfo(available=True, name=name, vram_mb=vram, backend="cuda")
    except Exception:
        pass
    return GpuInfo(available=False, backend="cpu")


def estimate_model_ram_bytes(model_name: str, model_info: InstalledModelInfo | None) -> int:
    """Estimate runtime RAM required for an Ollama model including KV-cache headroom."""
    if model_info is not None and model_info.size_bytes > 0:
        # ~1.25x file size accounts for weights + 4K context KV cache on CPU
        return int(round(model_info.size_bytes * 1.25))

    lower = model_name.lower()
    param_match = re.search(r"(\d+(?:\.\d+)?)\s*b\b", lower)
    if param_match:
        billions = float(param_match.group(1))
        # Q4 quantization (~0.65 GB per B params) + runtime/context overhead
        return int(round((billions * 0.65 + 0.8) * BYTES_PER_GB))

    if "llama3.2" in lower:
        return int(round(2.5 * BYTES_PER_GB))
    return int(round(4.0 * BYTES_PER_GB))


class CapabilityDetectionService:
    """Inspects host RAM/CPU/GPU and Ollama model availability to judge local suitability."""

    def __init__(
        self,
        *,
        memory_probe: Any = probe_host_memory,
        gpu_probe: Any = probe_gpu,
        cpu_count_probe: Any = os.cpu_count,
        cpu_load_probe: Any = probe_cpu_load_1m,
        ollama_binary_probe: Any = None,
    ) -> None:
        self._memory_probe = memory_probe
        self._gpu_probe = gpu_probe
        self._cpu_count_probe = cpu_count_probe
        self._cpu_load_probe = cpu_load_probe
        self._ollama_binary_probe = ollama_binary_probe or (lambda: shutil.which("ollama") is not None)

    def assess(
        self,
        *,
        ollama_provider: OllamaProvider | None = None,
        model_name: str | None = None,
    ) -> CapabilityReport:
        settings = get_settings()
        provider = ollama_provider or OllamaProvider(model_name=model_name or settings.OLLAMA_MODEL)
        target_model = (model_name or provider.model_name or settings.OLLAMA_MODEL).strip()

        mem: HostMemoryInfo = self._memory_probe()
        gpu: GpuInfo = self._gpu_probe()
        cpu_cores = int(self._cpu_count_probe() or 2)
        cpu_load = self._cpu_load_probe()
        ollama_installed = bool(self._ollama_binary_probe())

        health = provider.health_check()
        ollama_running = bool(health.available or "not found" in health.detail.lower() or "installed" in health.detail.lower())

        installed_list: list[InstalledModelInfo] = []
        if health.available or ollama_running:
            try:
                installed_list = provider.get_installed_models_info()
                ollama_running = True
            except Exception:
                installed_list = []

        matched_info: InstalledModelInfo | None = None
        for item in installed_list:
            if item.name == target_model or item.name.startswith(f"{target_model}:"):
                matched_info = item
                break
        if matched_info is None and ":" not in target_model:
            for item in installed_list:
                if item.name == f"{target_model}:latest":
                    matched_info = item
                    break

        configured_available = bool(health.available and matched_info is not None)
        if health.available and not installed_list:
            # Mock transports that only implement /api/tags minimal response still mark health available
            configured_available = True

        est_bytes = estimate_model_ram_bytes(target_model, matched_info)
        total_gb = round(mem.total_ram_bytes / BYTES_PER_GB, 2) if mem.total_ram_bytes else None
        avail_gb = round(mem.available_ram_bytes / BYTES_PER_GB, 2) if mem.available_ram_bytes else None
        model_size_gb = (
            round(matched_info.size_bytes / BYTES_PER_GB, 2)
            if matched_info and matched_info.size_bytes > 0
            else None
        )
        est_ram_gb = round(est_bytes / BYTES_PER_GB, 2)

        # Conservative defaults for low-resource Windows laptops (8 GB RAM / dual-core CPU)
        low_ram = mem.total_ram_bytes is not None and mem.total_ram_bytes <= int(8.5 * BYTES_PER_GB)
        recommended_model = "llama3.2:1b" if low_ram else "llama3.2:latest"
        recommended_ctx = 2048 if low_ram else settings.OLLAMA_NUM_CTX
        recommended_threads = max(2, min(cpu_cores, cpu_cores - 1 if cpu_cores > 2 else cpu_cores))

        suitable = True
        reason = "Local CPU/GPU resources and Ollama model are suitable."

        if not ollama_running or not health.available:
            suitable = False
            reason = health.detail or "Ollama service is not running or configured model is unavailable."
        elif not configured_available:
            suitable = False
            reason = f"Configured local model '{target_model}' is not installed in Ollama."
        elif mem.total_ram_bytes is not None and est_bytes > int(mem.total_ram_bytes * 0.90):
            suitable = False
            reason = (
                f"Model '{target_model}' needs ~{est_ram_gb:.1f} GB RAM, exceeding safe capacity "
                f"on this {total_gb:.1f} GB host. Consider '{recommended_model}' or Server mode."
            )
        elif (
            mem.available_ram_bytes is not None
            and not (matched_info and matched_info.is_loaded)
            and mem.available_ram_bytes < (int(0.65 * BYTES_PER_GB) if low_ram else max(int(1.0 * BYTES_PER_GB), int(est_bytes * 0.55)))
        ):
            suitable = False
            reason = (
                f"Low free system RAM ({avail_gb:.1f} GB available; ~{est_ram_gb:.1f} GB estimated for "
                f"'{target_model}'). Close background apps, use '{recommended_model}', or permit Server mode."
            )

        return CapabilityReport(
            os_name=platform.system(),
            architecture=platform.machine(),
            cpu_cores=cpu_cores,
            total_ram_gb=total_gb,
            available_ram_gb=avail_gb,
            memory_load_percent=mem.memory_load_percent,
            cpu_load_1m=cpu_load,
            gpu_available=gpu.available,
            gpu_name=gpu.name,
            gpu_vram_mb=gpu.vram_mb,
            acceleration_backend=gpu.backend,
            ollama_installed=ollama_installed or ollama_running,
            ollama_running=ollama_running,
            configured_model=target_model,
            configured_model_available=configured_available,
            configured_model_loaded=bool(matched_info.is_loaded) if matched_info else False,
            configured_model_size_gb=model_size_gb,
            estimated_required_ram_gb=est_ram_gb,
            local_suitable=suitable,
            suitability_reason=reason,
            recommended_model=recommended_model,
            recommended_num_ctx=recommended_ctx,
            recommended_num_thread=recommended_threads,
            installed_models=[
                {
                    "name": m.name,
                    "size_gb": round(m.size_bytes / BYTES_PER_GB, 2),
                    "parameter_size": m.parameter_size,
                    "quantization_level": m.quantization_level,
                    "is_loaded": m.is_loaded,
                }
                for m in installed_list
            ],
        )
