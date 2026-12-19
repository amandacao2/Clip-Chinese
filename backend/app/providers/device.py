"""GPU detection with CPU fallback."""

from functools import lru_cache
from typing import Literal

Device = Literal["cpu", "cuda"]


@lru_cache
def cuda_available() -> bool:
    try:
        import ctranslate2

        if int(ctranslate2.get_cuda_device_count()) > 0:
            return True
    except Exception:  # noqa: S110 - any import/driver problem means "no GPU here"
        pass
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def resolve_device(pref: str) -> Device:
    if pref == "cpu":
        return "cpu"
    if pref == "cuda":
        return "cuda"
    return "cuda" if cuda_available() else "cpu"
