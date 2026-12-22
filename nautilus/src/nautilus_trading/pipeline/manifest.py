"""The run manifest: exactly what passed validation, checked field by field.

A validated strategy is recorded with its entry-point name, its config and the config's hash, the
code commit, the Nautilus version, the catalog version and the instrument. Loading recomputes or
compares every field and fails on any difference, naming the field, so the runtime can start
nothing but what was validated (spec: ``run-manifest``).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from importlib.metadata import version as _installed_version
from pathlib import Path
from typing import Any

import msgspec
import msgspec.yaml


class ManifestError(Exception):
    """The manifest is incomplete, malformed, or differs from what is running now."""


class Manifest(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    pot_id: str
    strategy: str  # entry-point name, e.g. "ema_cross"
    config: dict[str, Any]
    config_hash: str
    code_commit: str
    nautilus_version: str
    catalog_version: str
    instrument_id: str


def config_hash(config: dict[str, Any]) -> str:
    """Hash of the config, independent of key order."""
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def current_commit(repo: Path | None = None) -> str:
    """The commit of the code that is running (the repository's HEAD)."""
    out = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def current_nautilus_version() -> str:
    return _installed_version("nautilus_trader")


def build_manifest(  # noqa: PLR0913 - one argument per recorded field
    *,
    pot_id: str,
    strategy: str,
    config: dict[str, Any],
    catalog_version: str,
    instrument_id: str,
    code_commit: str | None = None,
    nautilus_version: str | None = None,
) -> Manifest:
    return Manifest(
        pot_id=pot_id,
        strategy=strategy,
        config=config,
        config_hash=config_hash(config),
        code_commit=code_commit or current_commit(),
        nautilus_version=nautilus_version or current_nautilus_version(),
        catalog_version=catalog_version,
        instrument_id=instrument_id,
    )


def write_manifest(manifest: Manifest, path: Path) -> None:
    path.write_bytes(msgspec.yaml.encode(manifest))


def load_manifest(
    path: Path,
    *,
    catalog_version: str,
    instrument_id: str,
    code_commit: str | None = None,
    nautilus_version: str | None = None,
) -> Manifest:
    """Load a manifest and check it against what is running now.

    Raises :class:`ManifestError` naming the first field that is missing, unknown or different.
    """
    try:
        manifest = msgspec.yaml.decode(path.read_bytes(), type=Manifest)
    except msgspec.DecodeError as err:
        raise ManifestError(f"manifest {path} is not valid: {err}") from err

    now = {
        "config_hash": config_hash(manifest.config),
        "code_commit": code_commit or current_commit(),
        "nautilus_version": nautilus_version or current_nautilus_version(),
        "catalog_version": catalog_version,
        "instrument_id": instrument_id,
    }
    for name, current in now.items():
        recorded = getattr(manifest, name)
        if recorded != current:
            raise ManifestError(f"{name} differs: manifest has {recorded!r}, now {current!r}")
    return manifest
