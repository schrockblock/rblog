"""Shared test helpers: a fake clock and fixed identity hashes."""

AUTHOR = "a" * 32
OTHER_AUTHOR = "b" * 32
STRANGER = "c" * 32


class FakeClock:
    """A clock the test moves by hand. Call it to read the time."""

    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds
