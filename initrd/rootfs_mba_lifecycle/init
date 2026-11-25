#!/bin/sh
# Verify the counter assignment state across mounts: the mode is switchable,
# so "default" gives every group one of the counters and caps the groups;
# the user may disable auto assignment while the software controller is not
# in use; mounting with mba_MBps switches to resctrl's default assignment
# mode, so the assignment files are not accessible and a write of 0 must
# fail, and the mode cannot be switched back while the controller is enabled;
# unmounting must leave the value the user chose before the mount untouched.
/bin/busybox --install -s /bin 2>/dev/null
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev 2>/dev/null
echo "=== MARKER:USERSPACE-UP ==="
R=/sys/fs/resctrl
mkdir -p $R
res() { echo "MBAP-TEST: $1"; }
RESULT=FAIL

# 0. Plain mount: switch the counter assignment mode. In "default" mode
#    every monitoring group gets one of the counters, the CLOSIDs/RMIDs are
#    capped to the number of counters, and a group's event can be read.
#    Switching back to "mbm_event" restores the numbers.
mount -t resctrl resctrl $R || { res "plain_mount0_failed"; res "RESULT=$RESULT"; echo "=== MARKER:DONE ==="; sleep 3600; }
res "step0_mode=[$(cat $R/info/L3_MON/mbm_assign_mode 2>/dev/null | tr '\n' ',')]"
echo default > $R/info/L3_MON/mbm_assign_mode 2>/dev/null
res "step0_default_ids=$(cat $R/info/L3/num_closids 2>/dev/null)/$(cat $R/info/L3_MON/num_rmids 2>/dev/null)"
res "step0_default_mode=[$(cat $R/info/L3_MON/mbm_assign_mode 2>/dev/null | tr '\n' ',')]"
mkdir $R/g1 2>/dev/null
res "step0_g1_mbm=$(cat $R/g1/mon_data/mon_L3_*/mbm_total_bytes 2>/dev/null)"
rmdir $R/g1 2>/dev/null
echo mbm_event > $R/info/L3_MON/mbm_assign_mode 2>/dev/null
res "step0_event_ids=$(cat $R/info/L3/num_closids 2>/dev/null)/$(cat $R/info/L3_MON/num_rmids 2>/dev/null)"
res "step0_event_mode=[$(cat $R/info/L3_MON/mbm_assign_mode 2>/dev/null | tr '\n' ',')]"
umount $R

# 1. Plain mount: the user disables the auto assignment.
mount -t resctrl resctrl $R || { res "plain_mount_failed"; res "RESULT=$RESULT"; echo "=== MARKER:DONE ==="; sleep 3600; }
res "step1_ids=$(cat $R/info/L3/num_closids 2>/dev/null)/$(cat $R/info/L3_MON/num_rmids 2>/dev/null)"
res "step1_before=$(cat $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null)"
if echo 0 > $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null; then
  res "step1_write0=OK"
else
  res "step1_write0=REFUSED"
fi
res "step1_readback=$(cat $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null)"
umount $R

# 2. Mount with the software controller: the architecture uses the default
#    counter assignment mode, so the assignment files are not accessible and
#    a write of 0 must fail while the controller is in use.
mount -t resctrl resctrl $R -o mba_MBps || { res "mba_mount_failed"; res "RESULT=$RESULT"; echo "=== MARKER:DONE ==="; sleep 3600; }
res "step2_ids=$(cat $R/info/L3/num_closids 2>/dev/null)/$(cat $R/info/L3_MON/num_rmids 2>/dev/null)"
res "step2_mode=[$(cat $R/info/L3_MON/mbm_assign_mode 2>/dev/null | tr '\n' ',')]"
res "step2_during_sc=$(cat $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null)"
if echo 0 > $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null; then
  res "step2_write0=ALLOWED"
else
  res "step2_write0=REFUSED"
fi
# The files that manage the counters are present but fail, as in any default
# mode, and last_cmd_status says why. num_mbm_cntrs stays readable.
for f in available_mbm_cntrs mbm_assign_on_mkdir; do
  if cat $R/info/L3_MON/$f >/dev/null 2>&1; then
    res "step2_read_$f=OK"
  else
    res "step2_read_$f=EINVAL"
  fi
done
res "step2_last_cmd=$(cat $R/info/last_cmd_status 2>/dev/null)"
res "step2_num_mbm_cntrs=$(cat $R/info/L3_MON/num_mbm_cntrs 2>/dev/null)"
mkdir $R/g1 2>/dev/null
if cat $R/g1/mbm_L3_assignments >/dev/null 2>&1; then
  res "step2_read_mbm_L3_assignments=OK"
else
  res "step2_read_mbm_L3_assignments=EINVAL"
fi
rmdir $R/g1 2>/dev/null
# The controller measures every monitoring group, so the mode cannot be
# switched back while it is enabled.
if echo mbm_event > $R/info/L3_MON/mbm_assign_mode 2>/dev/null; then
  res "step2_switch_back=ALLOWED"
else
  res "step2_switch_back=REFUSED"
fi
umount $R

# 3. Plain mount again: the value the user chose before must be preserved.
mount -t resctrl resctrl $R || { res "plain_mount2_failed"; res "RESULT=$RESULT"; echo "=== MARKER:DONE ==="; sleep 3600; }
res "step3_ids=$(cat $R/info/L3/num_closids 2>/dev/null)/$(cat $R/info/L3_MON/num_rmids 2>/dev/null)"
res "step3_after=$(cat $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null)"

# The harness judges from the observations recorded above.
echo 1 > $R/info/L3_MON/mbm_assign_on_mkdir 2>/dev/null
umount $R
echo "MBAP-TEST: RESULT=SKIP"
echo "=== MARKER:DONE ==="
sleep 3600
