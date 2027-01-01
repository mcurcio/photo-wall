"""Immich as a Pi's own show asks it (decision 0063): the in-memory v3.1.0 of tests/test_immich_library.py,
with random search, faces, one photo's exclusions and preview copies. Synthetic throughout."""
from __future__ import annotations

import io
import json

import httpx
from PIL import Image
from pydantic import SecretStr
from test_executor import binding
from test_immich_library import BASE, Library, asset, query, ref

from central.photo_library.model import ConnectionSecret, SourceQuery
from central.photo_library.own_show import OwnFrame, OwnLibrary, OwnShowSetup
from central.wall_plan.fit import FitTarget
from central.wall_plan.fit_settings import FitSettings
from media.immich import ImmichClient
from media.work.clip import Clip
from media.work.model import NotDone

LANDSCAPE, PORTRAIT = (1920, 1080), (1080, 1920)


def frame(output: str = "hdmi1", size: tuple[int, int] = LANDSCAPE) -> OwnFrame:
    return OwnFrame(binding=binding(output, f"frame-{output}"), target=FitTarget(output_px=size, video=True, size_mm=None))


def setup(*frames: OwnFrame, source: SourceQuery | None = None, never=(), key: str = "synthetic-key", **changes) -> OwnShowSetup:
    return OwnShowSetup(**{
        "player_id": "player1", "frames": frames or (frame(),), "query": source or query(exclude={"screenshots": False}),
        "library": OwnLibrary(connection_ref="main", base_url=BASE, api_key=SecretStr(key), bound_user=None),
        "never": never, "fit": FitSettings(), "crop_limit": .35, "zone": "UTC", "seconds": 60, "lead": 2, **changes})


class HomeImmich(Library):
    """`away`: it does not answer. `kept_out`: what an exclusion answers for, by album ref."""

    def __init__(self, rows=(), *, seed: int = 7) -> None:
        super().__init__(rows, seed=seed)
        self.away = False
        self.refuses = False
        self.faces: dict[str, list[dict]] = {}
        self.kept_out: dict[str, set[str]] = {}
        self.asks: list[dict] = []
        self.opened: list[str] = []
        self.originals: dict[str, bytes] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self.away:
            raise httpx.ConnectError("away", request=request)
        if self.refuses:
            return httpx.Response(401, json={"message": "Invalid API key"})
        if path == "/api/search/random":
            body = json.loads(request.content)
            self.asks.append(body)
            rows = [row for row in self.rows if self.matches(row, body)]
            self.random.shuffle(rows)
            return self.json(rows[:body["size"]])
        if path == "/api/search/metadata" and "id" in (body := json.loads(request.content)):
            [album] = body.get("albumIds", [None])
            rows = [row for row in self.rows if row["id"] == body["id"]
                    and (album is None or row["id"] in self.kept_out.get(album, ()))
                    and body.get("originalFileName", "") in row.get("originalFileName", "")
                    and (album is not None or "originalFileName" in body)]
            return self.json({"assets": {"items": rows, "nextPage": None}})
        if path == "/api/faces":
            return self.json(self.faces.get(request.url.params["id"], []))
        if path.endswith("/original") and (data := self.originals.get(path.split("/")[3])) is not None and "range" in request.headers:
            start, last = map(int, request.headers["range"].removeprefix("bytes=").split("-"))
            part = data[start:last + 1]
            return httpx.Response(206, content=part, headers={
                "content-range": f"bytes {start}-{start + len(part) - 1}/{len(data)}", "content-type": "video/mp4"})
        if path.endswith("/thumbnail"):
            return httpx.Response(200, content=preview(path), headers={"content-type": "image/jpeg"})
        return super().handle(request)

    def open(self, secret: ConnectionSecret) -> ImmichClient:
        self.opened.append(secret.api_key.get_secret_value())
        return ImmichClient.for_connection(secret, transport=httpx.MockTransport(self.handle))


class Nobody:
    """`Clips` of a Pi without a service, in a library with no video that plays as it was recorded."""

    async def clip(self, wanted) -> Clip:
        raise NotDone("unreadable")

    async def file(self, sha256: str):
        raise NotDone("gone")
        yield b""


def preview(name: str) -> bytes:
    """A small landscape JPEG of its own for each photo."""
    colour = hash(name)
    output = io.BytesIO()
    Image.new("RGB", (160, 90), (colour & 255, colour >> 8 & 255, colour >> 16 & 255)).save(output, "JPEG")
    return output.getvalue()


def face(left: float, right: float) -> dict:
    """A face over those fractions of a photo's width, as Immich answers it."""
    return {"boundingBoxX1": int(left * 1000), "boundingBoxX2": int(right * 1000), "boundingBoxY1": 100,
            "boundingBoxY2": 400, "imageWidth": 1000, "imageHeight": 563}


def photos(*numbers: int, **changes) -> list[dict]:
    """Landscape photos of the Frame's own shape."""
    return [asset(number, **{"width": 3840, "height": 2160, "originalFileName": f"photo{number}.jpg", **changes})
            for number in numbers]


__all__ = ["LANDSCAPE", "PORTRAIT", "HomeImmich", "Nobody", "face", "frame", "photos", "preview", "query", "ref", "setup"]
