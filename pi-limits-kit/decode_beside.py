"""Throwaway (thread "Find the Pi's true 4K limits"): keep the Pi's HEVC decoder busy beside a bench.
Plays CLIP in a loop at its own pace through the Player's own decode (player/decode.py), taking each
frame and giving it straight back, for SECONDS. Prints one JSON line at the end.
    PYTHONPATH=<repo> python3 decode_beside.py CLIP SECONDS
Run one copy per video stream wanted beside the bench."""
import json
import sys
import time
from pathlib import Path

from player.decode import VideoFrames

clip, seconds = Path(sys.argv[1]), float(sys.argv[2])
video = VideoFrames(clip.resolve(), lambda: None)
frames = loops = 0
began = last = time.monotonic()
try:
    while (now := time.monotonic()) < began + seconds:
        frame = video.latest()
        if frame is not None:
            video.done(frame)
            frames, last = frames + 1, now
        elif now - last > 0.5:          # the clip ended: play it again
            video.seek(0.0)
            loops, last = loops + 1, now
        time.sleep(0.004)
finally:
    video.close()
print(json.dumps({"decoded_beside": str(clip), "seconds": round(time.monotonic() - began, 1), "frames_taken": frames,
                  "frames_a_second": round(frames / (time.monotonic() - began), 1), "loops": loops}), flush=True)
