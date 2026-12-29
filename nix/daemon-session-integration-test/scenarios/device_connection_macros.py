import shlex
import time

from support import ScenarioContext

NAME = "Keymasq Integration Connection Keyboard"
VENDOR = 0xCAFE
PRODUCT = 0x0009
DELAY_S = 4
TRANSITIONS = ("connect", "disconnect")


def _macro_name(transition: str) -> str:
    return f"integration-device-{transition}"


def run(ctx: ScenarioContext) -> None:
    log = ctx.config_dir / "device-connection.log"
    hardware = ctx.config_dir / "hardware" / "integration-connection.toml"
    source = None

    def plug():
        return ctx.create_source_keyboard(NAME, vendor=VENDOR, product=PRODUCT)

    def entries() -> list[str]:
        return log.read_text().split() if log.exists() else []

    def expect(expected: list[str]) -> None:
        ctx.wait_until(f"device macros {expected}", lambda: len(entries()) >= len(expected))
        if entries() != expected:
            raise AssertionError(f"device macros played {entries()}, not {expected}")

    def expect_unchanged(expected: list[str], seconds: float) -> None:
        time.sleep(seconds)
        if entries() != expected:
            raise AssertionError(f"device macros played {entries()}, not {expected}")

    try:
        for transition in TRANSITIONS:
            ctx.create_macro_named(
                _macro_name(transition),
                [
                    {
                        "device_type": "macro",
                        "type": 0,
                        "code": 0,
                        "value": 0,
                        "t_us": 0,
                        "macro_action": "exec_async",
                        "command": f"echo {transition} >> {shlex.quote(str(log))}",
                    }
                ],
            )
        # No profile maps this device, so Keymasq never grabs it.
        hardware.write_text(
            f'[hardware]\nname = "{NAME}"\n'
            f'vendor_id = "{VENDOR:04x}"\nproduct_id = "{PRODUCT:04x}"\n'
            f'connect_macro = "{_macro_name("connect")}"\n'
            f'disconnect_macro = "{_macro_name("disconnect")}"\n'
            f"disconnect_delay_s = {DELAY_S}\n\n"
            "[hardware.evdev]\n"
            f'devices = [{{ path = "keymasq:{VENDOR:04x}:{PRODUCT:04x}", '
            'id = "kbd", type = "keyboard", capabilities = ["key_a"] }]\n\n'
            "[hardware.layout]\nbuttons = []\n"
        )
        ctx.request({"command": "reload"})
        expect_unchanged([], 2)

        source = plug()
        expected = ["connect"]
        expect(expected)

        source.close()
        time.sleep(1.5)
        source = plug()
        expect_unchanged(expected, DELAY_S + 1)

        ctx.restart_keymasqd()
        expect_unchanged(expected, DELAY_S + 1)

        ctx.restart_session()
        expected.append("connect")
        expect(expected)

        source.close()
        source = None
        expect_unchanged(expected, DELAY_S - 2)
        expected.append("disconnect")
        expect(expected)

        # The device may have left while no session was running.
        ctx.restart_session()
        expect_unchanged(expected, 2)
        expected.append("disconnect")
        expect(expected)
    finally:
        if source is not None:
            source.close()
        hardware.unlink(missing_ok=True)
        ctx.request({"command": "reload"})
        for transition in TRANSITIONS:
            ctx.request({"command": "delete_macro", "name": _macro_name(transition)}, ok=False)
        log.unlink(missing_ok=True)
