#!/bin/bash
# Once a second: time, temperature, GPU clock and throttle flags, for the whole slot. Run on the
# Pi's base (where vcgencmd is) beside slot.sh:  bash clock_log.sh /run/pw-limits/out/clock.log &
# Read-only. Stop it with its own process id when the slot ends.
out=${1:?where to write}
while :; do
  echo "$(date +%H:%M:%S) $(vcgencmd measure_temp 2>&1) $(vcgencmd measure_clock v3d 2>&1) $(vcgencmd get_throttled 2>&1)" >> "$out"
  sleep 1
done
