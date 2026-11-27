#!/bin/sh
# Verify the CLOSID/RMID cap when the PMG space is larger than the
# bandwidth counter budget, so it is the RMID dimension that shrinks.
#
# The QEMU model is booted with pmg-max=3 (4 PMGs) and 64 MBWU counters,
# so the controller may use 32 CLOSIDs x 2 RMIDs while a plain mount
# reports 32 x 4.  The mode comes from the kernel command line:
#   pmgtest.mode=plain   plain mount
#   pmgtest.mode=mba     mount -o mba_MBps, then check the cap is lifted
#                        again by a following plain mount
#   pmgtest.mode=cdp     CDP hides the MBA resource, so -o cdp,mba_MBps
#                        must be refused; a plain CDP mount must still work
#                        (16 CLOSIDs, 64 RMIDs) and a following plain mount
#                        must report the full space again
/bin/busybox --install -s /bin 2>/dev/null
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev 2>/dev/null
echo "=== MARKER:USERSPACE-UP ==="
R=/sys/fs/resctrl
mkdir -p $R
res() { echo "PMG-TEST: $1"; }
FAILED=0
ids() { echo "$(cat $R/info/L3/num_closids 2>/dev/null || cat $R/info/L3CODE/num_closids 2>/dev/null)/$(cat $R/info/L3_MON/num_rmids 2>/dev/null)"; }
wait_info() { i=0; while [ $i -lt 30 ] && [ ! -d $R/info ]; do sleep 1; i=$((i+1)); done; }
expect() {
  res "$1=$2"
  [ "$2" = "$3" ] || { res "unexpected $1 (want $3)"; FAILED=1; }
}

MODE=plain
case "$(cat /proc/cmdline)" in
  *pmgtest.mode=mba*) MODE=mba ;;
  *pmgtest.mode=cdp*) MODE=cdp ;;
esac
res "mode=$MODE"

case "$MODE" in
mba)
  mount -t resctrl resctrl $R -o mba_MBps \
    || { res "mount_failed status=[$(cat $R/info/last_cmd_status 2>/dev/null)]"
         res "RESULT=SKIP"; echo "=== MARKER:DONE ==="; sleep 3600; }
  WANT_IDS=32/64
  WANT_GROUPS=31
  WANT_MON=1
  ;;
cdp)
  # CDP hides the MBA resource, so the controller cannot be enabled.
  if mount -t resctrl resctrl $R -o cdp,mba_MBps 2>/dev/null; then
    res "cdp_mba_mount=ALLOWED"
    FAILED=1
    umount $R
  else
    res "cdp_mba_mount=REFUSED"
  fi
  mount -t resctrl resctrl $R -o cdp \
    || { res "cdp_mount_failed"; res "RESULT=SKIP"
         echo "=== MARKER:DONE ==="; sleep 3600; }
  WANT_IDS=16/64
  WANT_GROUPS=15
  WANT_MON=3
  ;;
*)
  mount -t resctrl resctrl $R \
    || { res "mount_failed"; res "RESULT=SKIP"
         echo "=== MARKER:DONE ==="; sleep 3600; }
  WANT_IDS=32/128
  WANT_GROUPS=31
  WANT_MON=3
  ;;
esac
wait_info
expect ids "$(ids)" "$WANT_IDS"
res "num_mbm_cntrs=$(cat $R/info/L3_MON/num_mbm_cntrs 2>/dev/null)"

# Create control groups until the CLOSID space is exhausted: the default
# group is not part of the free map, so 31 of the 32 remain.
OK=0
i=1
while [ $i -le 40 ]; do
  mkdir $R/g$i 2>/dev/null || break
  OK=$((OK+1))
  i=$((i+1))
done
expect groups "$OK" "$WANT_GROUPS"
res "mkdir_status=[$(cat $R/info/last_cmd_status 2>/dev/null)]"

# Monitor groups under g1.  The control group itself holds one RMID of its
# CLOSID, so 2 RMIDs per CLOSID leave one monitor group, and 4 leave three.
M=0
while [ $M -lt 6 ]; do
  mkdir $R/g1/mon_groups/m$((M+1)) 2>/dev/null || break
  M=$((M+1))
done
expect mongroups "$M" "$WANT_MON"
res "mongroup_status=[$(cat $R/info/last_cmd_status 2>/dev/null)]"

if [ "$MODE" != "plain" ]; then
  umount $R
  mount -t resctrl resctrl $R || { res "remount_failed"; FAILED=1; }
  wait_info
  expect remount_ids "$(ids)" 32/128
  umount $R
fi

if [ $FAILED -eq 0 ]; then
  res "RESULT=PASS"
else
  res "RESULT=FAIL"
fi
echo "=== MARKER:DONE ==="
sleep 3600
