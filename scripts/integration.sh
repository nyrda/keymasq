#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

SYSTEM="x86_64-linux"

DAEMON_SESSION_TEST_ENTRY="daemon-session|daemon-session-integration-test|daemon/session runtime integration suite|daemon-session-integration"
MASKING_RECOVERY_TEST_ENTRY="masking-recovery|masking-recovery-test|hardware masking crash, watchdog, and reboot recovery|"
MASKING_BEHAVIOR_TEST_ENTRY="masking-behavior|masking-behavior-test|hardware masking confirmation, reconnect, profiles, and saved choices|"
LISTENER_TEST_ENTRIES=(
  "gnome-bridge|listener-vm-gnome-bridge|GNOME Shell bridge listener preflight|"
  "gnome|listener-vm-gnome|GNOME listener|"
  "kde|listener-vm-kde|KDE Plasma listener|plasma"
  "hyprland|listener-vm-hyprland|Hyprland listener|"
  "niri|listener-vm-niri|Niri listener|"
  "xfce|listener-vm-xfce|X11/XFCE listener|x11"
  "cosmic|listener-vm-cosmic|COSMIC listener|"
  "sway|listener-vm-sway|Sway listener|"
  "mango|listener-vm-mango|generic wlroots listener (Mango)|wayland wlroots"
  "gamescope|listener-vm-gamescope|Gamescope listener|steamos"
)
INTEGRATION_TEST_ENTRIES=(
  "$DAEMON_SESSION_TEST_ENTRY"
  "$MASKING_RECOVERY_TEST_ENTRY"
  "$MASKING_BEHAVIOR_TEST_ENTRY"
  "${LISTENER_TEST_ENTRIES[@]}"
)

print_test_entry() {
  local entry="$1"
  local name check_name description aliases
  IFS='|' read -r name check_name description aliases <<< "$entry"
  printf '  %-15s %s\n' "$name" "$description"
}

print_test_names() {
  local entry
  local name check_name description aliases
  for entry in "$@"; do
    IFS='|' read -r name check_name description aliases <<< "$entry"
    printf '%s\n' "$name"
  done
}

usage() {
  cat <<'EOF'
Usage: ./scripts/integration.sh [test ...]

Runs Keymasq NixOS VM integration checks through nix build.
Each selected check is rebuilt, so cached store results are not treated as a
test execution. Nix keeps successful VM build logs out of the console.

Tests:
EOF
  for entry in "${INTEGRATION_TEST_ENTRIES[@]}"; do
    print_test_entry "$entry"
  done
  cat <<'EOF'
  listeners       all listener VM tests
  all             daemon-session, both masking suites, and all listener VM tests

Options:
  -s, --scenario NAME[,NAME]  Run selected daemon-session scenario keys
  -r, --repeat N              Repeat selected integration checks N times
  -p, --python VERSION        Run Keymasq on this Python version, such as 3.15
                              (default: the default version in nixpkgs)

Examples:
  ./scripts/integration.sh cosmic
  ./scripts/integration.sh daemon-session
  ./scripts/integration.sh daemon-session --scenario hotplug-replug
  ./scripts/integration.sh --scenario profile-lifetime-direct-actions --repeat 10
  ./scripts/integration.sh cosmic --repeat 3
  ./scripts/integration.sh listeners
  ./scripts/integration.sh all --python 3.15

Use path: flake references so newly added or uncommitted VM files are included.
EOF
}

check_name_for_test() {
  local requested="$1"
  local entry
  local name check_name description aliases alias

  for entry in "${INTEGRATION_TEST_ENTRIES[@]}"; do
    IFS='|' read -r name check_name description aliases <<< "$entry"
    if [[ "$requested" == "$name" || "$requested" == "$check_name" ]]; then
      printf '%s\n' "$check_name"
      return 0
    fi
    for alias in $aliases; do
      if [[ "$requested" == "$alias" ]]; then
        printf '%s\n' "$check_name"
        return 0
      fi
    done
  done

  return 1
}

expand_group() {
  case "$1" in
    listeners)
      print_test_names "${LISTENER_TEST_ENTRIES[@]}"
      ;;
    all)
      print_test_names "$DAEMON_SESSION_TEST_ENTRY" "$MASKING_RECOVERY_TEST_ENTRY" "$MASKING_BEHAVIOR_TEST_ENTRY" "${LISTENER_TEST_ENTRIES[@]}"
      ;;
    *)
      printf '%s\n' "$1"
      ;;
  esac
}

append_scenario_filter() {
  local value="$1"
  local normalized
  normalized="${value//_/-}"
  normalized="${normalized,,}"
  if [[ ! "$normalized" =~ ^[a-z0-9_.-]+(,[a-z0-9_.-]+)*$ ]]; then
    echo "Invalid scenario filter: $value" >&2
    echo "Use scenario keys such as: hotplug-replug,profile-lifetime-direct-actions" >&2
    exit 1
  fi
  if [[ -n "$scenario_filter" ]]; then
    scenario_filter="${scenario_filter},${normalized}"
  else
    scenario_filter="$normalized"
  fi
}

set_repeat_count() {
  local value="$1"
  if [[ ! "$value" =~ ^[1-9][0-9]*$ ]]; then
    echo "Invalid repeat count: $value" >&2
    exit 1
  fi
  repeat_count="$value"
}

set_python_version() {
  local value="$1"
  if [[ ! "$value" =~ ^3\.[0-9]+$ ]]; then
    echo "Invalid Python version: $value" >&2
    echo "Use a version such as: 3.15" >&2
    exit 1
  fi
  python_version="$value"
}

run_check() {
  local target="$1"
  shift
  local nix_args=("$@")
  local log_file
  local status

  log_file="$(mktemp)"
  exec 3>&1
  set +e
  # A pipeline, unlike a process substitution, finishes writing the log before the grep below.
  nix build --no-link --rebuild \
    "${nix_args[@]}" "$target" 2>&1 1>&3 3>&- | tee "$log_file" >&2
  status=${PIPESTATUS[0]}
  set -e
  exec 3>&-

  if [[ "$status" -eq 0 ]]; then
    rm -f "$log_file"
    return
  fi

  if grep -q "not valid, so checking is not possible" "$log_file"; then
    rm -f "$log_file"
    nix build --no-link "${nix_args[@]}" "$target"
    return
  fi

  rm -f "$log_file"
  return "$status"
}

if [[ $# -eq 0 ]]; then
  usage
  exit 0
fi

scenario_filter=""
repeat_count=""
python_version=""
raw_tests=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help|help|list|--list)
      usage
      exit 0
      ;;
    -s|--scenario)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for $1" >&2
        exit 1
      fi
      shift
      append_scenario_filter "$1"
      ;;
    --scenario=*)
      append_scenario_filter "${1#*=}"
      ;;
    -r|--repeat)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for $1" >&2
        exit 1
      fi
      shift
      set_repeat_count "$1"
      ;;
    --repeat=*)
      set_repeat_count "${1#*=}"
      ;;
    -p|--python)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for $1" >&2
        exit 1
      fi
      shift
      set_python_version "$1"
      ;;
    --python=*)
      set_python_version "${1#*=}"
      ;;
    *)
      raw_tests+=("$1")
      ;;
  esac
  shift
done

if [[ ",${scenario_filter}," == *",macro-recording-disabled-by-policy,"* ]]; then
  echo "macro-recording-disabled-by-policy needs a policy that disables macro recording." >&2
  echo "It runs at the end of the full suite: ./scripts/integration.sh daemon-session" >&2
  exit 1
fi

tests=()
if [[ ${#raw_tests[@]} -eq 0 && (-n "$scenario_filter" || -n "$repeat_count") ]]; then
  raw_tests=(daemon-session)
fi

for arg in "${raw_tests[@]}"; do
  while IFS= read -r expanded; do
    [[ -n "$expanded" ]] || continue
    tests+=("$expanded")
  done < <(expand_group "$arg")
done

resolved_tests=()
resolved_checks=()
for test in "${tests[@]}"; do
  if ! check_name="$(check_name_for_test "$test")"; then
    echo "Unknown integration test: $test" >&2
    echo >&2
    usage >&2
    exit 1
  fi

  if [[ -n "$scenario_filter" && "$check_name" != "daemon-session-integration-test" ]]; then
    echo "Scenario selection is only supported for daemon-session tests" >&2
    exit 1
  fi

  resolved_tests+=("$test")
  resolved_checks+=("$check_name")
done

for index in "${!resolved_tests[@]}"; do
  test="${resolved_tests[$index]}"
  check_name="${resolved_checks[$index]}"

  nix_args=()
  run_count="${repeat_count:-1}"
  selected_daemon_check=0
  if [[ "$check_name" == "daemon-session-integration-test" && (-n "$scenario_filter" || -n "$repeat_count") ]]; then
    check_name="daemon-session-selected-integration-test"
    selected_daemon_check=1
    nix_args+=(--impure)
  fi

  target="path:.#checks.${SYSTEM}.${check_name}"
  if [[ -n "$python_version" ]]; then
    target="path:.#legacyPackages.${SYSTEM}.integrationChecks.python${python_version//./}.${check_name}"
  fi
  if [[ "$selected_daemon_check" == "1" ]]; then
    echo "integration: ${test} scenarios=${scenario_filter:-all} repeat=${run_count} -> ${target}"
    (
      export KEYMASQ_INTEGRATION_SCENARIOS="$scenario_filter"
      export KEYMASQ_INTEGRATION_REPEAT="${repeat_count:-$run_count}"
      run_check "$target" "${nix_args[@]}"
    )
  else
    for iteration in $(seq 1 "$run_count"); do
      if [[ "$run_count" -gt 1 ]]; then
        echo "integration: ${test} repeat ${iteration}/${run_count} -> ${target}"
      else
        echo "integration: ${test} -> ${target}"
      fi
      run_check "$target"
    done
  fi
done
