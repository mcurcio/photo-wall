"""This Pi's media work as it runs (decision 0069): its own program at the socket systemd gives it, the setup Content
keeps, a library over HTTP, HEIC by the system's libheif, and each picture in a program of its own."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pillow_heif
import pytest
from PIL import Image
from pydantic import SecretStr
from support.home_immich import setup
from support.repo import REPO
from test_immich_library import asset, library_asset

from appliance.content.files import ContentFiles
from appliance.content.workshop import ORIGINALS
from central.photo_library.own_show import OwnLibrary, encode_own_setup
from central.photo_library.rendition import FrameNeed
from media.work.client import AskedOf
from media.work.model import PictureWanted

KEY = "synthetic-key"
# What systemd and the launcher do: the listening socket as descriptor 3, and the entry as __main__.
START = """
import os, runpy, sys
from pathlib import Path
from appliance.content.files import ContentFiles
ContentFiles.__init__.__defaults__ = (Path(sys.argv[1]),)
os.dup2(int(sys.argv[2]), 3)
os.environ.update(LISTEN_PID=str(os.getpid()), LISTEN_FDS="1")
runpy.run_module("appliance.content.workshop", run_name="__main__", alter_sys=True)
"""


class Immich(BaseHTTPRequestHandler):
    """Its originals, and a small preview of each."""
    originals: dict[str, tuple[str, bytes]] = {}

    def do_GET(self) -> None:
        number = self.path.split("/")[3]
        kind, data = self.originals[number]
        if self.path.split("?")[0].endswith(number):
            row = asset(int(number[-4:]), checksum=base64.b64encode(hashlib.sha1(data).digest()).decode())
            kind, data = "application/json", json.dumps(row).encode()
        elif "/thumbnail" in self.path:
            small = io.BytesIO()
            Image.new("RGB", (320, 240)).save(small, "JPEG")
            kind, data = "image/jpeg", small.getvalue()
        self.send_response(200 if self.headers["x-api-key"] == KEY else 401)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def library():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Immich)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/api"
    server.shutdown()
    server.server_close()


def original(number: int, media_type: str, data: bytes) -> PictureWanted:
    photo = library_asset(number, revision=hashlib.sha1(data).hexdigest(), width=2400, height=1800,
                          original={"media_type": media_type, "width": 2400, "height": 1800})
    Immich.originals[photo.upstream_id] = (media_type, data)
    return PictureWanted(photo=photo, need=FrameNeed(aspect=16 / 9, width=1920, height=1080))


def test_it_makes_pictures_from_originals_and_ends_when_told(tmp_path, library):
    jpeg, heic = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (2400, 1800), (200, 30, 30)).save(jpeg, "JPEG")
    pillow_heif.from_pillow(Image.new("RGB", (2400, 1800), (30, 30, 200))).save(heic)
    given = setup(library=OwnLibrary(connection_ref="main", base_url=library, api_key=SecretStr(KEY), bound_user=None))
    (tmp_path / "content").mkdir()
    ContentFiles(tmp_path / "content").keep_setup(encode_own_setup(given))

    bundled = next(Path(pillow_heif.__file__).parents[1].glob("pillow_heif.libs/libheif-*"))
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib/libheif.so.1").symlink_to(bundled)
    path = tmp_path / "media.sock"
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen()
        program = subprocess.Popen(
            [sys.executable, "-c", START, str(tmp_path / "content"), str(listener.fileno())], pass_fds=[listener.fileno()],
            cwd=REPO, env={**os.environ, "LD_LIBRARY_PATH": f"{tmp_path / 'lib'}:{bundled.parent}"},
            stderr=subprocess.PIPE, text=True)
    try:
        async def ask():
            work = AskedOf(path)
            return [await work.picture(original(1, "image/jpeg", jpeg.getvalue())),
                    await work.picture(original(2, "image/heic", heic.getvalue())),
                    # More than this program's memory holds: the library's own smaller copy.
                    await work.picture(original(3, "image/jpeg", jpeg.getvalue() + bytes(ORIGINALS.max_fetch_bytes)))]

        *made, too_large = asyncio.run(asyncio.wait_for(ask(), 60))
        for picture, colour in zip(made, ((200, 30, 30), (30, 30, 200)), strict=True):
            assert abs(picture.width - 1920) <= 2 and abs(picture.height - 1440) <= 2
            pixel = Image.open(io.BytesIO(picture.jpeg)).getpixel((50, 50))
            assert all(abs(a - b) <= 12 for a, b in zip(pixel, colour, strict=True))
        assert (too_large.width, too_large.height) == (320, 240)
    finally:
        program.send_signal(signal.SIGTERM)
        _, said = program.communicate(timeout=20)
    assert said.count("media work: a picture of") == 3 and KEY not in said and library not in said, said
