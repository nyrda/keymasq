{
  description = "Keymasq - customize and remap keyboards, mice, and game controllers";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      supportedSystems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = lib.genAttrs supportedSystems;
      mkPkgs = system: import nixpkgs { inherit system; };
      sourceRoot = ./.;
      mkCleanSrc = pkgs:
        pkgs.lib.cleanSourceWith {
          src = sourceRoot;
          filter =
            path: type:
            let
              pathStr = toString path;
              rootStr = toString sourceRoot;
              rel =
                if pathStr == rootStr then
                  ""
                else
                  pkgs.lib.removePrefix "${rootStr}/" pathStr;
              base = builtins.baseNameOf pathStr;
            in
            !(
              pkgs.lib.hasPrefix "build/" rel
              || pkgs.lib.hasPrefix "dist/" rel
              || pkgs.lib.hasPrefix "pkg/" rel
              || rel == "docs/assets/screenshots"
              || pkgs.lib.hasPrefix "docs/assets/screenshots/" rel
              || pkgs.lib.hasPrefix ".venv/" rel
              || pkgs.lib.hasPrefix ".pytest_cache/" rel
              || pkgs.lib.hasPrefix ".ruff_cache/" rel
              || pkgs.lib.hasPrefix ".mypy_cache/" rel
              || base == "__pycache__"
              || pkgs.lib.hasSuffix ".pyc" base
            );
        };
      mkPackage =
        pkgs: runtimePython:
        let
          runtimePythonPackages = runtimePython.pkgs;
        in
        runtimePythonPackages.buildPythonPackage {
          pname = "keymasq";
          version = "0.22.0";
          pyproject = true;

          src = mkCleanSrc pkgs;

          postPatch = ''
            cat > keymasq/common/build_paths.py <<EOF
            SLURP_PATH = "${pkgs.slurp}/bin/slurp"
            LIBXKBCOMMON_PATH = "${pkgs.libxkbcommon}/lib/libxkbcommon.so.0"
            MASKING_COMMAND_PATHS = {
                "udevadm": "${pkgs.systemd}/bin/udevadm",
                "systemctl": "${pkgs.systemd}/bin/systemctl",
                "getfacl": "${pkgs.acl}/bin/getfacl",
                "setfacl": "${pkgs.acl}/bin/setfacl",
                "chmod": "${pkgs.coreutils}/bin/chmod",
            }
            EOF
          '';

          preFixup = ''
            gappsWrapperArgs+=(
              --prefix XDG_DATA_DIRS : "${pkgs.adwaita-icon-theme}/share:${pkgs.hicolor-icon-theme}/share"
              --prefix PATH : "/run/wrappers/bin"
            )
          '';

          nativeBuildInputs = [
            runtimePythonPackages.setuptools
            runtimePythonPackages.wheel
            pkgs.gobject-introspection
            pkgs.makeWrapper
            pkgs.wrapGAppsHook4
          ];

          buildInputs = [
            pkgs.gtk4
            pkgs.libadwaita
            pkgs.libxkbcommon
            pkgs.adwaita-icon-theme
            pkgs.hicolor-icon-theme
          ];

          propagatedBuildInputs = with runtimePythonPackages; [
            evdev
            tomli-w
            dbus-fast
            uvloop
            xlib
            pygobject3
          ];

          postInstall = ''
            install -Dm644 $src/assets/tools.keymasq.keymasq.desktop $out/share/applications/tools.keymasq.keymasq.desktop
            install -Dm644 $src/assets/tools.keymasq.keymasq.metainfo.xml $out/share/metainfo/tools.keymasq.keymasq.metainfo.xml
            install -Dm644 $src/assets/tools.keymasq.keymasq.svg $out/share/icons/hicolor/scalable/apps/tools.keymasq.keymasq.svg
            install -Dm644 $src/udev/91-keymasq-acl.rules $out/lib/udev/rules.d/91-keymasq-acl.rules
            install -Dm644 $src/udev/99-keymasq-hide-grabbed.rules $out/lib/udev/rules.d/99-keymasq-hide-grabbed.rules
            substituteInPlace $out/lib/udev/rules.d/91-keymasq-acl.rules \
              --replace-fail /usr/bin/setfacl ${pkgs.acl}/bin/setfacl
            substituteInPlace $out/lib/udev/rules.d/99-keymasq-hide-grabbed.rules \
              --replace-fail /usr/bin/setfacl ${pkgs.acl}/bin/setfacl \
              --replace-fail /usr/bin/chmod ${pkgs.coreutils}/bin/chmod
            for icon in $src/assets/icons/tools.keymasq.keymasq-*.png; do
              size=''${icon##*-}
              size=''${size%.png}
              install -Dm644 "$icon" "$out/share/icons/hicolor/$size"x"$size"/apps/tools.keymasq.keymasq.png
            done
          '';

          meta = {
            description = "Customize and remap keyboards, mice, and game controllers";
            homepage = "https://keymasq.tools";
            changelog = "https://github.com/nyrda/keymasq/blob/master/CHANGELOG.md";
            sourceProvenance = [ lib.sourceTypes.fromSource ];
            platforms = lib.platforms.linux;
            license = lib.licenses.mit;
            maintainers = [
              {
                name = "nyrda";
                email = "nyrda@keymasq.tools";
                github = "nyrda";
              }
            ];
            mainProgram = "keymasq";
          };
        };
      packagesFor = forAllSystems (
        system:
        let
          pkgs = mkPkgs system;
        in
        {
          default = mkPackage pkgs pkgs.python3;
        }
      );
      listenerVmMatrixFor =
        keymasqPackage:
        let
          pkgs = mkPkgs "x86_64-linux";
          compositorVmLib = self.lib.compositorVmLib { inherit pkgs; };
        in
        import ./nix/listener-vm-matrix.nix {
          inherit pkgs compositorVmLib keymasqPackage;
          system = "x86_64-linux";
          keymasqModule = self.nixosModules.default;
        };
      # Every VM suite that runs the Nix package, on one Python version.
      integrationChecksFor =
        python:
        let
          pkgs = mkPkgs "x86_64-linux";
          system = "x86_64-linux";
          keymasqPackage = mkPackage pkgs python;
          keymasqModule = self.nixosModules.default;
        in
        (listenerVmMatrixFor keymasqPackage).checks
        // (import ./nix/pytest-vm.nix {
          inherit pkgs python system keymasqPackage keymasqModule;
          source = mkCleanSrc pkgs;
        }).checks
        // (import ./nix/daemon-session-integration-test.nix {
          inherit pkgs python system keymasqPackage keymasqModule;
        }).checks
        // {
          masking-recovery-test = import ./nix/masking-recovery-test.nix {
            inherit pkgs python keymasqPackage keymasqModule;
          };
          masking-behavior-test = import ./nix/masking-behavior-test.nix {
            inherit pkgs python keymasqPackage keymasqModule;
          };
        };
      appimageTestArtifact = builtins.getEnv "KEYMASQ_APPIMAGE_TEST_ARTIFACT";
      appimageIntegrationChecks =
        if appimageTestArtifact == "" then
          { checks = { }; }
        else
          let
            pkgs = mkPkgs "x86_64-linux";
            appimageArtifact = builtins.path {
              path = appimageTestArtifact;
              name = "Keymasq-under-test.AppImage";
            };
          in
          {
            checks.appimage-brotway-integration-test = import ./nix/appimage-brotway-integration-test.nix {
              inherit pkgs appimageArtifact;
            };
            checks.appimage-upgrade-integration-test = import ./nix/appimage-upgrade-integration-test.nix {
              inherit pkgs appimageArtifact;
            };
          };
      docshotVm =
        let
          pkgs = mkPkgs "x86_64-linux";
        in
        import ./nix/docshot-vm.nix {
          inherit pkgs;
          system = "x86_64-linux";
          keymasqPackage = packagesFor.x86_64-linux.default;
          keymasqModule = self.nixosModules.default;
        };
    in
    {
      packages = lib.recursiveUpdate packagesFor {
        x86_64-linux = {
          listener-vm-tools =
            (listenerVmMatrixFor packagesFor.x86_64-linux.default).listenerVmTools;
          docshot-tools = docshotVm.docshotTools;
          docshots = docshotVm.docshots;
          docshots-light = docshotVm.docshotsLight;
          docshots-all = docshotVm.docshotsAll;
        };
      };

      apps = forAllSystems (system: {
        default = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/keymasq";
        };
      });

      lib.compositorVmLib = { pkgs }: import ./nix/compositor-vm-lib.nix { inherit pkgs; };

      checks = {
        x86_64-linux =
          integrationChecksFor (mkPkgs "x86_64-linux").python3
          // appimageIntegrationChecks.checks
          // docshotVm.checks;
      };

      # Not under checks, so that `nix flake check` runs each VM suite only once.
      legacyPackages.x86_64-linux.integrationChecks = lib.genAttrs [
        "python313"
        "python314"
        "python315"
      ] (name: integrationChecksFor (mkPkgs "x86_64-linux").${name});

      nixosModules.default = { config, lib, pkgs, ... }:
        let
          cfg = config.services.keymasq;
          tomlFormat = pkgs.formats.toml { };
          defaultPackage =
            self.packages.${pkgs.stdenv.hostPlatform.system}.default
              or (throw "Keymasq does not provide a package for ${pkgs.stdenv.hostPlatform.system}");
        in
        {
          options.services.keymasq = {
            enable = lib.mkEnableOption "Keymasq key remapping daemon";

            package = lib.mkOption {
              type = lib.types.package;
              default = defaultPackage;
              defaultText = lib.literalExpression "self.packages.${pkgs.stdenv.hostPlatform.system}.default";
              description = "Keymasq package to use for the daemon, session service, and optional CLI/GUI install.";
            };

            installPackage = lib.mkEnableOption "install the Keymasq package into environment.systemPackages";

            securityConfig = lib.mkOption {
              type = lib.types.attrs;
              default = {
                daemon_allowed_uids = [ ];
                session_allowed_uids = [ ];
                macro.exec_timeout_max_ms = 30000;
                gui = {
                  emergency_cancel_combo_enabled = true;
                };
                recording_guard = {
                  macro_recording_allowed = true;
                };
              };
              description = "Security policy configuration (rendered to /etc/keymasq/security.toml)";
            };
          };

          config = lib.mkIf cfg.enable {
            users.users.keymasq = {
              isSystemUser = true;
              group = "keymasq";
              description = "Keymasq daemon user";
            };
            users.groups.keymasq = { };

            environment.etc."keymasq/security.toml".source =
              tomlFormat.generate "keymasq-security.toml" cfg.securityConfig;

            systemd.tmpfiles.rules = [
              "d /run/keymasq 0755 keymasq keymasq -"
              "d /var/lib/keymasq 0750 keymasq keymasq -"
              # Repair state left by an older keymasq UID. The d line above
              # fixes only the top directory, so StateDirectory= skips its chown.
              "Z /var/lib/keymasq - keymasq keymasq -"
              "d /run/udev/rules.d 0755 root root -"
            ];

            services.udev.packages = [ cfg.package ];
            security.polkit.enable = true;
            security.polkit.extraConfig = builtins.readFile ./polkit/49-keymasq-hardware.rules;

            systemd.services.keymasqd = {
              description = "Keymasq Input Remapping Daemon";
              path = [ pkgs.systemd pkgs.acl pkgs.coreutils ];
              wantedBy = [ "multi-user.target" ];
              # DeviceAllow=char-hidraw resolves at unit start; load hid (which
              # owns the hidraw major) first so later controllers stay reachable.
              after = [
                "systemd-udevd.service"
                "systemd-udev-trigger.service"
                "modprobe@hid.service"
              ];
              wants = [
                "systemd-udev-trigger.service"
                "modprobe@hid.service"
              ];
              restartTriggers = [ cfg.package ];
              serviceConfig = {
                Type = "notify";
                WatchdogSec = 20;
                WatchdogSignal = "SIGKILL";
                TimeoutStopSec = 20;
                # Let the daemon await its hardware-job clients during graceful shutdown.
                KillMode = "mixed";
                User = "keymasq";
                Group = "keymasq";
                SupplementaryGroups = [ "input" ];
                Nice = -5;
                ExecStartPre = [
                  "+${cfg.package}/bin/keymasq-helper recover-hardware"
                  "+${pkgs.systemd}/bin/udevadm trigger --subsystem-match=hidraw --action=change"
                  "-+${pkgs.systemd}/bin/udevadm settle --timeout=30"
                  "+${pkgs.acl}/bin/setfacl -m u:keymasq:rw /dev/uinput"
                  "+${pkgs.bash}/bin/sh -c 'for p in /dev/input/event*; do [ -e \"$p\" ] && ${pkgs.acl}/bin/setfacl -m u:keymasq:rw \"$p\"; done'"
                ];
                ExecStart = "${cfg.package}/bin/keymasqd";
                ExecStopPost = "+${cfg.package}/bin/keymasq-helper recover-hardware";
                Restart = "on-failure";
                RestartSec = 5;
                NoNewPrivileges = true;
                # keymasqd holds no capabilities. Device access comes from the
                # ACLs granted above and by the udev rules; source hiding runs
                # its udev triggers as bounded keymasq-hardware@ root jobs. Do
                # not add capabilities in any variant; see docs/security.md.
                CapabilityBoundingSet = "";
                DevicePolicy = "closed";
                DeviceAllow = [
                  "char-input rw"
                  "/dev/uinput rw"
                  "char-hidraw r"
                ];
                ProtectSystem = "strict";
                ProtectHome = true;
                ProtectKernelTunables = true;
                PrivateTmp = true;
                RuntimeDirectory = "keymasq";
                RuntimeDirectoryMode = "0755";
                StateDirectory = "keymasq";
                StateDirectoryMode = "0750";
                ReadWritePaths = [ "/run/keymasq" "/var/lib/keymasq" ];
              };
            };

            systemd.services."keymasq-hardware@" = {
              description = "Keymasq privileged hardware operation";
              path = [ pkgs.systemd pkgs.acl pkgs.coreutils ];
              restartTriggers = [ cfg.package ];
              serviceConfig = {
                Type = "oneshot";
                ExecStart = "${cfg.package}/bin/keymasq-helper hardware-operation %i";
                TimeoutStartSec = 60;
                TimeoutStopSec = 2;
                User = "root";
                NoNewPrivileges = true;
                # CAP_SYS_PTRACE permits /proc/*/fd inspection to detect and verify USB handle revocation.
                # CAP_BPF and CAP_PERFMON load the bundled HID-BPF programs of native input drivers.
                CapabilityBoundingSet = [
                  "CAP_DAC_OVERRIDE"
                  "CAP_CHOWN"
                  "CAP_FOWNER"
                  "CAP_SYS_PTRACE"
                  "CAP_BPF"
                  "CAP_PERFMON"
                ];
                ProtectSystem = "strict";
                ProtectHome = true;
                PrivateTmp = true;
                RestrictAddressFamilies = [ "AF_UNIX" "AF_NETLINK" ];
                RuntimeDirectory = "keymasq-masking";
                RuntimeDirectoryMode = "0755";
                RuntimeDirectoryPreserve = "yes";
                StateDirectory = "keymasq-masking";
                StateDirectoryMode = "0755";
                # RuntimeDirectory and StateDirectory already permit writes
                # to the helper's own records. Each job opens a fresh request.
                ReadWritePaths = [
                  "/run/keymasq/hardware-requests"
                  "/run/udev/rules.d"
                  # Recovery removes existing legacy evdev hiding markers.
                  # Missing marker directories require no cleanup.
                  "-/run/keymasq/hidden"
                  "-/run/keymasq/hidden-hardware"
                ];
              };
            };

            systemd.user.services.keymasq-session = {
              description = "Keymasq Session Manager";
              partOf = [ "graphical-session.target" ];
              wantedBy = [ "graphical-session.target" ];
              after = [ "graphical-session.target" ];
              restartTriggers = [ cfg.package ];
              enableDefaultPath = false;
              serviceConfig = {
                Type = "simple";
                Environment = [ "KEYMASQ_SESSION_RESTART_ON_DAEMON_DISCONNECT=1" ];
                ExecStart = "${cfg.package}/bin/keymasq-session";
                Restart = "on-failure";
                RestartSec = 3;
              };
            };

            environment.systemPackages = lib.mkIf cfg.installPackage [ cfg.package ];
          };
        };

      devShells = forAllSystems (
        system:
        let
          pkgs = mkPkgs system;
          # The oldest supported Python version.
          devPython = pkgs.python313;
          # The newest supported Python version.
          newestPython = pkgs.python315;
          mkTestPythonFor =
            python: extraPackages:
            python.withPackages (
              ps: [
                ps.dbus-fast
                ps.evdev
                ps.tomli-w
                ps.uvloop
                ps.xlib
                ps.pytest
                ps.pytest-asyncio
                ps.pytest-cov
                ps.pytest-xdist
              ] ++ extraPackages
            );
          mkTestPython = mkTestPythonFor devPython;
          mkCiShell =
            python:
            pkgs.mkShell {
              # Type macros read keyboard layouts through libxkbcommon; the
              # dynamic loader cannot find Nix store libraries by name.
              KEYMASQ_LIBXKBCOMMON_PATH = "${pkgs.libxkbcommon}/lib/libxkbcommon.so.0";
              packages = [
                (mkTestPythonFor python [ ])
                pkgs.acl
                pkgs.systemd
                # The job sandbox test replaces /run, which holds the NixOS mount wrapper.
                pkgs.util-linux
              ];
            };
          mkCiGuiShell =
            python:
            pkgs.mkShell {
              # Point gdk-pixbuf at the librsvg loaders cache so SVG icons
              # (Adwaita theme, GTK4 assets) render correctly inside the
              # dev shell — matches what wrapGAppsHook4 does for the
              # installed package.
              GDK_PIXBUF_MODULE_FILE = "${pkgs.librsvg}/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache";
              # Type macros read keyboard layouts through libxkbcommon; the
              # dynamic loader cannot find Nix store libraries by name.
              KEYMASQ_LIBXKBCOMMON_PATH = "${pkgs.libxkbcommon}/lib/libxkbcommon.so.0";

              packages = [
                (mkTestPythonFor python [ python.pkgs.pygobject3 ])
                pkgs.acl
                pkgs.systemd
                # The job sandbox test replaces /run, which holds the NixOS mount wrapper.
                pkgs.util-linux
                pkgs.gobject-introspection
                pkgs.gtk4
                pkgs.libadwaita
                pkgs.librsvg
                pkgs.adwaita-icon-theme
                pkgs.basedpyright
                pkgs.hicolor-icon-theme
                pkgs.stylelint
                pkgs.xorgserver
              ];
            };
        in
        {
          ci = mkCiShell devPython;
          ci-newest-python = mkCiShell newestPython;

          ci-typecheck = pkgs.mkShell {
            packages = [
              (mkTestPython [ devPython.pkgs.pygobject3 ])
              pkgs.basedpyright
            ];
          };

          ci-gui = mkCiGuiShell devPython;
          ci-gui-newest-python = mkCiGuiShell newestPython;

          default = pkgs.mkShell {
            # Point gdk-pixbuf at the librsvg loaders cache so SVG icons
            # (Adwaita theme, GTK4 assets) render correctly inside the
            # dev shell — matches what wrapGAppsHook4 does for the
            # installed package.
            GDK_PIXBUF_MODULE_FILE = "${pkgs.librsvg}/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache";
            # Type macros read keyboard layouts through libxkbcommon; the
            # dynamic loader cannot find Nix store libraries by name.
            KEYMASQ_LIBXKBCOMMON_PATH = "${pkgs.libxkbcommon}/lib/libxkbcommon.so.0";

            packages = [
              (devPython.withPackages (ps: with ps; [
                build
                installer
                setuptools
                wheel
                pip
                dbus-fast
                evdev
                tomli-w
                uvloop
                pygobject3
                xlib
                pytest
                pytest-asyncio
                pytest-cov
                # Docs site (mkdocs + Material theme). mkdocs-material
                # pulls in mkdocs, pymdown-extensions, and pygments as
                # transitive deps.
                mkdocs-material
              ]))
              pkgs.acl
              pkgs.systemd
              pkgs.gobject-introspection
              pkgs.gtk4
              pkgs.libadwaita
              pkgs.librsvg
              pkgs.adwaita-icon-theme
              pkgs.hicolor-icon-theme
              pkgs.git
              pkgs.tmux
              pkgs.fzf
              pkgs.util-linux # flock for serializing dev workspace controls
              pkgs.openssh
              pkgs.gnupg
              pkgs.rpm
              devPython.pkgs.mypy
              pkgs.ruff
              pkgs.basedpyright
              pkgs.stylelint
              pkgs.dpkg
              pkgs.nodejs
              pkgs.cloc
              pkgs.glow
              pkgs.slurp
              pkgs.pv
              # GitHub Actions
              pkgs.gh           # GitHub CLI - manage workflows, PRs, releases
              pkgs.act          # run GitHub Actions locally
              pkgs.actionlint   # lint workflow YAML files
            ];
          };
        }
      );
    };
}
