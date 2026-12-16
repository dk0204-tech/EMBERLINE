"""Hardware and dependency diagnostics. Never downloads weights or starts training."""

from __future__ import annotations

import importlib.util
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

MINIMUMS = {
    "python": ">=3.10,<3.13",
    "cuda_gpu": True,
    "vram_gb": 8.0,
    "ram_gb": 16.0,
    "free_disk_gb": 15.0,
}

REQUIRED_LIBRARIES = (
    "unsloth",
    "torch",
    "transformers",
    "trl",
    "peft",
    "datasets",
    "accelerate",
    "bitsandbytes",
)


def _ram_gb() -> float | None:
    if sys.platform == "win32":
        try:
            import ctypes

            class MemoryStatus(ctypes.Structure):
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

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
            return round(status.ullTotalPhys / (1024**3), 2)
        except Exception:  # noqa: BLE001 - best effort
            return None
    try:
        import os

        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return round(pages * page_size / (1024**3), 2)
    except Exception:  # noqa: BLE001
        return None


def _gpu_info() -> list[dict[str, Any]]:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return []
    try:
        completed = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,compute_cap",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if completed.returncode != 0:
        return []
    gpus: list[dict[str, Any]] = []
    for line in completed.stdout.strip().splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            memory_mb = float(parts[1])
        except ValueError:
            memory_mb = 0.0
        gpus.append(
            {
                "name": parts[0],
                "vram_gb": round(memory_mb / 1024, 2),
                "compute_capability": parts[2],
            }
        )
    return gpus


def _cuda_available() -> bool | None:
    if importlib.util.find_spec("torch") is None:
        return None
    try:
        import torch  # type: ignore[import-not-found]

        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001 - broken install is reported as unavailable
        return False


def detect_hardware() -> dict[str, Any]:
    python_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    free_disk_gb = None
    try:
        usage = shutil.disk_usage(Path(__file__).resolve().parent)
        free_disk_gb = round(usage.free / (1024**3), 2)
    except OSError:
        pass
    libraries = {
        name: importlib.util.find_spec(name) is not None for name in REQUIRED_LIBRARIES
    }
    installed_versions: dict[str, str] = {}
    for name in REQUIRED_LIBRARIES:
        if not libraries[name]:
            continue
        try:
            from importlib import metadata

            installed_versions[name] = metadata.version(name)
        except Exception:  # noqa: BLE001
            installed_versions[name] = "unknown"
    gpus = _gpu_info()
    return {
        "platform": platform.platform(),
        "python_version": python_version,
        "ram_gb": _ram_gb(),
        "free_disk_gb": free_disk_gb,
        "gpus": gpus,
        "cuda_available": _cuda_available(),
        "libraries": libraries,
        "library_versions": installed_versions,
        "nvidia_smi": bool(shutil.which("nvidia-smi")),
    }


def evaluate_hardware(info: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    major, minor = (int(part) for part in str(info.get("python_version", "0.0")).split(".")[:2])
    if not (major == 3 and 10 <= minor <= 12):
        reasons.append("python_version_unsupported_for_training_stack")
    gpus = info.get("gpus") or []
    if not gpus:
        reasons.append("no_cuda_gpu_detected")
    else:
        best_vram = max(float(gpu.get("vram_gb") or 0) for gpu in gpus)
        if best_vram < MINIMUMS["vram_gb"]:
            reasons.append(f"vram_below_minimum_{MINIMUMS['vram_gb']}gb")
    cuda = info.get("cuda_available")
    if cuda is not True:
        reasons.append("cuda_not_available")
    ram = info.get("ram_gb")
    if ram is not None and float(ram) < MINIMUMS["ram_gb"]:
        reasons.append(f"ram_below_minimum_{MINIMUMS['ram_gb']}gb")
    disk = info.get("free_disk_gb")
    if disk is not None and float(disk) < MINIMUMS["free_disk_gb"]:
        reasons.append(f"disk_below_minimum_{MINIMUMS['free_disk_gb']}gb")
    missing_libraries = [name for name, present in (info.get("libraries") or {}).items() if not present]
    if missing_libraries:
        reasons.append("missing_training_libraries:" + ",".join(missing_libraries))
    return {
        "suitable": not reasons,
        "reasons": reasons,
        "minimums": MINIMUMS,
        "note": (
            "This diagnostic never downloads model weights. A GPU host with a supported "
            "Python version, CUDA, at least 8 GB VRAM, 16 GB RAM and 15 GB free disk is "
            "required for a 4B QLoRA run."
        ),
    }


def hardware_report() -> dict[str, Any]:
    info = detect_hardware()
    return {"hardware": info, "verdict": evaluate_hardware(info)}


if __name__ == "__main__":
    print(json.dumps(hardware_report(), indent=2))
