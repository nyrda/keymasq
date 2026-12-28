{
  pkgs,
  system,
  keymasqPackage,
  keymasqModule,
  compositorVmLib,
}:

let
  lib = pkgs.lib;
  gnomeBridgeSource = ../gnome-extension + "/gnome-bridge@keymasq.tools";

  vmUser = "keymasqvm";
  vmUid = 1000;

  gnomeBridge = pkgs.runCommand "keymasq-gnome-bridge" { } ''
    mkdir -p "$out/share/gnome-shell/extensions/gnome-bridge@keymasq.tools"
    cp ${gnomeBridgeSource + "/extension.js"} \
      "$out/share/gnome-shell/extensions/gnome-bridge@keymasq.tools/extension.js"
    cp ${gnomeBridgeSource + "/metadata.json"} \
      "$out/share/gnome-shell/extensions/gnome-bridge@keymasq.tools/metadata.json"
  '';

  sessionQuery = pkgs.writeShellApplication {
    name = "keymasq-session-query";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec ${pkgs.python3}/bin/python ${./listener-vms/session-query.py} "$@"
    '';
  };

  gnomeBridgeProbe = pkgs.writeShellApplication {
    name = "keymasq-gnome-bridge-probe";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec ${pkgs.python3}/bin/python ${./listener-vms/gnome-bridge-probe.py} "$@"
    '';
  };

  gamescopeLabPython = pkgs.python3.withPackages (ps: [ ps.xlib ]);

  gamescopeLab = pkgs.writeShellApplication {
    name = "keymasq-gamescope-lab";
    runtimeInputs = [ gamescopeLabPython ];
    text = ''
      exec ${gamescopeLabPython}/bin/python ${./listener-vms/gamescope-lab.py} "$@"
    '';
  };

  listenerWindowLabTools = compositorVmLib.mkWindowLabTools {
    commandPrefix = "keymasq-listener";
    packageName = "keymasq-listener-vm-tools";
    extraPaths = [
      sessionQuery
      gnomeBridgeProbe
      gamescopeLab
    ];
  };
  listenerVmTools = listenerWindowLabTools.tools;

  mkDesktopTest =
    {
      name,
      expectedCompositor,
      extraModule,
      runListenerAssertions ? true,
      beforeDesktopScript ? "",
      desktopReadyScript ? "",
      preflightScript ? "",
      memorySize ? 4096,
      activationMethod ? expectedCompositor,
    }:
    pkgs.testers.runNixOSTest {
      inherit name;

      nodes.machine = compositorVmLib.mkBaseDesktopModule {
        inherit
          name
          vmUser
          vmUid
          memorySize
          ;
        userDescription = "Listener VM test user";
        imports = [ keymasqModule ];
        extraGroups = [
          "wheel"
          "video"
          "input"
        ];
        systemPackages = [
          keymasqPackage
          listenerVmTools
          gnomeBridge
          pkgs.jq
          pkgs.wmctrl
          pkgs.xdotool
          pkgs.slurp
        ];
        extraConfig = lib.mkMerge [
          extraModule
          {
            services.keymasq = {
              enable = true;
              package = keymasqPackage;
              securityConfig = {
                daemon_allowed_uids = [ vmUid ];
                session_allowed_uids = [ vmUid ];
              };
            };
          }
        ];
      };

      testScript = ''
        ${compositorVmLib.testScriptPrelude {
          inherit vmUser vmUid;
          dumpFunctionName = "dump_session_debug";
          extraDebugScript = ''
            log_command_output("loginctl user-status", "loginctl user-status ${vmUser} || true")
            log_command_output(
                "journalctl display-manager",
                "journalctl -b -u display-manager.service --no-pager -n 200 || true",
            )
            log_command_output(
                "journalctl user@${toString vmUid}",
                "journalctl -b -u user@${toString vmUid}.service --no-pager -n 200 || true",
            )
            log_command_output(
                "user systemctl failed units",
                as_user("systemctl --user --failed --no-pager || true"),
            )
            log_command_output(
                "user default target",
                as_user("systemctl --user status default.target --no-pager || true"),
            )
            log_command_output(
                "keymasq-session user service",
                as_user("systemctl --user status keymasq-session.service --no-pager || true"),
            )
            log_command_output(
                "keymasq-session journal",
                as_user("journalctl --user -u keymasq-session.service --no-pager -n 200 || true"),
            )
            log_command_output(
                "gnome-bridge-probe user service",
                as_user("systemctl --user status gnome-bridge-probe.service --no-pager || true"),
            )
            log_command_output(
                "gnome-bridge-probe journal",
                as_user("journalctl --user -u gnome-bridge-probe.service --no-pager -n 200 || true"),
            )
          '';
        }}

        listener_socket = f"{runtime_dir}/listener-lab.sock"
        lab_prestarted = False

        def session_query(command: str) -> dict:
            raw = machine.succeed(
                as_user(
                    f"keymasq-session-query --socket {runtime_dir}/keymasq/session.sock --command {command}"
                )
            )
            return json.loads(raw)

        def session_query_json(command: str, extra_fields: dict) -> dict:
            """Send a session query with complex JSON fields via a payload file."""
            import base64
            payload_path = f"{runtime_dir}/session-query-payload.json"
            encoded = base64.b64encode(json.dumps(extra_fields).encode()).decode()
            machine.succeed(f"echo {encoded} | base64 -d > {payload_path}")
            machine.succeed(f"chown ${vmUser}: {payload_path}")
            raw = machine.succeed(
                as_user(
                    f"keymasq-session-query --socket {runtime_dir}/keymasq/session.sock "
                    f"--command {command} --payload-file {payload_path}"
                )
            )
            return json.loads(raw)

        def session_activate_title(title: str, timeout: int = 30) -> None:
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    raw = machine.succeed(
                        as_user(
                            f"keymasq-session-query --socket {runtime_dir}/keymasq/session.sock "
                            f"--command activate_title --field title={title}"
                        )
                    )
                    result = json.loads(raw)
                    machine.log(f"session_activate_title({title!r}): {result}")
                    if result.get("status") == "ok":
                        return
                except Exception as e:
                    machine.log(f"session_activate_title({title!r}) attempt failed: {e}")
                time.sleep(1)
            raise Exception(f"Failed to activate window {title!r} through keymasq-session")

        def gnome_activate_title(title: str, timeout: int = 30) -> None:
            """Ask the GNOME bridge extension to activate a window by title."""
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    raw = machine.succeed(
                        as_user(
                            f"keymasq-session-query --socket {runtime_dir}/keymasq/session.sock "
                            f"--command activate_title --field title={title}"
                        )
                    )
                    result = json.loads(raw)
                    machine.log(f"gnome_activate_title({title!r}): {result}")
                    if result.get("status") == "ok":
                        return
                except Exception as e:
                    machine.log(f"gnome_activate_title({title!r}) attempt failed: {e}")
                time.sleep(1)
            raise Exception(f"Failed to activate GNOME window {title!r}")

        def hyprland_activate_title(title: str) -> None:
            """Use Hyprland dispatchers to focus a window by title."""
            sig = machine.succeed(as_user(
                "systemctl --user show-environment"
                " | sed -n 's/^HYPRLAND_INSTANCE_SIGNATURE=//p'"
            )).strip()
            machine.log(f"hyprland_activate_title({title!r}): sig={sig!r}")
            env_prefix = (
                f"runuser -u ${vmUser} -- env"
                f" HYPRLAND_INSTANCE_SIGNATURE={sig}"
                f" XDG_RUNTIME_DIR={runtime_dir}"
            )

            def hyprctl_json(command: str) -> object:
                raw = machine.succeed(f"{env_prefix} hyprctl -j {command}")
                return json.loads(raw or "null")

            def active_title() -> str:
                active = hyprctl_json("activewindow")
                if isinstance(active, dict):
                    return str(active.get("title") or "")
                return ""

            def wait_for_hyprland_active() -> bool:
                deadline = time.time() + 5
                last = None
                while time.time() < deadline:
                    last = active_title()
                    if last == title:
                        return True
                    time.sleep(0.25)
                machine.log(
                    f"Hyprland active title after focus attempt: {last!r}, expected {title!r}"
                )
                return False

            clients = hyprctl_json("clients")
            assert isinstance(clients, list), clients
            match = next(
                (
                    client
                    for client in clients
                    if isinstance(client, dict) and client.get("title") == title
                ),
                None,
            )
            assert match is not None, clients
            address = match.get("address")
            assert address, match
            at = match.get("at")
            size = match.get("size")

            def coordinate(value: object) -> int:
                assert isinstance(value, (int, float, str)), value
                return int(float(value))

            if (
                isinstance(at, list)
                and isinstance(size, list)
                and len(at) >= 2
                and len(size) >= 2
            ):
                x = coordinate(at[0]) + max(1, coordinate(size[0]) // 2)
                y = coordinate(at[1]) + max(1, coordinate(size[1]) // 2)
                machine.succeed(
                    f"{env_prefix} hyprctl dispatch "
                    f"\"hl.dsp.cursor.move({{ x = {x}, y = {y} }})\""
                )

            machine.succeed(
                f"{env_prefix} hyprctl dispatch "
                f"\"hl.dsp.focus({{ window = '{address}' }})\""
            )
            if wait_for_hyprland_active():
                return

            machine.send_monitor_command("sendkey meta_l-left")
            if wait_for_hyprland_active():
                return

            for _ in range(len(clients) + 1):
                machine.succeed(f"{env_prefix} hyprctl dispatch cyclenext prev")
                if wait_for_hyprland_active():
                    return

            raise AssertionError(
                f"Hyprland did not focus title {title!r}; clients={clients!r}"
            )

        def mango_activate_title(title: str, timeout: int = 30) -> None:
            """Use mmsg to focus a window by title on Mango."""
            mmsg = (
                'MANGO_INSTANCE_SIGNATURE="$(systemctl --user show-environment'
                " | sed -n 's/^MANGO_INSTANCE_SIGNATURE=//p')\" mmsg"
            )
            deadline = time.time() + timeout
            while time.time() < deadline:
                raw = machine.succeed(as_user(f"{mmsg} get all-clients"))
                machine.log(f"mango clients: {raw}")
                clients = json.loads(raw or "[]")
                if isinstance(clients, dict):
                    clients = clients.get("clients") or []
                match = next((c for c in clients if c.get("title") == title), None)
                if match is not None:
                    machine.succeed(as_user(f"{mmsg} dispatch focusid client,{match['id']}"))
                    return
                time.sleep(1)
            raise Exception(f"Failed to activate Mango window {title!r}")

        def niri_activate_title(title: str, timeout: int = 30) -> None:
            """Use niri msg to focus a window by title on Niri."""
            escaped_title = title.replace("\\", "\\\\").replace('"', '\\"')
            sock = machine.succeed(as_user(
                "systemctl --user show-environment"
                " | sed -n 's/^NIRI_SOCKET=//p'"
            )).strip()
            machine.log(f"niri_activate_title({title!r}): sock={sock!r}")
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    window_id = machine.succeed(
                        f"runuser -u ${vmUser} -- env"
                        f" NIRI_SOCKET={sock}"
                        f" XDG_RUNTIME_DIR={runtime_dir}"
                        " sh -lc "
                        + shlex.quote(
                            "niri msg --json windows "
                            f'| jq -r --arg title "{escaped_title}" '
                            '".[] | select(.title == \\$title) | .id" '
                            "| head -n1"
                        )
                    ).strip()
                    if window_id:
                        machine.succeed(
                            f"runuser -u ${vmUser} -- env"
                            f" NIRI_SOCKET={sock}"
                            f" XDG_RUNTIME_DIR={runtime_dir}"
                            f" niri msg action focus-window --id {window_id}"
                        )
                        return
                except Exception as e:
                    machine.log(f"niri_activate_title({title!r}) attempt failed: {e}")
                time.sleep(1)
            raise Exception(f"Failed to activate Niri window {title!r}")

        def niri_focused_window() -> dict | None:
            sock = machine.succeed(as_user(
                "systemctl --user show-environment"
                " | sed -n 's/^NIRI_SOCKET=//p'"
            )).strip()
            raw = machine.succeed(
                f"runuser -u ${vmUser} -- env"
                f" NIRI_SOCKET={sock}"
                f" XDG_RUNTIME_DIR={runtime_dir}"
                " niri msg --json focused-window"
            ).strip()
            if not raw or raw == "null":
                return None
            return json.loads(raw)

        def niri_windows() -> list[dict]:
            sock = machine.succeed(as_user(
                "systemctl --user show-environment"
                " | sed -n 's/^NIRI_SOCKET=//p'"
            )).strip()
            raw = machine.succeed(
                f"runuser -u ${vmUser} -- env"
                f" NIRI_SOCKET={sock}"
                f" XDG_RUNTIME_DIR={runtime_dir}"
                " niri msg --json windows"
            ).strip()
            return json.loads(raw or "[]")

        def niri_window_by_title(title: str) -> dict | None:
            return next((window for window in niri_windows() if window.get("title") == title), None)

        def swaymsg(args: str) -> str:
            socket_lookup = "systemctl --user show-environment | sed -n 's/^SWAYSOCK=//p'"
            return machine.succeed(as_user(f'swaymsg -s "$({socket_lookup})" {args}'))

        def sway_window_floating(title: str) -> bool | None:
            tree = json.loads(swaymsg("-t get_tree"))

            def walk(node: dict, floating: bool) -> bool | None:
                is_window = node.get("window") is not None or node.get("app_id") is not None
                if is_window and node.get("name") == title:
                    return floating
                for key, child_floating in (("nodes", floating), ("floating_nodes", True)):
                    for child in node.get(key) or []:
                        found = walk(child, child_floating)
                        if found is not None:
                            return found
                return None

            return walk(tree, False)

        def sway_focused_workspace() -> str:
            workspaces = json.loads(swaymsg("-t get_workspaces"))
            return next(
                (str(ws.get("name")) for ws in workspaces if ws.get("focused")),
                "",
            )

        def wait_for_condition(description: str, check, timeout: int = 30) -> None:
            deadline = time.time() + timeout
            while time.time() < deadline:
                if check():
                    return
                time.sleep(0.5)
            dump_session_debug(f"Timed out waiting for {description}")
            raise AssertionError(f"{description} was not observed")

        def dispatch_compositor(dispatcher: str, args: str = "") -> dict:
            result = session_query_json(
                "dispatch_compositor",
                {
                    "compositor": "${expectedCompositor}",
                    "dispatcher": dispatcher,
                    "args": args,
                },
            )
            machine.log(f"dispatch_compositor({dispatcher!r}, {args!r}): {result}")
            return result

        def wait_for_listener() -> None:
            machine.log("Waiting for keymasq-session listener readiness")
            deadline = time.time() + 120
            last = None
            while time.time() < deadline:
                try:
                    payload = session_query("get_compositor")
                    last = payload
                    if (
                        payload.get("compositor_id") == "${expectedCompositor}"
                        and payload.get("listener_active") is True
                    ):
                        return
                except Exception as exc:
                    last = {"error": str(exc)}
                time.sleep(1)
            dump_session_debug("Timed out waiting for listener readiness")
            raise AssertionError(f"listener did not become ready: {last!r}")

        def wait_for_active_title(expected_title: str) -> dict:
            machine.log(f"Waiting for active window title: {expected_title}")
            deadline = time.time() + 90
            last = None
            last_logged = None
            while time.time() < deadline:
                payload = session_query("get_active_window")
                last = payload
                if payload != last_logged:
                    machine.log(f"Observed active window payload: {payload!r}")
                    last_logged = payload
                if payload.get("status") == "ok" and payload.get("title") == expected_title:
                    return payload
                time.sleep(1)
            dump_session_debug(f"Timed out waiting for active title {expected_title}")
            raise AssertionError(f"window title {expected_title!r} was not observed: {last!r}")

        def wait_for_any_active_window(timeout: int = 90) -> dict:
            machine.log("Waiting for any non-empty active window payload")
            deadline = time.time() + timeout
            last = None
            while time.time() < deadline:
                payload = session_query("get_active_window")
                last = payload
                if payload.get("status") == "ok" and (
                    payload.get("class") or payload.get("title") or payload.get("tags")
                ):
                    return payload
                time.sleep(1)
            dump_session_debug("Timed out waiting for any active window")
            raise AssertionError(f"active window was not observed: {last!r}")

        start_all()
        machine.wait_for_unit("display-manager.service")
        machine.wait_for_unit("graphical.target")
        wait_for_command(
            "logind session for ${vmUser}",
            "loginctl list-sessions --no-legend | grep -q '${vmUser}'",
        )
        wait_for_user_command("runtime directory", f"test -d {runtime_dir}")
        wait_for_user_command("user D-Bus socket", f"test -S {runtime_dir}/bus")
        wait_for_user_command("user default target", "systemctl --user is-active default.target")
        ${beforeDesktopScript}
        ${desktopReadyScript}
        ${preflightScript}
        if ${if runListenerAssertions then "True" else "False"}:
            machine.succeed(as_user("systemctl --user stop keymasq-session.service || true"))
            machine.succeed(as_user("systemctl --user start keymasq-session.service || true"))
            wait_for_user_command("keymasq-session user service", "systemctl --user is-active keymasq-session.service")
            wait_for_user_socket(
                "keymasq-session socket",
                f"{runtime_dir}/keymasq/session.sock",
                "keymasq-session.service",
            )

            with subtest("listener starts"):
                wait_for_listener()
                if "${expectedCompositor}" == "kde":
                    wait_for_user_command(
                        "KDE listener script loaded",
                        "journalctl --user -u keymasq-session.service --no-pager "
                        "| grep -F 'KDE listener script loaded'",
                    )

            with subtest("window detection and switching"):
                if "${expectedCompositor}" == "gnome":
                    wait_for_user_command(
                        "GNOME bridge connected",
                        "journalctl --user -u keymasq-session.service --no-pager "
                        "| grep -F 'GNOME bridge connected'",
                    )
                if not lab_prestarted:
                    machine.succeed(as_user(f"rm -f {listener_socket}"))
                    machine.succeed(
                        as_user(
                            "systemd-run --user --unit=keymasq-window-lab "
                            "--collect keymasq-listener-window-lab "
                            f"--socket {listener_socket} "
                            "--app-id tools.keymasq.ListenerLab"
                        )
                    )
                    wait_for_user_socket(
                        "window lab socket",
                        listener_socket,
                        "keymasq-window-lab.service",
                        probe_cmd=(
                            "keymasq-listener-window-labctl "
                            f"--socket {listener_socket} snapshot >/dev/null"
                        ),
                    )

                machine.succeed(
                    as_user(
                        f"keymasq-listener-window-labctl --socket {listener_socket} "
                        "open alpha Alpha"
                    )
                )
                if "${activationMethod}" == "gnome":
                    time.sleep(1)
                    gnome_activate_title("Alpha")
                    wait_for_any_active_window()
                elif "${activationMethod}" == "niri":
                    session_activate_title("Alpha")
                    machine.log(f"niri windows after Alpha activate: {niri_windows()}")
                    machine.log(
                        f"niri focused window after Alpha activate: {niri_focused_window()}"
                    )
                alpha = wait_for_active_title("Alpha")
                assert alpha.get("class"), alpha

                machine.succeed(
                    as_user(
                        f"keymasq-listener-window-labctl --socket {listener_socket} "
                        "open beta Beta"
                    )
                )
                if "${activationMethod}" == "gnome":
                    time.sleep(1)
                    gnome_activate_title("Beta")
                elif "${activationMethod}" == "niri":
                    session_activate_title("Beta")
                beta = wait_for_active_title("Beta")
                assert beta.get("class") == alpha.get("class"), (alpha, beta)

                if "${activationMethod}" == "gnome":
                    gnome_activate_title("Alpha")
                elif "${activationMethod}" == "hyprland":
                    hyprland_activate_title("Alpha")
                elif "${activationMethod}" in ("niri", "sway"):
                    session_activate_title("Alpha")
                elif "${activationMethod}" == "mango":
                    mango_activate_title("Alpha")
                else:
                    machine.succeed(
                        as_user(
                            f"keymasq-listener-window-labctl --socket {listener_socket} focus alpha"
                        )
                    )
                wait_for_active_title("Alpha")

                machine.succeed(
                    as_user(
                        f"keymasq-listener-window-labctl --socket {listener_socket} "
                        "retitle alpha AlphaRenamed"
                    )
                )
            wait_for_active_title("AlphaRenamed")

            machine.succeed(
                as_user(
                    f"keymasq-listener-window-labctl --socket {listener_socket} close alpha"
                )
            )
            wait_for_active_title("Beta")

            if "${expectedCompositor}" == "sway":
                with subtest("Sway compositor dispatch"):
                    status = session_query("get_status")
                    assert status.get("listener_name") == "sway", status
                    assert status.get("compositor_dispatch_available") is True, status

                    probe_path = "/tmp/keymasq-exec-probe"
                    executed = dispatch_compositor("exec", f"touch {probe_path}")
                    assert executed.get("status") == "ok", executed
                    wait_for_condition(
                        "exec dispatch creates probe file",
                        lambda: machine.execute(f"test -e {probe_path}")[0] == 0,
                    )

                    assert sway_window_floating("Beta") is False
                    toggled = dispatch_compositor("floating toggle")
                    assert toggled.get("status") == "ok", toggled
                    wait_for_condition(
                        "Beta floating after dispatch",
                        lambda: sway_window_floating("Beta") is True,
                    )
                    toggled = dispatch_compositor("floating toggle")
                    assert toggled.get("status") == "ok", toggled
                    wait_for_condition(
                        "Beta tiled after second dispatch",
                        lambda: sway_window_floating("Beta") is False,
                    )

                    start_workspace = sway_focused_workspace()
                    switched = dispatch_compositor("workspace number", "4")
                    assert switched.get("status") == "ok", switched
                    wait_for_condition(
                        "workspace 4 focused",
                        lambda: sway_focused_workspace() == "4",
                    )
                    wait_for_condition(
                        "no active window on empty workspace",
                        lambda: not session_query("get_active_window").get("title"),
                    )
                    back = dispatch_compositor("workspace back_and_forth")
                    assert back.get("status") == "ok", back
                    wait_for_condition(
                        f"workspace {start_workspace} focused again",
                        lambda: sway_focused_workspace() == start_workspace,
                    )
                    wait_for_active_title("Beta")

                    # A keyboard-exclusive layer-shell launcher takes focus
                    # without a Sway IPC window event. The active window must
                    # still clear, then return when the launcher closes.
                    launched = dispatch_compositor("exec", "fuzzel")
                    assert launched.get("status") == "ok", launched
                    wait_for_user_command("fuzzel running", "pgrep -x fuzzel")
                    wait_for_condition(
                        "no active window while the launcher has focus",
                        lambda: not session_query("get_active_window").get("title"),
                    )
                    machine.succeed(as_user("pkill -x fuzzel"))
                    wait_for_active_title("Beta")

            if "${expectedCompositor}" == "hyprland":
                with subtest("Hyprland layer-shell focus"):
                    import base64

                    layer_profile_toml = (
                        '[profile]\n'
                        'name = "launcher-layer"\n'
                        'enabled = true\n'
                        'is_permanent = false\n'
                        'created_at = "2026-01-01T00:00:00"\n'
                        '\n'
                        '[[profile.window_rules]]\n'
                        'field = "layer"\n'
                        'pattern = "^launcher$"\n'
                    )
                    prof_dir = "/home/${vmUser}/.config/keymasq/profiles"
                    machine.succeed(as_user("mkdir -p " + prof_dir))
                    prof_b64 = base64.b64encode(layer_profile_toml.encode()).decode()
                    machine.succeed(
                        f"echo {prof_b64} | base64 -d > " + prof_dir + "/launcher-layer.toml"
                    )
                    machine.succeed("chown ${vmUser}: " + prof_dir + "/launcher-layer.toml")
                    reloaded = session_query("reload")
                    assert reloaded.get("status") == "ok", reloaded

                    def layer_profile_active() -> bool:
                        payload = session_query("get_active_profiles")
                        return "launcher-layer" in payload.get("active_profiles", [])

                    assert not layer_profile_active()

                    launched = dispatch_compositor('hl.dsp.exec_cmd("fuzzel")')
                    assert launched.get("status") == "ok", launched
                    wait_for_user_command("fuzzel running", "pgrep -x fuzzel")
                    wait_for_condition(
                        "launcher layer reported while it has focus",
                        lambda: session_query("get_active_window").get("layer") == "launcher",
                    )
                    focused = session_query("get_active_window")
                    assert not focused.get("title"), focused
                    wait_for_condition("layer profile active", layer_profile_active)

                    machine.succeed(
                        as_user("systemctl --user restart keymasq-session.service")
                    )
                    wait_for_user_socket(
                        "keymasq-session socket after restart",
                        f"{runtime_dir}/keymasq/session.sock",
                        "keymasq-session.service",
                    )
                    wait_for_listener()
                    wait_for_condition(
                        "launcher layer reported after session restart",
                        lambda: session_query("get_active_window").get("layer") == "launcher",
                    )
                    wait_for_condition(
                        "layer profile active after session restart",
                        layer_profile_active,
                    )
                    machine.succeed(as_user("pkill -x fuzzel"))
                    beta = wait_for_active_title("Beta")
                    assert not beta.get("layer"), beta
                    wait_for_condition(
                        "layer profile inactive",
                        lambda: not layer_profile_active(),
                    )

            if "${expectedCompositor}" == "niri":
                before = niri_window_by_title("Beta")
                assert before is not None, before
                assert before.get("title") == "Beta", before
                machine.log(f"niri Beta window before dispatch: {before}")

                dispatch = session_query_json(
                    "dispatch_compositor",
                    {
                        "compositor": "niri",
                        "dispatcher": "toggle-window-floating",
                        "args": "",
                    },
                )
                machine.log(f"dispatch_compositor: {dispatch}")
                assert dispatch.get("status") == "ok", dispatch

                deadline = time.time() + 30
                after = None
                while time.time() < deadline:
                    after = niri_window_by_title("Beta")
                    if after is not None and after.get("title") == "Beta":
                        before_floating = bool(before.get("is_floating"))
                        after_floating = bool(after.get("is_floating"))
                        if before_floating != after_floating:
                            break
                    time.sleep(1)

                assert after is not None, after
                machine.log(f"niri Beta window after dispatch: {after}")
                assert after.get("title") == "Beta", after
                assert bool(before.get("is_floating")) != bool(after.get("is_floating")), (
                    before,
                    after,
                )

            machine.succeed(
                as_user(f"keymasq-listener-window-labctl --socket {listener_socket} quit")
            )

            with subtest("cursor position"):
                uses_slurp = "${expectedCompositor}" in ("wayland", "cosmic", "niri", "sway")
                explicit_cursor_dispatch = "${expectedCompositor}" in (
                    "gnome",
                    "hyprland",
                    "sway",
                )
                native_target_x = 160
                native_target_y = 120
                if uses_slurp:
                    # Slurp-based compositors need keymasqd uinput devices and a __slurp_trigger macro.
                    # Create a hardware config for the QEMU AT keyboard so keymasqd grabs it.
                    import base64
                    hw_toml = (
                        '[hardware]\n'
                        'vendor_id = "0001"\n'
                        'product_id = "0001"\n'
                        'name = "QEMU AT Keyboard"\n'
                        '\n'
                        '[[hardware.evdev.devices]]\n'
                        'path = "/dev/input/by-path/platform-i8042-serio-0-event-kbd"\n'
                        'type = "keyboard"\n'
                        'id = "kb"\n'
                        '\n'
                        '[[hardware.layout.buttons]]\n'
                        'id = "key_a"\n'
                        'label = "A"\n'
                        'evdev = "key_a"\n'
                    )
                    hw_dir = "/home/${vmUser}/.config/keymasq/hardware"
                    machine.succeed(as_user("mkdir -p " + hw_dir))
                    hw_b64 = base64.b64encode(hw_toml.encode()).decode()
                    machine.succeed(f"echo {hw_b64} | base64 -d > " + hw_dir + "/0001_0001.toml")
                    machine.succeed("chown ${vmUser}: " + hw_dir + "/0001_0001.toml")

                    # Create a profile that grabs all interfaces on this hardware.
                    profile_toml = (
                        '[profile]\n'
                        'name = "cursor-test"\n'
                        'enabled = true\n'
                        'is_permanent = true\n'
                        'created_at = "2026-01-01T00:00:00"\n'
                        '\n'
                        '[devices."0001:0001"]\n'
                        'always_grab_all = true\n'
                    )
                    prof_dir = "/home/${vmUser}/.config/keymasq/profiles"
                    machine.succeed(as_user("mkdir -p " + prof_dir))
                    prof_b64 = base64.b64encode(profile_toml.encode()).decode()
                    machine.succeed(f"echo {prof_b64} | base64 -d > " + prof_dir + "/cursor-test.toml")
                    machine.succeed("chown ${vmUser}: " + prof_dir + "/cursor-test.toml")

                    # Tell the session to reload configs and grab the device.
                    reeval = session_query("reevaluate_hardware")
                    machine.log(f"reevaluate_hardware: {reeval}")
                    assert reeval.get("status") == "ok", reeval

                    # Wait for the device grab to complete (uinput devices created).
                    time.sleep(2)

                    # Verify the device was grabbed by checking session journal.
                    wait_for_user_command(
                        "keymasqd grabbed device",
                        "journalctl --user -u keymasq-session.service --no-pager "
                        "| grep -F 'Grabbed device 0001:0001'",
                        timeout=30,
                    )

                    # keymasqd registers the internal __slurp_trigger macro at startup.
                    # Do not recreate it here; names starting with "__" are reserved.

                    # Give the compositor time to discover the new keymasq-mouse
                    # uinput device via libinput/udev before we query cursor position.
                    wait_for_command(
                        "keymasq-mouse uinput visible",
                        "ls /dev/input/by-id/ 2>/dev/null | grep -qF keymasq || "
                        "cat /proc/bus/input/devices | grep -qF keymasq-mouse",
                        timeout=15,
                    )
                    time.sleep(1)

                # Move cursor to a known position via QEMU tablet input.
                # Coordinates are in the usb-tablet range (0-32767) mapped to display pixels.
                machine.send_monitor_command("mouse_move 16384 12288 0")
                time.sleep(1)

                # Query cursor position.  Slurp-based compositors may need a
                # retry: the first attempt can fail when the compositor hasn't
                # fully registered the uinput mouse yet or when the layer
                # surface isn't ready before the macro click fires.
                cursor = None
                slurp_attempts = 3 if uses_slurp else 1
                for attempt in range(1, slurp_attempts + 1):
                    # Re-nudge the cursor before each attempt so the QEMU
                    # tablet position is fresh for the compositor.
                    if attempt > 1:
                        machine.log(f"Cursor position attempt {attempt}/{slurp_attempts}")
                        machine.send_monitor_command("mouse_move 16384 12288 0")
                        time.sleep(2)
                    cursor = session_query("get_cursor_position")
                    machine.log(f"get_cursor_position (attempt {attempt}): {cursor}")
                    if cursor.get("status") == "ok":
                        break

                assert cursor is not None and cursor.get("status") == "ok", (
                    f"cursor query failed after {slurp_attempts} attempts: {cursor}"
                )
                cx = cursor.get("x", 0)
                cy = cursor.get("y", 0)
                machine.log(f"Cursor at ({cx}, {cy})")
                assert isinstance(cx, int) and isinstance(cy, int), cursor
                # QEMU tablet-to-screen mapping varies across compositor/display setups.
                # Treat any non-negative, on-screen coordinate as a successful cursor read.
                assert cx >= 0, f"cursor x={cx} is negative"
                assert cy >= 0, f"cursor y={cy} is negative"
                assert cx < 4096, f"cursor x={cx} is implausibly large"
                assert cy < 4096, f"cursor y={cy} is implausibly large"

                if explicit_cursor_dispatch:
                    # Layer-shell feedback samples during the +1/-1 X nudge from
                    # __cursor_position_trigger, so it can read one pixel right.
                    tolerance = 1 if uses_slurp else 0

                    def cursor_at_target(payload: dict) -> bool:
                        return (
                            payload.get("status") == "ok"
                            and abs(payload.get("x", -99) - native_target_x) <= tolerance
                            and abs(payload.get("y", -99) - native_target_y) <= tolerance
                        )

                    dispatch = session_query_json(
                        "dispatch_compositor",
                        {
                            "compositor": "${expectedCompositor}",
                            "dispatcher": "set_cursor_position",
                            "args": f"{native_target_x} {native_target_y}",
                        },
                    )
                    machine.log(f"dispatch set_cursor_position: {dispatch}")
                    assert dispatch.get("status") == "ok", dispatch

                    moved = None
                    deadline = time.time() + 10
                    while time.time() < deadline:
                        moved = session_query("get_cursor_position")
                        machine.log(f"get_cursor_position after compositor set: {moved}")
                        if cursor_at_target(moved):
                            break
                        time.sleep(1)

                    assert moved is not None and cursor_at_target(moved), moved

                if "${expectedCompositor}" == "sway":
                    # Sway's "cursor set" is relative to the layout origin, but
                    # Keymasq uses global coordinates. Move the only output off
                    # (0, 0) so the two differ.
                    origin_x, origin_y = 400, 300
                    swaymsg(f"output '*' pos {origin_x} {origin_y}")
                    target_x = native_target_x + origin_x
                    target_y = native_target_y + origin_y

                    def cursor_at_offset_target(payload: dict) -> bool:
                        return (
                            payload.get("status") == "ok"
                            and abs(payload.get("x", -99) - target_x) <= 1
                            and abs(payload.get("y", -99) - target_y) <= 1
                        )

                    dispatch = dispatch_compositor(
                        "set_cursor_position", f"{target_x} {target_y}"
                    )
                    assert dispatch.get("status") == "ok", dispatch
                    moved = None
                    deadline = time.time() + 10
                    while time.time() < deadline:
                        moved = session_query("get_cursor_position")
                        machine.log(f"get_cursor_position with output at origin offset: {moved}")
                        if cursor_at_offset_target(moved):
                            break
                        time.sleep(1)
                    swaymsg("output '*' pos 0 0")
                    assert moved is not None and cursor_at_offset_target(moved), moved
      '';
    };

  gnomeModule = lib.mkMerge [
    (compositorVmLib.desktopModules.gnome {
      enableXserver = true;
      dconfExtensions = [ "gnome-bridge@keymasq.tools" ];
    })
    {
      systemd.user.services.keymasq-session = {
        wantedBy = lib.mkForce [ ];
        partOf = lib.mkForce [ ];
        after = lib.mkForce [ ];
      };

      services.gnome.gnome-initial-setup.enable = false;
    }
  ];

  kdeModule = compositorVmLib.desktopModules.kde { enableXserver = true; };
  hyprlandModule = compositorVmLib.desktopModules.hyprland { withUWSM = true; };
  xfceModule = compositorVmLib.desktopModules.xfce;
  cosmicModule = compositorVmLib.desktopModules.cosmic { };
  swayModule = compositorVmLib.desktopModules.sway;
  mangoModule = compositorVmLib.desktopModules.mango;
  niriModule = compositorVmLib.desktopModules.niri { };
  gamescopeModule = compositorVmLib.desktopModules.gamescope { };

in
{
  inherit listenerVmTools;

  checks = {
    listener-vm-gnome-bridge = mkDesktopTest {
      name = "listener-vm-gnome-bridge";
      expectedCompositor = "gnome";
      extraModule = gnomeModule;
      runListenerAssertions = false;
      memorySize = 4096;
      beforeDesktopScript = ''
        bridge_output = f"{runtime_dir}/gnome-bridge-probe.json"
        bridge_debug = f"{runtime_dir}/gnome-bridge-probe.debug"
        machine.succeed(
            as_user(
                f"rm -f {listener_socket} {runtime_dir}/keymasq/gnome-bridge.sock {bridge_output} {bridge_debug}"
            )
        )
        machine.succeed(
            as_user(
                "systemd-run --user --unit=gnome-bridge-probe "
                "${gnomeBridgeProbe}/bin/keymasq-gnome-bridge-probe "
                f"--socket {runtime_dir}/keymasq/gnome-bridge.sock "
                f"--output {bridge_output} "
                f"--debug-output {bridge_debug} "
                "--timeout 180 "
                "--require-focus"
            )
        )
      '';
      desktopReadyScript = ''
        wait_for_user_command("GNOME Shell process", "pgrep -u 1000 gnome-shell")
        wait_for_user_command("GNOME Wayland socket", f"test -S {runtime_dir}/wayland-0")
        wait_for_user_command(
            "GNOME bridge extension visible",
            "gnome-extensions info gnome-bridge@keymasq.tools >/dev/null",
        )
        machine.succeed(as_user("gnome-extensions enable gnome-bridge@keymasq.tools"))
        wait_for_user_command(
            "GNOME bridge extension enabled",
            "gnome-extensions list --enabled | grep -Fx gnome-bridge@keymasq.tools",
        )
      '';
      preflightScript = ''
        log_command_output(
            "gnome-bridge-probe status after launch",
            as_user("systemctl --user status gnome-bridge-probe.service --no-pager || true"),
        )
        log_command_output(
            "keymasq runtime dir after probe launch",
            as_user(f"ls -la {runtime_dir}/keymasq || true"),
        )
        log_command_output(
            "gnome-bridge-probe debug after launch",
            as_user(f"cat {bridge_debug} || true"),
        )
        machine.succeed(as_user("gnome-extensions disable gnome-bridge@keymasq.tools || true"))
        machine.succeed(as_user("gnome-extensions enable gnome-bridge@keymasq.tools"))
        wait_for_user_command("GNOME bridge probe output", f"test -f {bridge_output}")
        log_command_output(
            "gnome-bridge-probe debug",
            as_user(f"cat {bridge_debug} || true"),
        )
        bridge_result = machine.succeed(
            as_user("systemctl --user show gnome-bridge-probe.service --property=ExecMainStatus --value")
        ).strip()
        assert bridge_result == "0", bridge_result
        bridge_payload = json.loads(machine.succeed(as_user(f"cat {bridge_output}")))
        assert bridge_payload.get("hello") is True, bridge_payload
        assert bridge_payload.get("pointer") is not None, bridge_payload
        assert bridge_payload.get("focus_titles"), bridge_payload
      '';
    };

    listener-vm-gnome = mkDesktopTest {
      name = "listener-vm-gnome";
      expectedCompositor = "gnome";
      extraModule = gnomeModule;
      memorySize = 4096;
      desktopReadyScript = ''
        wait_for_user_command("GNOME Shell process", "pgrep -u 1000 gnome-shell")
        wait_for_user_command("GNOME Wayland socket", f"test -S {runtime_dir}/wayland-0")
        wait_for_user_command(
            "WAYLAND_DISPLAY in systemd user env",
            "systemctl --user show-environment | grep -q WAYLAND_DISPLAY",
        )
        wait_for_user_command(
            "GNOME bridge extension visible",
            "gnome-extensions info gnome-bridge@keymasq.tools >/dev/null",
        )
        machine.succeed(as_user("gnome-extensions enable gnome-bridge@keymasq.tools"))
        wait_for_user_command(
            "GNOME bridge extension enabled",
            "gnome-extensions list --enabled | grep -Fx gnome-bridge@keymasq.tools",
        )
      '';
    };

    listener-vm-kde = mkDesktopTest {
      name = "listener-vm-kde";
      expectedCompositor = "kde";
      extraModule = kdeModule;
      memorySize = 4096;
      desktopReadyScript = ''
        wait_for_command("kwin_wayland process", "pgrep -u ${toString vmUid} kwin_wayland")
        wait_for_command("plasmashell process", "pgrep -u ${toString vmUid} plasmashell")
      '';
    };

    listener-vm-hyprland = mkDesktopTest {
      name = "listener-vm-hyprland";
      expectedCompositor = "hyprland";
      extraModule = lib.mkMerge [
        hyprlandModule
        # fuzzel is a keyboard-exclusive layer-shell launcher for the focus check.
        { environment.systemPackages = [ pkgs.fuzzel ]; }
      ];
      memorySize = 3072;
      desktopReadyScript = ''
        wait_for_command("Hyprland process", "pgrep -u ${toString vmUid} Hyprland")
        wait_for_user_command(
            "Hyprland socket directory",
            "ls $XDG_RUNTIME_DIR/hypr/*/",
        )
        wait_for_user_command(
            "HYPRLAND_INSTANCE_SIGNATURE in systemd env",
            "systemctl --user show-environment | grep -q HYPRLAND_INSTANCE_SIGNATURE",
        )
      '';
    };

    listener-vm-xfce = mkDesktopTest {
      name = "listener-vm-xfce";
      expectedCompositor = "x11";
      extraModule = xfceModule;
      memorySize = 3072;
      desktopReadyScript = ''
        wait_for_command("xfwm4 process", "pgrep -u ${toString vmUid} xfwm4")
        wait_for_command("xfdesktop process", "pgrep -u ${toString vmUid} xfdesktop")
        wait_for_user_command("DISPLAY in environment", "test -n \"$DISPLAY\"")
        wait_for_user_command("X11 socket", "test -S /tmp/.X11-unix/X0")
      '';
    };

    listener-vm-cosmic = mkDesktopTest {
      name = "listener-vm-cosmic";
      expectedCompositor = "cosmic";
      extraModule = cosmicModule;
      memorySize = 4096;
      desktopReadyScript = ''
        wait_for_command("cosmic-comp process", "pgrep -u ${toString vmUid} cosmic-comp")
        wait_for_user_command(
            "Wayland socket",
            "ls $XDG_RUNTIME_DIR/wayland-*",
        )
        wait_for_user_command(
            "WAYLAND_DISPLAY in systemd user env",
            "systemctl --user show-environment | grep -q WAYLAND_DISPLAY",
        )
      '';
    };

    listener-vm-sway = mkDesktopTest {
      name = "listener-vm-sway";
      expectedCompositor = "sway";
      extraModule = lib.mkMerge [
        swayModule
        # fuzzel is a keyboard-exclusive layer-shell launcher for the focus check.
        { environment.systemPackages = [ pkgs.fuzzel ]; }
      ];
      memorySize = 3072;
      desktopReadyScript = ''
        wait_for_command("sway process", "pgrep -u ${toString vmUid} sway")
        wait_for_user_command(
            "Wayland socket",
            "ls $XDG_RUNTIME_DIR/wayland-*",
        )
        wait_for_user_command(
            "WAYLAND_DISPLAY in systemd user env",
            "systemctl --user show-environment | grep -q WAYLAND_DISPLAY",
        )
        wait_for_user_command(
            "SWAYSOCK in systemd user env",
            "systemctl --user show-environment | grep -q SWAYSOCK",
        )
      '';
    };

    listener-vm-mango = mkDesktopTest {
      name = "listener-vm-mango";
      expectedCompositor = "wayland";
      activationMethod = "mango";
      extraModule = mangoModule;
      memorySize = 3072;
      desktopReadyScript = ''
        wait_for_command("mango process", "pgrep -u ${toString vmUid} -x mango")
        wait_for_user_command(
            "Wayland socket",
            "ls $XDG_RUNTIME_DIR/wayland-*",
        )
        wait_for_user_command(
            "WAYLAND_DISPLAY in systemd user env",
            "systemctl --user show-environment | grep -q WAYLAND_DISPLAY",
        )
        wait_for_user_command(
            "MANGO_INSTANCE_SIGNATURE in systemd user env",
            "systemctl --user show-environment | grep -q MANGO_INSTANCE_SIGNATURE",
        )
      '';
    };

    listener-vm-niri = mkDesktopTest {
      name = "listener-vm-niri";
      expectedCompositor = "niri";
      activationMethod = "niri";
      extraModule = niriModule;
      memorySize = 3072;
      desktopReadyScript = ''
        wait_for_command("niri process", "pgrep -u ${toString vmUid} niri")
        wait_for_user_command(
            "Wayland socket",
            "ls $XDG_RUNTIME_DIR/wayland-*",
        )
        wait_for_user_command(
            "WAYLAND_DISPLAY in systemd user env",
            "systemctl --user show-environment | grep -q WAYLAND_DISPLAY",
        )
        wait_for_user_command(
            "NIRI_SOCKET in systemd user env",
            "systemctl --user show-environment | grep -q NIRI_SOCKET",
        )
        wait_for_user_command(
            "niri socket",
            'test -S "$(systemctl --user show-environment | sed -n "s/^NIRI_SOCKET=//p")"',
        )
      '';
    };

    listener-vm-gamescope = mkDesktopTest {
      name = "listener-vm-gamescope";
      expectedCompositor = "gamescope";
      extraModule = gamescopeModule;
      runListenerAssertions = false;
      memorySize = 3072;
      desktopReadyScript = ''
        wait_for_command("gamescope process", "pgrep -u ${toString vmUid} -f '/bin/gamescope '")
        wait_for_user_command(
            "gamescope-environment file",
            f"test -s {runtime_dir}/gamescope-environment",
        )
        wait_for_user_command("gamescope control Xwayland :0", "test -S /tmp/.X11-unix/X0")
        wait_for_user_command("gamescope game Xwayland :1", "test -S /tmp/.X11-unix/X1")
      '';
      preflightScript = ''
        gs_socket = f"{runtime_dir}/gamescope-lab.sock"

        def gs_lab(args: str) -> dict:
            raw = machine.succeed(as_user(f"keymasq-gamescope-lab --socket {gs_socket} {args}"))
            return json.loads(raw)

        def write_profile(filename: str, content: str) -> None:
            prof_dir = "/home/${vmUser}/.config/keymasq/profiles"
            machine.succeed(as_user(f"mkdir -p {prof_dir}"))
            encoded = base64.b64encode(content.encode()).decode()
            machine.succeed(f"echo {encoded} | base64 -d > {prof_dir}/{filename}")
            machine.succeed(f"chown ${vmUser}: {prof_dir}/{filename}")

        def active_profile_names() -> list[str]:
            payload = session_query("get_active_profiles")
            return list(payload.get("active_profiles", []))

        # Mirror SteamOS: DISPLAY and WAYLAND_DISPLAY are absent from systemd --user env.
        assert not user_env("DISPLAY"), user_env("DISPLAY")
        assert not user_env("WAYLAND_DISPLAY"), user_env("WAYLAND_DISPLAY")

        # Temporarily unset desktop markers so startup strictly exercises gamescope-environment discovery.
        saved_desktop_env = {
            var: user_env(var)
            for var in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
        }
        machine.succeed(
            as_user(
                "systemctl --user unset-environment "
                "XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP DESKTOP_SESSION"
            )
        )
        assert not user_env("XDG_CURRENT_DESKTOP"), user_env("XDG_CURRENT_DESKTOP")

        machine.succeed(as_user("systemctl --user stop keymasq-session.service || true"))
        machine.succeed(as_user("systemctl --user start keymasq-session.service"))
        wait_for_user_command(
            "keymasq-session user service",
            "systemctl --user is-active keymasq-session.service",
        )
        wait_for_user_socket(
            "keymasq-session socket",
            f"{runtime_dir}/keymasq/session.sock",
            "keymasq-session.service",
        )

        with subtest("listener starts via gamescope-environment"):
            wait_for_listener()
            comp = session_query("get_compositor")
            assert comp.get("compositor_id") == "gamescope", comp
            assert comp.get("listener_name") == "gamescope", comp
            assert "layer_focus" in (comp.get("capabilities") or []), comp

        restore_pairs = " ".join(
            f"{k}={v}" for k, v in saved_desktop_env.items() if v
        )
        if restore_pairs:
            machine.succeed(as_user(f"systemctl --user set-environment {restore_pairs}"))

        with subtest("multi-Xwayland window detection, switching, and profiles"):
            machine.succeed(as_user(f"rm -f {gs_socket}"))
            machine.succeed(
                as_user(
                    "systemd-run --user --unit=keymasq-gamescope-lab --collect "
                    f"keymasq-gamescope-lab --socket {gs_socket} serve"
                )
            )
            wait_for_user_socket(
                "gamescope lab socket",
                gs_socket,
                "keymasq-gamescope-lab.service",
                probe_cmd=f"keymasq-gamescope-lab --socket {gs_socket} ping >/dev/null",
            )

            gs_lab("start-steam")
            steam = wait_for_active_title("Steam Big Picture Mode")
            assert steam.get("class") == "steam", steam
            assert not steam.get("layer"), steam

            write_profile(
                "game-alpha.toml",
                '[profile]\n'
                'name = "game-alpha"\n'
                'enabled = true\n'
                'is_permanent = false\n'
                'created_at = "2026-01-01T00:00:00"\n'
                '\n'
                '[[profile.window_rules]]\n'
                'field = "class"\n'
                'pattern = "^steam_app_1001$"\n',
            )
            write_profile(
                "game-beta.toml",
                '[profile]\n'
                'name = "game-beta"\n'
                'enabled = true\n'
                'is_permanent = false\n'
                'created_at = "2026-01-01T00:00:01"\n'
                '\n'
                '[[profile.window_rules]]\n'
                'field = "class"\n'
                'pattern = "^steam_app_1002$"\n',
            )
            write_profile(
                "steam-overlay.toml",
                '[profile]\n'
                'name = "steam-overlay"\n'
                'enabled = true\n'
                'is_permanent = false\n'
                'created_at = "2026-01-01T00:00:02"\n'
                '\n'
                '[[profile.window_rules]]\n'
                'field = "layer"\n'
                'pattern = "^steam-overlay$"\n',
            )
            reloaded = session_query("reload")
            assert reloaded.get("status") == "ok", reloaded
            assert "game-alpha" not in active_profile_names()
            assert "game-beta" not in active_profile_names()

            gs_lab("open-game alpha 1001 Alpha")
            alpha = wait_for_active_title("Alpha")
            assert alpha.get("class") == "steam_app_1001", alpha
            wait_for_condition(
                "game-alpha profile active",
                lambda: "game-alpha" in active_profile_names(),
            )

            gs_lab("open-game beta 1002 Beta")
            beta = wait_for_active_title("Beta")
            assert beta.get("class") == "steam_app_1002", beta
            wait_for_condition(
                "game-beta active and game-alpha inactive",
                lambda: "game-beta" in active_profile_names()
                and "game-alpha" not in active_profile_names(),
            )

            gs_lab("focus-app 1001")
            wait_for_active_title("Alpha")
            wait_for_condition(
                "game-alpha active and game-beta inactive after focus switch",
                lambda: set(active_profile_names()) == {"Default", "game-alpha"},
            )

            gs_lab("retitle-game alpha AlphaRenamed")
            wait_for_active_title("AlphaRenamed")

            gs_lab("close-game alpha")
            wait_for_active_title("Beta")
            wait_for_condition(
                "game-beta active after closing alpha",
                lambda: set(active_profile_names()) == {"Default", "game-beta"},
            )

            mango = gs_lab("start-mango")
            assert mango.get("mapped") is True, mango
            time.sleep(0.5)
            beta_after_mango = session_query("get_active_window")
            assert beta_after_mango.get("class") == "steam_app_1002", beta_after_mango
            assert beta_after_mango.get("title") == "Beta", beta_after_mango
            assert not beta_after_mango.get("layer"), beta_after_mango
            assert set(active_profile_names()) == {"Default", "game-beta"}, active_profile_names()

        with subtest("overlay and OSK focus reset game profile to default"):
            gs_lab("set-overlay 1 1")
            wait_for_condition(
                "steam-overlay layer focused",
                lambda: session_query("get_active_window").get("layer") == "steam-overlay",
            )
            overlay_win = session_query("get_active_window")
            assert not overlay_win.get("class"), overlay_win
            assert not overlay_win.get("title"), overlay_win
            wait_for_condition(
                "steam-overlay profile active and game-beta paused",
                lambda: set(active_profile_names()) == {"Default", "steam-overlay"},
            )

            machine.succeed(as_user("systemctl --user restart keymasq-session.service"))
            wait_for_user_socket(
                "keymasq-session socket after restart",
                f"{runtime_dir}/keymasq/session.sock",
                "keymasq-session.service",
            )
            wait_for_listener()
            wait_for_condition(
                "steam-overlay still reported after session restart",
                lambda: session_query("get_active_window").get("layer") == "steam-overlay",
            )
            wait_for_condition(
                "steam-overlay profile still active after session restart",
                lambda: set(active_profile_names()) == {"Default", "steam-overlay"},
            )

            gs_lab("set-overlay 1 2")
            wait_for_condition(
                "steam-osk layer focused",
                lambda: session_query("get_active_window").get("layer") == "steam-osk",
            )
            osk_win = session_query("get_active_window")
            assert not osk_win.get("class"), osk_win
            assert not osk_win.get("title"), osk_win
            wait_for_condition(
                "OSK resets conditional profiles to Default",
                lambda: active_profile_names() == ["Default"],
            )

            machine.succeed(as_user("systemctl --user restart keymasq-session.service"))
            wait_for_user_socket(
                "keymasq-session socket after OSK restart",
                f"{runtime_dir}/keymasq/session.sock",
                "keymasq-session.service",
            )
            wait_for_listener()
            wait_for_condition(
                "steam-osk still reported after session restart",
                lambda: session_query("get_active_window").get("layer") == "steam-osk",
            )
            wait_for_condition(
                "Default stays active across OSK session restart",
                lambda: active_profile_names() == ["Default"],
            )

            gs_lab("set-overlay 0 0")
            beta_back = wait_for_active_title("Beta")
            assert beta_back.get("class") == "steam_app_1002", beta_back
            assert not beta_back.get("layer"), beta_back
            wait_for_condition(
                "game-beta reactivated after overlay closed",
                lambda: set(active_profile_names()) == {"Default", "game-beta"},
            )

        with subtest("cursor position across Xwayland displays"):
            gs_lab("warp-pointer :1 320 240")
            wait_for_condition(
                "cursor read from game Xwayland :1",
                lambda: (
                    session_query("get_cursor_position").get("x") == 320
                    and session_query("get_cursor_position").get("y") == 240
                ),
            )

            gs_lab("set-overlay 1 1")
            wait_for_condition(
                "steam-overlay active for cursor switch",
                lambda: session_query("get_active_window").get("layer") == "steam-overlay",
            )
            wait_for_condition(
                "gamescope switched mouse focus to overlay Xwayland :0",
                lambda: gs_lab("debug-state").get("mouse_focus_display") == ":0",
            )
            gs_lab("warp-pointer :0 900 500")
            machine.log(f"gamescope debug_state during overlay: {gs_lab('debug-state')}")
            machine.log(
                f"cursor_position during overlay: {session_query('get_cursor_position')}"
            )
            wait_for_condition(
                "cursor read from overlay Xwayland :0",
                lambda: (
                    session_query("get_cursor_position").get("x") == 900
                    and session_query("get_cursor_position").get("y") == 500
                ),
            )

            gs_lab("set-overlay 0 0")
            wait_for_active_title("Beta")
            gs_lab("close-game beta")
            wait_for_active_title("Steam Big Picture Mode")
            gs_lab("quit")
      '';
    };

  };
}
