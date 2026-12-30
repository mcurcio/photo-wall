#!/bin/bash
# The timed steps of the Pi slot, for the thread "Find the Pi's true 4K limits". Run on the Pi, in
# the same overlay and with the same Python as look_cost, AFTER the Player and the display software
# are stopped by the proven stop script. This script stops and starts nothing, installs nothing and
# writes only under $OUT.
#
#   HEAD=<repo at PR 187's head>  BASE=<repo at df6813e7>  KIT=<this folder>  OUT=<results folder>
#   FIRE=<3000x2140 clip>  UHD=<3840x2160 clip>  CASTLE=<castle clip 1704x1216>
#   bash slot.sh all        # or one step: head2995 head3840 base2995 limits2995 limits3840 castle two beside floor simple counts trace
#
# Dark time, by estimate: head2995 4, head3840 5, base2995 4, limits2995 6, limits3840 7, castle 2,
# two 4, beside 4, counts 1, trace 1: about 38 minutes of runs.
set -u
: "${HEAD:?}" "${KIT:?}" "${OUT:?}" "${FIRE:?}" "${UHD:?}"
BASE=${BASE:-}; CASTLE=${CASTLE:-}
PY=${PY:-python3}
mkdir -p "$OUT"
note() { echo "$(date +%H:%M:%S) $(vcgencmd measure_temp 2>/dev/null) $(vcgencmd measure_clock v3d 2>/dev/null) $(vcgencmd get_throttled 2>/dev/null) :: $*" | tee -a "$OUT/log.txt"; }
run() {  # run NAME REPO args...: one JSONL file per step, stderr beside it, never stops the slot
  local name=$1 repo=$2; shift 2
  note "start $name"
  ( cd "$repo" && PYTHONPATH="$repo" "$@" ) > "$OUT/$name.jsonl" 2> "$OUT/$name.err"
  note "end $name (exit $?, $(wc -l < "$OUT/$name.jsonl") lines)"
}
bench() { local name=$1; shift; run "$name" "$HEAD" $PY "$KIT/limits_bench.py" "$@"; }

step() {
  case $1 in
    head2995)   run look_cost_head_2995 "$HEAD" $PY -m scripts.render_bench.look_cost --video "$FIRE" --size 2995x2140 ;;
    head3840)   run look_cost_head_3840 "$HEAD" $PY -m scripts.render_bench.look_cost --video "$UHD" --size 3840x2160 ;;
    base2995)   [ -n "$BASE" ] && run look_cost_base_2995 "$BASE" $PY -m scripts.render_bench.look_cost --video "$FIRE" --size 2995x2140 ;;
    limits2995) bench limits_2995 --video "$FIRE" --size 2995x2140 --parity ;;
    limits3840) bench limits_3840 --video "$UHD" --size 3840x2160 --parity ;;
    castle)     [ -n "$CASTLE" ] && bench limits_castle_2995 --video "$CASTLE" --size 2995x2140 --sources video ;;
    two)        bench two_2995 --video "$FIRE" --size 2995x2140 --videos 2 --only lean_rest,shape_lean --sources video
                bench two_3840 --video "$UHD" --size 3840x2160 --videos 2 --only lean_rest,shape_lean --sources video ;;
    beside)     # the decoder at work beside the drawing: none, one stream, two streams
                bench beside0_2995 --video "$FIRE" --size 2995x2140 --only none --sources video
                ( cd "$HEAD" && PYTHONPATH="$HEAD" $PY "$KIT/decode_beside.py" "$FIRE" 45 ) > "$OUT/beside1.decoder.jsonl" 2>&1 &
                sleep 3; bench beside1_2995 --video "$FIRE" --size 2995x2140 --only none --sources video; wait
                for n in a b; do ( cd "$HEAD" && PYTHONPATH="$HEAD" $PY "$KIT/decode_beside.py" "$FIRE" 45 ) > "$OUT/beside2$n.decoder.jsonl" 2>&1 & done
                sleep 3; bench beside2_2995 --video "$FIRE" --size 2995x2140 --only none --sources video; wait ;;
    floor)      # the least a GPU pass can do: picture x small shade map, small 3D colour table, dither
                bench floor_2995 --video "$FIRE" --size 2995x2140 --only floor_none,floor17,floor33,floor33f
                bench floor_3840 --video "$UHD" --size 3840x2160 --only floor_none,floor17,floor33,floor33f --sources video
                bench floor_two_2995 --video "$FIRE" --size 2995x2140 --videos 2 --only floor_none,floor33 --sources video
                bench floor_two_3840 --video "$UHD" --size 3840x2160 --videos 2 --only floor_none,floor33 --sources video ;;
    simple)     # the calibration thread's proposed simple look, beside the checkout's own baked look
                run simple_2995 "$HEAD" $PY "$KIT/simple_look.py" --video "$FIRE" --size 2995x2140
                run simple_3840 "$HEAD" $PY "$KIT/simple_look.py" --video "$UHD" --size 3840x2160 ;;
    counts)     # the Pi's own Mesa counts the instructions of every program it links
                note "start counts"
                ( cd "$HEAD" && PYTHONPATH="$HEAD" V3D_DEBUG=shaderdb $PY "$KIT/limits_bench.py" --video "$FIRE" --size 2995x2140 --frames 5 --sources video ) > "$OUT/counts.jsonl" 2> "$OUT/counts.shaderdb.txt"
                note "end counts ($(grep -c 'MESA_SHADER_FRAGMENT' "$OUT/counts.shaderdb.txt") fragment lines)" ;;
    trace)      # per-job times from the kernel's v3d trace events, while as-built draws (needs root; switched off again after)
                T=/sys/kernel/tracing; [ -w $T/tracing_on ] || T=/sys/kernel/debug/tracing
                if [ -w $T/tracing_on ] && [ -d $T/events/v3d ]; then
                  was=$(cat $T/tracing_on); echo 0 > $T/tracing_on; echo > $T/trace; echo 1 > $T/events/v3d/enable; echo 1 > $T/tracing_on
                  bench trace_run --video "$FIRE" --size 2995x2140 --frames 40 --only none --sources video
                  echo 0 > $T/tracing_on; cat $T/trace > "$OUT/v3d-trace.txt"; echo 0 > $T/events/v3d/enable; echo > $T/trace; echo "$was" > $T/tracing_on
                  note "trace kept ($(wc -l < "$OUT/v3d-trace.txt") lines)"
                else note "trace NOT RUN: no writable tracefs or no v3d events"; fi ;;
    *) echo "unknown step $1"; return 2 ;;
  esac
}

if [ "${1:-all}" = all ]; then
  for s in head2995 limits2995 head3840 limits3840 base2995 castle two beside counts trace; do step $s; done
else
  for s in "$@"; do step "$s"; done
fi
note "slot steps done"
