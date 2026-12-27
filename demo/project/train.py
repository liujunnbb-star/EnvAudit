"""Synthetic research training entry point."""
import json
import math
import numpy as np
import yaml
import einops
from utils import load_cfg


def run_step(cfg_path):
    cfg = load_cfg(cfg_path)
    arr = np.zeros((2, 4))
    folded = einops.rearrange(arr, "b (h w) -> b h w", h=2)
    return json.dumps({"shape": list(folded.shape), "pi": round(math.pi, 4), "cfg": cfg})
