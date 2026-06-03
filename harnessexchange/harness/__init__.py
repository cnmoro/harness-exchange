from harnessexchange.harness.base import Harness
from harnessexchange.harness.codex import CodexHarness
from harnessexchange.harness.claude import ClaudeHarness
from harnessexchange.harness.opencode import OpenCodeHarness

HARNESS_MAP: dict[str, type[Harness]] = {
    "codex": CodexHarness,
    "claude": ClaudeHarness,
    "opencode": OpenCodeHarness,
}

def get_harness(name: str) -> Harness:
    cls = HARNESS_MAP.get(name.lower())
    if cls is None:
        valid = ", ".join(HARNESS_MAP)
        raise ValueError(f"Unknown harness '{name}'. Valid: {valid}")
    return cls()
