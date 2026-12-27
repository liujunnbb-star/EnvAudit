"""Local helper module."""
import yaml


def load_cfg(path):
    return yaml.safe_load(open(path, encoding="utf-8"))
