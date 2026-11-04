"""The machine profile: `profile.json` in the config dir, local to one machine, never
tracked and never layered. It says which harnesses this machine renders and, optionally,
which layers it takes:

    {"harnesses": ["claude", "copilot"], "layers": ["work"]}

`layers` is an allowlist of layer directory names. Without the key, every layer that
instructions.md includes applies; with it, only the listed layers apply, and `[]` takes
none. A layer left out contributes nothing on this machine (no text, MCP servers,
skills, overrides or services), so the reconciler releases whatever it had installed.
A listed name that instructions.md does not include is refused.

Pure read-and-validate logic: no writes. Stdlib only.
"""
from __future__ import annotations

from pathlib import Path

from .util import ConfigError, load_json_source

PROFILE_FILE = "profile.json"
LAYERS_KEY = "layers"


def load(config_dir: Path) -> dict:
    return load_json_source(config_dir / PROFILE_FILE)


def layer_allowlist(config_dir: Path) -> frozenset[str] | None:
    """The layer names this machine takes, or None when the profile takes them all."""
    wanted = load(config_dir).get(LAYERS_KEY)
    if wanted is None:
        return None
    if not (isinstance(wanted, list) and all(isinstance(n, str) and n for n in wanted)):
        raise ConfigError(f"{config_dir / PROFILE_FILE}: {LAYERS_KEY} must be a list of "
                          f"layer directory names")
    return frozenset(wanted)


def select_layers(config_dir: Path, included: list[Path]) -> list[Path]:
    """The included layers this machine takes, in order; refuses unknown names."""
    allow = layer_allowlist(config_dir)
    if allow is None:
        return included
    unknown = sorted(allow - {layer.name for layer in included})
    if unknown:
        raise ConfigError(f"{config_dir / PROFILE_FILE}: {LAYERS_KEY} names layers that "
                          f"instructions.md does not include: {', '.join(unknown)}")
    return [layer for layer in included if layer.name in allow]


def takes_layer(config_dir: Path, layer: Path) -> bool:
    allow = layer_allowlist(config_dir)
    return allow is None or layer.name in allow
