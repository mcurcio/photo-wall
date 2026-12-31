"""A lived-in house for looking at the whole console: two walls of six Frames fed by four Nodes, photos on
them, a connected photo library, Photo sources, Scenes, Schedules, the Default Scene, room lights and
releases, so every page holds what it holds in daily use rather than its empty state.

It is home_house.py's `House` with a place on a wall for each Frame, and the rest written through each
owner's own store or served with the contract's shape where another test already serves it (releases,
Home Assistant's states, thumbnails' bytes). `ROUTES` is every page of the console on it.
"""
from __future__ import annotations

import colorsys
import io
import math
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha1

from home_house import House, off_thread
from operator_harness import operator_server
from photo_seed import KEY as _KEY  # noqa: F401  (the fixture key's one home)
from photo_seed import album, connected, filled, listed, person, saved_source, shaped
from photo_seed import library_of as worker_library
from PIL import Image, ImageDraw
from support.frames import frame_create
from support.house_time import daily
from support.node_statements import display_state, port_out, port_state
from test_house_lights_browser import CONSOLE, SPOT, WINDOW_METER, _states
from test_releases_browser import Releases

from central.coordination import Coordinator
from central.photo_library.model import InPool, SourceQuery
from central.runtime import Contribution, Program, Scene
from contracts.layers import DisplayWord, PlayerWord

# Each Frame's wall and place, in millimetres.
PLACES = {
    "fireplace": ("living-room", 1300, 300), "left": ("living-room", 0, 300), "right": ("living-room", 2700, 300),
    "hall": ("hallway", 0, 0), "stairs": ("hallway", 1300, 400), "landing": ("hallway", 2600, 800),
}
NAMES = {"fireplace": "Fireplace", "left": "Living room left", "right": "Living room right",
         "hall": "Hall", "stairs": "Stairs", "landing": "Upstairs landing"}
TITLES = ("lake", "ridge", "harbour", "dunes", "orchard", "coast")


class LivedInHouse(House):
    """`House` whose Frames hang where PLACES says."""

    def frame(self, frame_id: str, name: str) -> None:
        surface, x_mm, y_mm = PLACES[frame_id]
        self.registry.create_frame(frame_create(frame_id, name=name, surface_id=surface, x_mm=x_mm, y_mm=y_mm),
                                   by="console")

    def plays(self, scene_id: str, *frame_ids: str) -> None:
        """Nothing of its own: what plays here is the Default Scene and the Schedules (`_show`), as in a home."""


@lru_cache(maxsize=256)
def landscape(seed: str, width: int = 480, height: int = 320) -> bytes:
    """A made-up landscape (sky, sun, three ridges) in colours of `seed`'s own: it reads as a photo at any size."""
    digest = sha1(seed.encode()).digest()
    hue = digest[0] / 255
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)

    def colour(h, s, v):
        return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h % 1, s, v))

    for y in range(height):
        t = y / height
        draw.line([(0, y), (width, y)], fill=colour(hue + 0.12 * t, 0.55 - 0.3 * t, 0.55 + 0.4 * t))
    sun = width * (0.2 + 0.6 * digest[1] / 255)
    draw.ellipse([sun - 22, height * 0.28, sun + 22, height * 0.28 + 44], fill=colour(hue + 0.12, 0.12, 1))
    for ridge in range(3):
        base = height * (0.52 + 0.15 * ridge)
        phase = digest[2 + ridge] / 20
        points = [(x, base + 26 * math.sin(x / (46 + 20 * ridge) + phase) + 9 * math.sin(x / 13 + phase))
                  for x in range(0, width + 8, 8)]
        draw.polygon([*points, (width, height), (0, height)], fill=colour(hue + 0.45, 0.45, 0.52 - 0.15 * ridge))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=86)
    return out.getvalue()


def serve_photos(page) -> None:
    """Central's thumbnail route answered in the browser: a landscape of each photo's own."""
    page.route("**/v1/operator/library/thumbnails/**", lambda route: route.fulfill(
        status=200, content_type="image/jpeg", body=landscape(route.request.url.split("?", 1)[0].rsplit("/", 1)[-1])))


def _library(registry) -> str:
    """A connected library with its lists, and three saved Photo sources that hold photos."""
    library = worker_library(registry)
    ref = connected(library)
    listed(library, ref, people=[person(1, "Anna"), person(2, "Ben"), person(3, "Grandma")],
           albums=[album(1, "Iceland 2025", 412), album(2, "Garden", 96), album(3, "Christmas", 230)])
    newest = 1_790_000_000.0
    shapes = ((6000, 4000), (4032, 3024), (3840, 2160), (3024, 4032), (6000, 4000), (4032, 3024))
    for index, (name, query) in enumerate((
            ("everyone", SourceQuery(connection_ref=ref)),
            ("favourites", SourceQuery(connection_ref=ref, favourites_only=True)),
            ("iceland", SourceQuery(connection_ref=ref, albums=(album(1, "").album_ref,))))):
        saved_source(registry, library, name, query)
        filled(library, query.pool_key(), [
            InPool(asset=shaped(ref, 0x900 + 0x100 * index + n, *shapes[n % len(shapes)], newest - n * 40_000,
                                kind="video" if n % 7 == 6 else "image")) for n in range(36)])
    return ref


def _show(registry) -> None:
    """Three Scenes, two Schedules, and the Default Scene, which plays on every Frame now."""
    runtime = Coordinator(registry.db, registry.clock).runtime
    for scene_id, source, frames in (("evenings", "favourites", ("fireplace", "left", "right")),
                                     ("mornings", "everyone", tuple(PLACES)),
                                     ("iceland-trip", "iceland", ("hall", "stairs"))):
        runtime.command("set_scene", Scene(scene_id=scene_id, loop=True, cycle_seconds=60, contributions=tuple(
            Contribution(target=f"frame:{frame}", role=frame, source_refs=(f"{source}:1",), after_end="keep_this_photo")
            for frame in sorted(frames))),
            by="console")
    for name, scene_id, when in (("Mornings", "mornings", daily("07:00", "10:00", ("mon", "tue", "wed", "thu", "fri"))),
                                 ("Evenings", "evenings", daily("17:00", "23:00"))):
        runtime.command("create_program", Program(program_id=name.lower(), name=name, scene_id=scene_id, when=when), registry.clock.utc(), by="console")
    runtime.command("set_default_scene", "mornings", registry.clock.utc(), by="console")


def furnish(registry, house, *, trouble: bool = False) -> dict:
    """The house's walls and content. With `trouble`, the hall's Node has a stopped Player and the landing's
    Node cannot be reached. Returns its Nodes by name."""
    _library(registry)
    house.hub()
    pis = {
        "chimney": house.pi("10000000a1b2c3", ("fireplace", NAMES["fireplace"])),
        "sofa": house.pi("10000000d4e5f6", ("left", NAMES["left"]), ("right", NAMES["right"])),
        "hall": house.pi("100000003f2a9c", ("hall", NAMES["hall"]), ("stairs", NAMES["stairs"])),
        "landing": house.pi("1000000077ab10", ("landing", NAMES["landing"])),
    }
    for index, pi in enumerate(pis.values()):
        house.shows(pi)
        for output_id in ("HDMI-A-1", "HDMI-A-2"):
            house.port_says(pi, port_state(output_id) if output_id in pi.frames else port_out(output_id))
            house.display_says(pi, display_state(output_id, DisplayWord.ON if output_id in pi.frames else DisplayWord.CANT_TELL))
        for number, frame_id in enumerate(pi.frames.values()):
            house.photo_on(pi, frame_id, TITLES[(index * 2 + number) % len(TITLES)])
    _show(registry)
    if trouble:
        Coordinator(registry.db, registry.clock).runtime.command(
            "activate", "iceland-trip", "now-iceland-trip", registry.clock.utc(), by="console")
        house.player_says(pis["hall"], PlayerWord.NOT_RESPONDING, "11111111-2222-3333-4444-555555555555.1")
        house.shows(pis["hall"], hall=False)
        house.verdict(pis["hall"], hall="app_absent")
        house.unreached(pis["landing"])
    return pis


def settings(page, origin) -> None:
    """What the Settings pages hold: two room lights, a Sensor and Home Assistant's states."""
    for path, body in (("/v1/operator/house/sensors/window-meter", WINDOW_METER),
                       ("/v1/operator/house/lights/bookshelf-spot", SPOT)):
        answer = page.request.put(origin + path, data=body, headers={**CONSOLE, "Origin": origin})
        assert answer.ok, (path, answer.status, answer.text())


@contextmanager
def lived_in_server(registry, page, *, trouble: bool = False):
    """Central on the browser harness with the lived-in house: yields `(origin, house, pis)`."""
    house = LivedInHouse(registry)
    with operator_server(registry.db, registry.clock) as origin:
        pis = furnish(registry, house, trouble=trouble)
        serve_photos(page)
        _states(page)
        Releases(page)
        yield origin, house, pis


def routes(pis) -> dict[str, str]:
    """Every page of the console on this house, by the name its picture takes."""
    node = pis["sofa"].device_id
    return {
        "home": "#/home", "wall": "#/wall", "wall-layout": "#/wall/layout",
        "frame-overview": "#/wall/frames/fireplace/overview", "frame-power": "#/wall/frames/fireplace/power",
        "frame-position": "#/wall/frames/fireplace/position", "frame-lighting": "#/wall/frames/fireplace/lighting",
        "frame-picture": "#/wall/frames/fireplace/picture",
        "frame-hardware": "#/wall/frames/fireplace/hardware",
        "now": "#/now", "show-scene": "#/now/show/scene", "show-review": "#/now/show/review",
        "scenes": "#/scenes", "scene-kind": "#/scenes/new/kind", "scene-edit-photos": "#/scenes/evenings/edit/photos",
        "scene-edit-frames": "#/scenes/evenings/edit/frames", "scene-edit-playback": "#/scenes/evenings/edit/playback",
        "scene-edit-review": "#/scenes/evenings/edit/review",
        "schedule": "#/schedule", "schedule-scene": "#/schedule/new/scene", "schedule-when": "#/schedule/new/when",
        "sources": "#/sources", "source-new": "#/sources/new/query", "source-edit": "#/sources/favourites/edit/query",
        "never-show": "#/never-show", "hardware": "#/hardware", "node": f"#/hardware/{node}",
        "releases": "#/releases", "update-wall": "#/releases/update/v9.0.0",
        "photo-library": "#/photo-library", "photo-fit": "#/photo-fit", "house": "#/house", "lights": "#/lights",
        "home-assistant": "#/home-assistant", "paper-profiles": "#/paper-profiles",
        "people-and-access": "#/people-and-access", "notifications": "#/notifications",
    }


__all__ = ["LivedInHouse", "furnish", "lived_in_server", "off_thread", "routes", "settings"]
