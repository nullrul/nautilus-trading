"""One Nautilus version: the installed package must match the pin (spec: paper-runtime)."""

from importlib.metadata import version

PINNED_NAUTILUS = "1.231.0"


def test_installed_nautilus_matches_pin() -> None:
    assert version("nautilus_trader") == PINNED_NAUTILUS


def test_ib_extra_installed() -> None:
    """The IBKR adapter imports `ibapi`, which only the `ib` extra brings."""
    import ibapi  # noqa: F401
