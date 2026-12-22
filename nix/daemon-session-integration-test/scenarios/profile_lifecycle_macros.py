import shlex
import shutil
from pathlib import Path

from support import ScenarioContext

PROFILES = {"a": "Integration Lifecycle A", "b": "Integration Lifecycle B"}
SWITCHES = 6


def _macro_name(key: str, transition: str) -> str:
    return f"integration-lifecycle-{key}-{transition}"


def _write_profiles(paths: dict[str, Path], active: str | None) -> None:
    for key, path in paths.items():
        path.write_text(
            f'[profile]\nname = "{PROFILES[key]}"\nenabled = {str(key == active).lower()}\n'
            "priority = 5\nis_permanent = true\nnotify_on_activation = false\n"
            f'activation_macro = "{_macro_name(key, "enter")}"\n'
            f'deactivation_macro = "{_macro_name(key, "leave")}"\n'
            'created_at = "2026-12-22T00:00:00"\n'
        )


def run(ctx: ScenarioContext) -> None:
    log = ctx.config_dir / "lifecycle-macros.log"
    lock = ctx.config_dir / "lifecycle-macros.lock"
    paths = {
        key: ctx.config_dir / "profiles" / f"integration-lifecycle-{key}.toml" for key in PROFILES
    }
    flock = shutil.which("flock")
    if flock is None:
        raise AssertionError("flock is unavailable")
    macros = [(key, transition) for key in PROFILES for transition in ("enter", "leave")]

    def switch(active: str | None) -> None:
        _write_profiles(paths, active)
        ctx.request({"command": "reload"})

    def expect_log(expected: list[str]) -> None:
        def lines() -> list[str]:
            return log.read_text().splitlines() if log.exists() else []

        ctx.wait_until(f"{len(expected)} lifecycle commands", lambda: len(lines()) >= len(expected))
        if lines() != expected:
            raise AssertionError(f"lifecycle commands took the lock as {lines()}, not {expected}")

    try:
        for key, transition in macros:
            append = f"echo {key}-{transition} >> {shlex.quote(str(log))}"
            ctx.create_macro_named(
                _macro_name(key, transition),
                [
                    {
                        "device_type": "macro",
                        "type": 0,
                        "code": 0,
                        "value": 0,
                        "t_us": 0,
                        "macro_action": "exec_async",
                        "command": shlex.join([flock, str(lock), "sh", "-c", append]),
                    }
                ],
            )
        switch("a")
        expected = ["a-enter"]
        expect_log(expected)
        for index in range(SWITCHES):
            old, new = ("a", "b") if index % 2 == 0 else ("b", "a")
            switch(new)
            expected += [f"{old}-leave", f"{new}-enter"]
            expect_log(expected)
    finally:
        switch(None)
        for path in paths.values():
            path.unlink(missing_ok=True)
        ctx.request({"command": "reload"})
        for key, transition in macros:
            ctx.request({"command": "delete_macro", "name": _macro_name(key, transition)}, ok=False)
        log.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)
