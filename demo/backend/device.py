import os
import shutil
import subprocess
from pathlib import Path

CPU = {"name": "cpu", "llm": "llama3.2:3b", "embedder": "BAAI/bge-small-en-v1.5", "dim": 384,
       "num_predict": 180, "num_thread": 12}
# Sized for 6 GB VRAM: 2.5 GB LLM + 0.64 GB embedder + KV cache.
GPU = {"name": "gpu", "llm": "qwen3:4b-instruct-2507-q4_K_M", "embedder": "qwen3-embedding:0.6b", "dim": 1024,
       "num_predict": 400, "num_thread": None}


def has_gpu():
    """True when nvidia-smi lists at least one GPU."""
    # shortcut: NVIDIA only; set AKITA_DEVICE=gpu for other GPUs.
    if not shutil.which("nvidia-smi"):
        return False
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and "GPU" in r.stdout


def pick(env=os.environ, gpu=has_gpu):
    """AKITA_DEVICE (cpu|gpu) wins, else GPU if present."""
    forced = env.get("AKITA_DEVICE", "").strip().lower()
    if forced not in ("", "cpu", "gpu"):
        raise ValueError(f"AKITA_DEVICE must be cpu or gpu, not {forced!r}")
    return GPU if (forced or ("gpu" if gpu() else "cpu")) == "gpu" else CPU


PROFILE = pick()
STORE = Path(__file__).resolve().parent.parent / "store" / PROFILE["name"]
