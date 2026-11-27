#!/usr/bin/env python3
"""QEMU experiment: many monitor groups vs the MBA software controller.

Boots the guest with rootfs_many_groups, which mounts resctrl with
mba_MBps, creates twelve control groups, and writes the same absolute
target (5000 MiB/s) to g1 (which has a counter) and g8 (which may not).

The host then reads MPAMCFG_MBW_MAX for PARTID 1 and PARTID 8 through
qtest:

  --mode v2: the v2 kernel lets all twelve groups exist; g8 has no
      counter, so the controller cannot measure it and its control stays
      at the reset value (0xffff, full bandwidth) while g1 is throttled.
  --mode v3: the driver caps CLOSID/RMID, g8 cannot be created, every
      group has a counter, and g1 is throttled.

Usage:
  scripts/mba_groups_test.py --image Image --mode v2
  scripts/mba_groups_test.py --image Image --mode v3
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
ROOTFS = os.path.join(TEST_HOME, "initrd", "rootfs_many_groups")
DEFAULT_INITRD = os.path.join(TEST_HOME, "initrd", "mba-groups-initrd.gz")
DIR = os.path.join(TEST_HOME, "logs", "mba_groups_test")
LOG = os.path.join(DIR, "guest.log")
QTEST = os.path.join(DIR, "qtest.sock")
QMP = os.path.join(DIR, "qmp.sock")
CMDLINE = os.environ.get(
    "BOOT_CMDLINE",
    "console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init")

MSC_BASE = 0x0b006000
PART_SEL = MSC_BASE + 0x100
MBW_MAX = MSC_BASE + 0x208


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


def read_mbw(partid):
    """Read MPAMCFG_MBW_MAX of @partid from the memory-side MSC."""
    sock = socket.socket(socket.AF_UNIX)
    sock.connect(QTEST)
    buf = b""

    def qt(cmd):
        nonlocal buf
        sock.sendall(cmd.encode() + b"\n")
        while b"\n" not in buf:
            data = sock.recv(4096)
            if not data:
                raise RuntimeError("qtest EOF")
            buf += data
        line, buf = buf.split(b"\n", 1)
        return line.decode().strip()

    try:
        qt("writel 0x%x 0x%x" % (PART_SEL, partid))
        val = int(qt("readl 0x%x" % MBW_MAX).split()[-1], 16)
    finally:
        sock.close()
    return val


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--initrd", default=DEFAULT_INITRD)
    ap.add_argument("--mode", choices=["v2", "v3"], required=True,
                    help="v2: groups may exist without a counter; "
                         "v3: the driver caps CLOSID/RMID")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--no-build", action="store_true")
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
    mbw1 = mbw8 = None
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            if not qmp_ready and os.path.exists(QMP):
                try:
                    configure_machine(QMP)
                    qmp_ready = True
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
        if done:
            mbw1 = read_mbw(1)
            mbw8 = read_mbw(8)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        logf.close()

    lines = [l for l in blob.splitlines()
             if ("GROUPS-TEST:" in l or "MARKER:DONE" in l or
                 l.startswith("Linux version"))]
    print("\n".join(lines) if lines else blob[-4000:])

    if not done:
        print("\nTIMEOUT waiting for MARKER:DONE")
        return 1
    if mbw1 is None or mbw8 is None:
        print("\nFAIL: qtest read failed")
        return 1

    frac1 = mbw1 & 0xffff
    frac8 = mbw8 & 0xffff
    print("MBW_MAX partid1=0x%08x frac=0x%04x  partid8=0x%08x frac=0x%04x"
          % (mbw1, frac1, mbw8, frac8))

    def g2i(name):
        m = re.search(r"%s=(\d+)" % name, blob)
        return int(m.group(1)) if m else -1

    created = g2i("groups_created")
    unassigned = g2i("groups_without_counter")
    failed_at = g2i("mkdir_failed_at")
    target_g8 = "target_g8=5000" in blob
    g1_throttled = 0x2000 < frac1 < 0xa000

    if args.mode == "v2":
        ok = (created >= 12 and unassigned >= 4 and target_g8 and
              frac8 >= 0xf000 and g1_throttled)
        print("v2: groups_created=%d (no counter: %d), g8 target written=%s, "
              "g1 throttled=%s, g8 control left at %s"
              % (created, unassigned, target_g8, g1_throttled,
                 "full bandwidth" if frac8 >= 0xf000 else "0x%04x" % frac8))
    else:
        ok = (created == 7 and failed_at == 8 and unassigned == 0 and
              not target_g8 and g1_throttled)
        print("v3: groups_created=%d, mkdir failed at group %d, groups "
              "without a counter=%d, g1 throttled=%s"
              % (created, failed_at, unassigned, g1_throttled))

    print("\nobserved: %s, expected: %s" % ("PASS" if ok else "FAIL", args.mode))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
