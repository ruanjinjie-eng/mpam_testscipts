#!/usr/bin/env python3
"""QEMU test case: the limbo handler vs unmount and CPU hotplug.

Boots an arm64 kernel under QEMU's MPAM model and checks the limbo handler
lifecycle around unmount and CPU hotplug:

Part A: after umount returns, no cqm_handle_limbo execution may show up.
The unmount's teardown frees the groups' RMIDs and arms the worker with a
one second delay, so without a drain the worker still runs after the
unmount. The handler stops queuing workers while resctrl is unmounted and
the unmount waits for them, so the count must be zero.

Part B: every allocatable RMID is put in limbo, resctrl is mounted and
unmounted while CPU 1 is toggled online/offline, and the test asserts that
the handler still polls (mon_llc_occupancy_limbo tracepoint) and still
drains: after the default group's PARTID is shrunk below the threshold a
monitor group can be created again. A worker stranded by a CPU offline
leaves the mkdir at -EBUSY forever.

Usage:
  scripts/limbo_hotplug_race_test.py --image Image [--expect pass|fail]
  scripts/limbo_hotplug_race_test.py --image /tmp/Image.buggy --expect fail
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

MPAM_HOME = os.environ.get("MPAM_HOME", "/home/r00799764/community")
TEST_HOME = os.path.join(MPAM_HOME, "mpam_qemu_test_v2")
QEMU = os.environ.get("QEMU_BIN",
                      os.path.join(MPAM_HOME, "qemu", "build", "qemu-system-aarch64"))
ROOTFS = os.path.join(TEST_HOME, "initrd", "rootfs_limbo_hotplug_race")
DEFAULT_INITRD = os.path.join(TEST_HOME, "initrd",
                              "limbo-hotplug-race-initrd.gz")
DIR = os.path.join(TEST_HOME, "logs", "limbo_hotplug_race_test")
LOG = os.path.join(DIR, "guest.log")
QTEST = os.path.join(DIR, "qtest.sock")
QMP = os.path.join(DIR, "qmp.sock")
CMDLINE = os.environ.get(
    "BOOT_CMDLINE",
    "console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init")


def build_initrd(out):
    subprocess.run(
        "cd %s && find . | cpio -o -H newc --quiet | gzip -9 > %s" %
        (ROOTFS, out), shell=True, check=True)


def qmp_recv(sock):
    buf = b""
    while True:
        data = sock.recv(1 << 20)
        if not data:
            raise RuntimeError("QMP EOF")
        buf += data
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "event" in obj:
                continue
            return obj


def configure_machine(qmp_sock):
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.connect(qmp_sock)
        qmp_recv(sock)
        sock.sendall(json.dumps({"execute": "qmp_capabilities"}).encode() + b"\n")
        qmp_recv(sock)
        sock.sendall(json.dumps({
            "execute": "qom-set",
            "arguments": {
                "path": "/machine",
                "property": "smp-cache",
                "value": [
                    {"cache": "l1d", "topology": "core"},
                    {"cache": "l1i", "topology": "core"},
                    {"cache": "l2", "topology": "cluster"},
                    {"cache": "l3", "topology": "socket"},
                ],
            }}).encode() + b"\n")
        reply = qmp_recv(sock)
        if "error" in reply:
            raise RuntimeError("smp-cache set failed: %s" % reply["error"])
        sock.sendall(json.dumps({"execute": "x-exit-preconfig"}).encode() + b"\n")
        try:
            qmp_recv(sock)
        except (OSError, RuntimeError):
            pass
    finally:
        try:
            sock.close()
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True,
                    help="arm64 Image to boot")
    ap.add_argument("--initrd", default=DEFAULT_INITRD,
                    help="guest initramfs (default: %s)" % DEFAULT_INITRD)
    ap.add_argument("--expect", choices=["pass", "fail", "skip"],
                    default="pass", help="expected result")
    ap.add_argument("--timeout", type=int, default=300,
                    help="seconds to wait for guest MARKER:DONE")
    ap.add_argument("--no-build", action="store_true",
                    help="use an existing initrd instead of rebuilding it")
    args = ap.parse_args()

    if not os.path.exists(args.image):
        sys.exit("Image not found: %s" % args.image)
    if not args.no_build:
        build_initrd(args.initrd)
    if not os.path.exists(args.initrd):
        sys.exit("initrd not found: %s" % args.initrd)

    os.makedirs(DIR, exist_ok=True)
    for path in (LOG, QTEST, QMP):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass

    vars_fd = os.path.join(DIR, "AAVMF_VARS.fd")
    code_fd = os.path.join(DIR, "AAVMF_CODE.fd")
    shutil.copyfile("/usr/share/AAVMF/AAVMF_VARS.fd", vars_fd)
    shutil.copyfile("/usr/share/qemu-efi-aarch64/QEMU_EFI.fd", code_fd)
    for path in (vars_fd, code_fd):
        with open(path, "r+b") as f:
            f.truncate(64 * 1024 * 1024)

    qemu_args = [
        QEMU,
        "-M", "virt,mpam=on,gic-version=3",
        "-cpu", "max", "-m", "2G",
        "-smp", "2,sockets=1,clusters=1,cores=2,threads=1",
        "-numa", "node,memdev=m0",
        "-object", "memory-backend-ram,size=2G,id=m0",
        "-drive", "if=pflash,format=raw,unit=0,file=%s,readonly=on" % code_fd,
        "-drive", "if=pflash,format=raw,unit=1,file=%s" % vars_fd,
        "-kernel", args.image,
        "-initrd", args.initrd,
        "-append", CMDLINE,
        "-nographic", "-no-reboot", "-preconfig",
        "-qtest", "unix:%s,server,nowait" % QTEST,
        "-qmp", "unix:%s,server,nowait" % QMP,
    ]

    logf = open(LOG, "wb")
    proc = subprocess.Popen(qemu_args, stdout=logf, stderr=subprocess.STDOUT)
    print("QEMU pid %d, log %s" % (proc.pid, LOG), flush=True)

    deadline = time.time() + args.timeout
    qmp_ready = False
    done = False
    blob = ""
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            if not qmp_ready and os.path.exists(QMP):
                try:
                    configure_machine(QMP)
                    qmp_ready = True
                    print("machine configured (smp-cache, exit-preconfig)",
                          flush=True)
                except (FileNotFoundError, ConnectionRefusedError,
                        RuntimeError, OSError, ValueError):
                    pass
            try:
                with open(LOG, "rb") as f:
                    blob = f.read().decode(errors="replace")
            except FileNotFoundError:
                blob = ""
            if "MARKER:DONE" in blob:
                done = True
                break
            time.sleep(2)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        logf.close()

    lines = [l for l in blob.splitlines()
             if ("T5" in l or "DMESG:" in l or "RESCTRL-MOUNT" in l or
                 "MARKER:DONE" in l or l.startswith("Linux version"))]
    print("\n".join(lines) if lines else blob[-4000:])

    if not done:
        print("\nTIMEOUT waiting for MARKER:DONE")
        return 1

    bad = []
    if "T5: workqueue tracepoint enabled" not in blob:
        bad.append("workqueue tracepoint")
    if "T5: resctrl tracepoint enabled" not in blob:
        bad.append("resctrl tracepoint")
    if "T5-WORK-AFTER-UMOUNT=0 (want 0)" not in blob:
        bad.append("no limbo worker after umount")
    drain_skip = "T5-MONGROUP-AFTER-RACE=SKIP-ONE-RMID-PER-CLOSID" in blob
    if not drain_skip and "T5-MONGROUP-AFTER-RACE=OK-AT-TRY-" not in blob:
        bad.append("limbo RMID drained after the race")
    ev = re.search(r"T5-LIMBO-TRACE-EVENTS=(\d+)", blob)
    if not ev or int(ev.group(1)) == 0:
        bad.append("handler still polling")
    for pat in ("Kernel panic", "Unable to handle", "WARNING:",
                "mpam disabled"):
        if pat in blob:
            bad.append("kernel: %s" % pat)

    for check in ("workqueue tracepoint", "resctrl tracepoint",
                  "no limbo worker after umount",
                  "limbo RMID drained after the race",
                  "handler still polling"):
        if check == "limbo RMID drained after the race" and drain_skip:
            print("SKIP %s (one RMID per CLOSID)" % check)
        else:
            print("%s %s" % ("FAIL" if check in bad else "OK  ", check))
    for check in bad:
        if check.startswith("kernel:"):
            print("FAIL %s" % check)

    result = "fail" if bad else "pass"
    print("\nobserved: %s, expected: %s" % (result, args.expect))
    return 0 if result == args.expect else 1


if __name__ == "__main__":
    sys.exit(main())
