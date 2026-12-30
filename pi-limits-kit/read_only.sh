#!/bin/bash
# Read-only facts about the Pi, for the thread "Find the Pi's true 4K limits". Changes nothing.
# usage (on the Pi, root for the debugfs parts): bash read_only.sh > facts.txt 2>&1
show() { echo "### $*"; "$@" 2>&1 | head -${LINES_MAX:-60}; echo; }
show uname -a
show cat /proc/device-tree/model
show cat /proc/cmdline
for f in /sys/kernel/debug/dri/*/v3d_ident /sys/kernel/debug/dri/*/hvs_regs /sys/kernel/debug/dri/*/hvs_lbm /sys/kernel/debug/dri/*/hvs_dlists; do
  [ -r "$f" ] && { echo "### $f"; head -80 "$f"; echo; }
done
echo "### display chip version register (SCALER_VERSION / D0 or C0), from hvs_regs above if present"
grep -i -E "version|DISPCTRL|DISPSTAT" /sys/kernel/debug/dri/*/hvs_regs 2>/dev/null | head
echo "### clocks"; grep -i -E "v3d|hevc|pixel|disp|core|vec|m2mc|hvs" /sys/kernel/debug/clk/clk_summary 2>/dev/null | head -40
for c in arm core v3d hevc isp h264 disp pixel hdmi; do echo "measure_clock $c: $(vcgencmd measure_clock $c 2>&1)"; done
show vcgencmd measure_temp
show vcgencmd get_throttled
show vcgencmd get_config int
show vcgencmd version
echo "### fan"; ls /sys/class/hwmon/*/ 2>/dev/null | head -30; cat /sys/class/hwmon/*/fan1_input 2>/dev/null; cat /sys/class/thermal/cooling_device*/type /sys/class/thermal/cooling_device*/cur_state 2>/dev/null
echo "### thermal trips"; for z in /sys/class/thermal/thermal_zone0; do cat $z/temp; grep . $z/trip_point_*_temp $z/trip_point_*_type 2>/dev/null; done
echo "### memory"; grep -E "MemTotal|MemAvailable|Cma|AnonHuge|Shmem" /proc/meminfo; cat /sys/kernel/mm/transparent_hugepage/enabled /sys/kernel/mm/transparent_hugepage/defrag 2>/dev/null
echo "### cpu governor"; cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null
echo "### gpu stats"; cat /sys/devices/platform/axi/*.v3d/gpu_stats 2>/dev/null || cat /sys/devices/platform/*/*.v3d/gpu_stats 2>/dev/null
echo "### the Player's cache size as configured (one key only; expect 201326592 = 192 MiB)"; grep -o '"cache_bytes"[^,}]*' /etc/photo-wall/public.json 2>&1 | head -3; uptime -s
echo "### packages"; dpkg -l 2>/dev/null | grep -E "mesa|libdrm|gstreamer1.0-plugins-bad|weston|raspi-firmware|linux-image" | awk '{print $2, $3}'
echo "### Player threads, CPU over 5 s (pictures playing)"
pid=$(pgrep -f "photo.wall.*player|player" | head -1); echo "pid $pid"
[ -n "$pid" ] && { top -H -b -n 2 -d 5 -p "$pid" 2>/dev/null | tail -25; }
echo "### glitch bits (pixel valve 0 status), read by the repo's own reader if present: see scripts/render_bench/registers.py"
