import shlex
import shutil
from itertools import pairwise
from pathlib import Path

from support import ScenarioContext

PROFILES = {"a": "Integration Lifecycle A", "b": "Integration Lifecycle B"}
SWITCHES = 6
MIN_COMMAND_GAP_MS = 50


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
    date = shutil.which("date")
    if flock is None or date is None:
        raise AssertionError("flock or date is unavailable")
    macros = [(key, transition) for key in PROFILES for transition in ("enter", "leave")]

    def reload_with(active: str | None) -> None:
        _write_profiles(paths, active)
        ctx.request({"command": "reload"})

    def expect_log(expected: list[str]) -> None:
        def entries() -> list[list[str]]:
            return [line.split() for line in log.read_text().splitlines()] if log.exists() else []

        ctx.wait_until(
            f"{len(expected)} lifecycle commands", lambda: len(entries()) >= len(expected)
        )
        names = [name for name, _started_ms in entries()]
        if names != expected:
            raise AssertionError(f"lifecycle commands took the lock as {names}, not {expected}")
        started_ms = [int(started) for _name, started in entries()]
        gaps = [after - before for before, after in pairwise(started_ms)]
        if gaps and min(gaps) < MIN_COMMAND_GAP_MS:
            raise AssertionError(f"lifecycle commands started too close together: {gaps} ms")

    try:
        for key, transition in macros:
            append = f"echo {key}-{transition} $1 >> {shlex.quote(str(log))}"
            command = shlex.join([flock, str(lock), "sh", "-c", append, "sh"])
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
                        "command": f"{command} $({date} +%s%3N)",
                    }
                ],
            )
        reload_with("a")
        expected = ["a-enter"]
        expect_log(expected)
        for index in range(SWITCHES):
            old, new = ("a", "b") if index % 2 == 0 else ("b", "a")
            if index < SWITCHES // 2:
                reload_with(new)
            else:
                for request, key in (("disable_profile", old), ("enable_profile", new)):
                    ctx.request({"command": request, "profile_name": PROFILES[key]})
            expected += [f"{old}-leave", f"{new}-enter"]
            expect_log(expected)
    finally:
        reload_with(None)
        for path in paths.values():
            path.unlink(missing_ok=True)
        ctx.request({"command": "reload"})
        for key, transition in macros:
            ctx.request({"command": "delete_macro", "name": _macro_name(key, transition)}, ok=False)
        log.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)
