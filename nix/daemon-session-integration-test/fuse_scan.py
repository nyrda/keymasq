"""Exercise the FUSE handle exception against a real private user mount."""

import json
import os
import select
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace


def serve(mountpoint: str) -> None:
    from mfusepy import FUSE, FuseOSError, Operations

    class Files(Operations):
        def getattr(self, path, fh=None):
            if path not in ("/", "/document"):
                raise FuseOSError(2)
            return {
                "st_mode": (stat.S_IFDIR | 0o755) if path == "/" else (stat.S_IFREG | 0o444),
                "st_nlink": 2 if path == "/" else 1,
                "st_size": 1,
                "st_uid": os.getuid(),
                "st_gid": os.getgid(),
            }

        def readdir(self, path, fh):
            return [".", "..", "document"]

        def open(self, path, flags):
            return 0

        def read(self, path, size, offset, fh):
            return b"x"[offset : offset + size]

    FUSE(Files(), mountpoint, foreground=True, nothreads=True, nodev=True)


def hold(mountpoint: str, empty: str, device: str = "") -> None:
    with open(Path(mountpoint) / "document", "rb") as stream:
        handle = open(device, "rb") if device else None
        # Chromium's sandbox drops the file system this way: an unprivileged
        # process chroots inside a user namespace of its own.
        os.unshare(os.CLONE_NEWUSER)
        os.chroot(empty)
        print(json.dumps({"pid": os.getpid(), "fd": stream.fileno()}), flush=True)
        # The controlling test owns the deadline and terminates this process.
        sys.stdin.read()
        if handle is not None:
            handle.close()


@contextmanager
def holder(user: str, mountpoint: str, empty: str, device: str = "") -> Iterator[tuple[int, int]]:
    # A separate mount namespace lets the test change only the holder's mounts.
    process = subprocess.Popen(
        [
            "unshare",
            "--mount",
            "--propagation",
            "private",
            "runuser",
            "-u",
            user,
            "--",
            sys.executable,
            __file__,
            "hold",
            mountpoint,
            empty,
            device,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert process.stdin is not None and process.stdout is not None
    try:
        if not select.select([process.stdout], [], [], 10)[0]:
            raise AssertionError("FUSE descriptor holder did not start")
        record = json.loads(process.stdout.readline())
        yield record["pid"], record["fd"]
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def scan(node: str) -> None:
    from keymasq.masking.backend import DeviceInUseError, LinuxMaskBackend
    from keymasq.masking.inventory import HardwareInventory

    inventory = HardwareInventory()
    inventory.nodes = lambda _: [Path(node)]
    backend = LinuxMaskBackend(inventory)
    try:
        backend.reject_unrevoked_handles(SimpleNamespace(is_deck=False))
    except DeviceInUseError as error:
        print("in use by", error.pid)
    except PermissionError as error:
        print("refused:", error)
    else:
        print("clear")


def scan_as_helper(node: str) -> str:
    # The capability set of keymasq-hardware@.service. It has no CAP_SYS_ADMIN.
    capabilities = "-all,+dac_override,+chown,+fowner,+sys_ptrace,+bpf,+perfmon"
    return subprocess.run(
        ["setpriv", "--bounding-set", capabilities, sys.executable, __file__, "scan", node],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=30,
    ).stdout.strip()


def check(user: str, mountpoint: str) -> None:
    workdir = Path(mountpoint).parent
    empty = workdir / "empty"
    empty.mkdir()
    # An alias of /dev/full stands in for the protected usbfs node.
    device = Path("/dev/full")
    node = workdir / "bus/usb/001"
    node.parent.mkdir(parents=True)
    os.mknod(node, stat.S_IFCHR | 0o600, device.stat().st_rdev)

    with holder(user, mountpoint, str(empty)) as (pid, descriptor):
        try:
            os.stat(f"/proc/{pid}/fd/{descriptor}")
        except PermissionError:
            pass
        else:
            raise AssertionError("the private user FUSE mount did not deny root stat")
        assert "fuse" not in Path(f"/proc/{pid}/mountinfo").read_text()
        refusal = f"refused: Cannot inspect existing device handles for process {pid};"

        def in_holder(*command: str) -> None:
            subprocess.run(
                ["nsenter", "--target", str(pid), "--mount", *command], check=True, timeout=10
            )

        assert (result := scan_as_helper(str(node))) == "clear", result
        in_holder("mount", "-o", "remount,bind,dev", mountpoint)
        assert (result := scan_as_helper(str(node))).startswith(refusal), result
        in_holder("mount", "-o", "remount,bind,nodev", mountpoint)
        in_holder("umount", "-l", mountpoint)
        assert (result := scan_as_helper(str(node))) == "clear", result

    with holder(user, mountpoint, str(empty), str(device)) as (pid, _descriptor):
        assert (result := scan_as_helper(str(node))) == f"in use by {pid}", result
    print("FUSE scan: changed root accepted; dev mount and real handle refused", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(sys.argv[2])
    elif sys.argv[1] == "hold":
        hold(*sys.argv[2:])
    elif sys.argv[1] == "scan":
        scan(sys.argv[2])
    else:
        check(sys.argv[2], sys.argv[3])
