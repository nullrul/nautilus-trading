"""The run manifest records what passed validation and is checked field by field (task 2.1)."""

from pathlib import Path

import pytest

from nautilus_trading.pipeline.manifest import (
    ManifestError,
    build_manifest,
    load_manifest,
    write_manifest,
)

CONFIG = {"instrument_id": "ESH7.XCME", "fast_ema_period": 10, "slow_ema_period": 20}
NOW = {"code_commit": "abc123", "nautilus_version": "1.231.0"}
EXPECTED = {"catalog_version": "cat-1", "instrument_id": "ESH7.XCME", **NOW}


def _written(tmp_path: Path) -> Path:
    manifest = build_manifest(
        pot_id="PotA-001",
        strategy="ema_cross",
        config=CONFIG,
        catalog_version="cat-1",
        instrument_id="ESH7.XCME",
        **NOW,
    )
    path = tmp_path / "manifest.yaml"
    write_manifest(manifest, path)
    return path


def test_matching_manifest_returns_the_strategy_and_config(tmp_path: Path) -> None:
    loaded = load_manifest(_written(tmp_path), **EXPECTED)
    assert loaded.strategy == "ema_cross"
    assert loaded.config == CONFIG
    assert loaded.pot_id == "PotA-001"


def test_manifest_records_every_field(tmp_path: Path) -> None:
    text = _written(tmp_path).read_text()
    for field in (
        "pot_id",
        "strategy",
        "config",
        "config_hash",
        "code_commit",
        "nautilus_version",
        "catalog_version",
        "instrument_id",
    ):
        assert f"{field}:" in text


def test_changed_config_value_fails_and_names_the_config_hash(tmp_path: Path) -> None:
    path = _written(tmp_path)
    path.write_text(path.read_text().replace("slow_ema_period: 20", "slow_ema_period: 21"))
    with pytest.raises(ManifestError, match="config_hash"):
        load_manifest(path, **EXPECTED)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("code_commit", "def456"),
        ("nautilus_version", "1.224.0"),
        ("catalog_version", "cat-2"),
        ("instrument_id", "ESM7.XCME"),
    ],
)
def test_any_difference_fails_and_names_the_field(tmp_path: Path, field: str, value: str) -> None:
    with pytest.raises(ManifestError, match=field):
        load_manifest(_written(tmp_path), **{**EXPECTED, field: value})


def test_missing_field_fails_and_names_it(tmp_path: Path) -> None:
    path = _written(tmp_path)
    kept = [line for line in path.read_text().splitlines() if not line.startswith("code_commit:")]
    path.write_text("\n".join(kept) + "\n")
    with pytest.raises(ManifestError, match="code_commit"):
        load_manifest(path, **EXPECTED)


def test_unknown_field_fails(tmp_path: Path) -> None:
    path = _written(tmp_path)
    path.write_text(path.read_text() + "extra: 1\n")
    with pytest.raises(ManifestError, match="extra"):
        load_manifest(path, **EXPECTED)


def test_defaults_use_the_running_commit_and_nautilus_version(tmp_path: Path) -> None:
    manifest = build_manifest(
        pot_id="PotA-001",
        strategy="ema_cross",
        config=CONFIG,
        catalog_version="cat-1",
        instrument_id="ESH7.XCME",
    )
    path = tmp_path / "manifest.yaml"
    write_manifest(manifest, path)
    loaded = load_manifest(path, catalog_version="cat-1", instrument_id="ESH7.XCME")
    assert loaded == manifest
    assert loaded.nautilus_version == "1.231.0"
