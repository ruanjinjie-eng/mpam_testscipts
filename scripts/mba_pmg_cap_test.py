#!/usr/bin/env python3
"""QEMU experiment: the CLOSID/RMID cap when the RMID dimension shrinks.

The model is booted with pmg-max=3 (4 PMGs) and 64 MBWU counters, which
is more PARTIDs than counters per PMG-band: the controller may only use
32 CLOSIDs x 2 RMIDs, while a plain mount reports 32 x 4.  That makes it
the RMID side of resctrl_arch_rmid_valid() that does the filtering.

  --mode plain: plain mount, expect num_closids/num_rmids = 32/128,
      31 control groups, and 3 monitor groups under g1.
  --mode mba: mount -o mba_MBps, expect 32/64, 31 control groups and one
      monitor group under g1; a following plain mount reports 32/128
      again.

Usage:
  scripts/mba_pmg_cap_test.py --image Image --mode plain
  scripts/mba_pmg_cap_test.py --image Image --mode mba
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
                      os.path.join(MPAM_HOME, "qemu-pmg", "build",
                                   "qemu-system-aarch64"))
DEFAULT_INITRD = os.path.join(TEST_HOME, "initrd", "pmg-cap-initrd.gz")
DIR = os.path.join(TEST_HOME, "logs", "mba_pmg_cap_test")
LOG = os.path.join(DIR, "guest.log")
QTEST = os.path.join(DIR, "qtest.sock")
QMP = os.path.join(DIR, "qmp.sock")
CMDLINE = os.environ.get(
    "BOOT_CMDLINE",
    "console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init")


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
    ap.add_argument("--image", required=True)
    ap.add_argument("--initrd", default=DEFAULT_INITRD)
    ap.add_argument("--mode", choices=["plain", "mba", "cdp"], required=True)
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    if not os.path.exists(args.image):
        sys.exit("Image not found: %s" % args.image)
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
        "-global", "mpam-msc-mem.pmg-max=3",
        "-global", "mpam-msc-cache.pmg-max=3",
        "-global", "mpam-msc-cache.num-mbwu-mon=64",
        "-drive", "if=pflash,format=raw,unit=0,file=%s,readonly=on" % code_fd,
        "-drive", "if=pflash,format=raw,unit=1,file=%s" % vars_fd,
        "-kernel", args.image,
        "-initrd", args.initrd,
        "-append", CMDLINE + " pmgtest.mode=" + args.mode,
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
             if "PMG-TEST:" in l or "MARKER" in l or l.startswith("Linux version")]
    print("\n".join(lines) if lines else blob[-4000:])

    bad = [l for l in blob.splitlines()
           if re.search(r"WARNING:|BUG:|Call trace|MPAM disabled|error irq",
                        l)]
    if bad:
        print("\nunexpected kernel messages:")
        print("\n".join(bad[:10]))
        return 1
    if not done:
        print("\nTIMEOUT waiting for MARKER:DONE")
        return 1

    match = re.search(r"PMG-TEST: RESULT=(PASS|FAIL|SKIP)", blob)
    result = match.group(1) if match else "MISSING"
    print("\nobserved: %s, expected: pass" % result)
    return 0 if result == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
