#!/bin/sh
# Review experiment: create many monitor groups while the MBA software
# controller runs, and show whether the controller still works for a group
# that did not get a bandwidth counter.
#
# v2 kernel: 12 control groups are created; the first seven get one of the
# eight counters, the rest run without one.
# v3 kernel: the driver reports only as many CLOSID/RMID as there are
# counters, so the eighth mkdir fails instead.
/bin/busybox --install -s /bin 2>/dev/null
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev 2>/dev/null
echo "=== MARKER:USERSPACE-UP ==="
R=/sys/fs/resctrl
mkdir -p $R
if ! mount -t resctrl resctrl $R -o mba_MBps; then
  echo "GROUPS-TEST: mount_failed status=[$(cat $R/info/last_cmd_status 2>/dev/null)]"
  echo "GROUPS-TEST: RESULT=SKIP"
  echo "=== MARKER:DONE ==="
  sleep 3600
fi
i=0
while [ $i -lt 30 ] && [ ! -d $R/info ]; do sleep 1; i=$((i+1)); done
NC=$(cat $R/info/L3/num_closids)
NR=$(cat $R/info/L3_MON/num_rmids)
CN=$(cat $R/info/L3_MON/num_mbm_cntrs | sed -n 's/.*=\([0-9][0-9]*\).*/\1/p' | head -1)
echo "GROUPS-TEST: num_closids=$NC num_rmids=$NR num_mbm_cntrs=$CN"
MBDOM=$(cat $R/schemata 2>/dev/null | sed -n 's/^[[:space:]]*MB:\([0-9][0-9]*\)=.*/\1/p' | head -1)
MONBASE=$(basename $(ls -d $R/mon_data/mon_L3_* 2>/dev/null | head -1))

# Create twelve control groups.
OK=0
LASTFAIL=0
i=1
while [ $i -le 12 ]; do
  if mkdir $R/g$i 2>/dev/null; then
    OK=$((OK+1))
  else
    LASTFAIL=$i
    break
  fi
  i=$((i+1))
done
echo "GROUPS-TEST: groups_created=$OK mkdir_failed_at=$LASTFAIL"

UNASSIGNED=0
i=1
while [ $i -le 12 ]; do
  if [ -d $R/g$i ]; then
    case "$(cat $R/g$i/mon_data/$MONBASE/mbm_total_bytes 2>/dev/null)" in
      *Unassigned*|*Unavailable*|*Error*|"")
        UNASSIGNED=$((UNASSIGNED+1))
        echo "GROUPS-TEST: no_counter $R/g$i" ;;
    esac
  fi
  i=$((i+1))
done
echo "GROUPS-TEST: groups_without_counter=$UNASSIGNED"
[ -d $R/g8 ] && echo "GROUPS-TEST: g8_exists=1" || echo "GROUPS-TEST: g8_exists=0"

# Same absolute target for a group that has a counter (g1) and one that may
# not (g8). A working controller throttles g1. If g8 has no counter the
# controller cannot measure it and its control never moves.
if [ -n "$MBDOM" ]; then
  if [ -d $R/g1 ]; then
    printf "MB:$MBDOM=5000;\n" > $R/g1/schemata 2>/dev/null \
      && echo "GROUPS-TEST: target_g1=5000"
  fi
  if [ -d $R/g8 ]; then
    printf "MB:$MBDOM=5000;\n" > $R/g8/schemata 2>/dev/null \
      && echo "GROUPS-TEST: target_g8=5000"
  fi
fi
# Let the once-per-second loop settle (about 50 one-percent steps).
sleep 75
if [ -d $R/g1 ]; then
  echo "GROUPS-TEST: g1_mbm=[$(cat $R/g1/mon_data/$MONBASE/mbm_total_bytes 2>/dev/null)]"
fi
if [ -d $R/g8 ]; then
  echo "GROUPS-TEST: g8_mbm=[$(cat $R/g8/mon_data/$MONBASE/mbm_total_bytes 2>/dev/null)]"
fi
echo "GROUPS-TEST: guest_done"
echo "=== MARKER:DONE ==="
sleep 3600
