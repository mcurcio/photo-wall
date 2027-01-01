"""HEIC and HEIF read with the system's libheif, for Pillow (decision 0068). A Pi has Debian's libheif and no Python
binding of it; the calls below are its stable C interface (libheif/heif.h). One image a file, its first."""
from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_char_p, c_int, c_size_t, c_uint8, c_void_p
from typing import Final

from PIL import Image, ImageFile

LIBRARY: Final = "libheif.so.1"
_RGB: Final = 1                         # heif_colorspace_RGB
_INTERLEAVED_RGB: Final = 10            # heif_chroma_interleaved_RGB, and heif_channel_interleaved
_HDR_TRANSFERS: Final = frozenset({16, 18})         # PQ and HLG, which nothing here tone-maps
_BRANDS: Final = (b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1")


class _Error(ctypes.Structure):
    _fields_ = [("code", c_int), ("subcode", c_int), ("message", c_char_p)]


class _Nclx(ctypes.Structure):
    _fields_ = [("version", c_uint8), ("primaries", c_int), ("transfer", c_int)]       # and more, unread


def _bound(path: str) -> ctypes.CDLL:
    lib = ctypes.CDLL(path)
    for name, answer, asks in (
        ("heif_init", _Error, [c_void_p]),
        ("heif_context_alloc", c_void_p, []),
        ("heif_context_free", None, [c_void_p]),
        ("heif_context_read_from_memory_without_copy", _Error, [c_void_p, c_char_p, c_size_t, c_void_p]),
        ("heif_context_get_primary_image_handle", _Error, [c_void_p, POINTER(c_void_p)]),
        ("heif_image_handle_release", None, [c_void_p]),
        ("heif_image_handle_get_width", c_int, [c_void_p]),
        ("heif_image_handle_get_height", c_int, [c_void_p]),
        ("heif_image_handle_get_raw_color_profile_size", c_size_t, [c_void_p]),
        ("heif_image_handle_get_raw_color_profile", _Error, [c_void_p, c_void_p]),
        ("heif_image_handle_get_nclx_color_profile", _Error, [c_void_p, POINTER(POINTER(_Nclx))]),
        ("heif_nclx_color_profile_free", None, [POINTER(_Nclx)]),
        ("heif_decode_image", _Error, [c_void_p, POINTER(c_void_p), c_int, c_int, c_void_p]),
        ("heif_image_get_plane_readonly", c_void_p, [c_void_p, c_int, POINTER(c_int)]),
        ("heif_image_release", None, [c_void_p]),
    ):
        function = getattr(lib, name)
        function.restype, function.argtypes = answer, asks
    _done(lib.heif_init(None))
    return lib


def _done(error: _Error) -> None:
    if error.code != 0:
        raise OSError("heif_unreadable")


def register(library: str = LIBRARY) -> None:
    """Pillow opens HEIF from now on. OSError when the library is not there."""
    lib = _bound(library)

    class HeifFile(ImageFile.ImageFile):
        """Its size and colours are read when it is opened, its pixels when they are asked for. libheif turns the
        picture upright itself."""
        format = "HEIF"
        format_description = "HEIF"

        def _open(self) -> None:
            self._file = self.fp.read()
            with _Primary(lib, self._file) as primary:
                self._size, self._mode = primary.size, "RGB"
                if primary.transfer in _HDR_TRANSFERS:
                    raise OSError("heif_hdr")
                if primary.icc:
                    self.info["icc_profile"] = primary.icc

        def load(self) -> Image.core.PixelAccess | None:
            if self._file is not None:
                with _Primary(lib, self._file) as primary:
                    self.im = primary.pixels().im
                self._file = None
                self.tile = []
            return super().load()

    Image.register_open("HEIF", HeifFile, lambda head: head[4:8] == b"ftyp" and head[8:12] in _BRANDS)


class _Primary:
    """A file's first image, while it is open."""

    def __init__(self, lib: ctypes.CDLL, file: bytes) -> None:
        self._lib, self._file = lib, file
        self._context, self._handle = c_void_p(), c_void_p()

    def __enter__(self) -> _Primary:
        try:
            self._context = c_void_p(self._lib.heif_context_alloc())
            _done(self._lib.heif_context_read_from_memory_without_copy(self._context, self._file, len(self._file), None))
            _done(self._lib.heif_context_get_primary_image_handle(self._context, byref(self._handle)))
        except OSError:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        if self._handle:
            self._lib.heif_image_handle_release(self._handle)
        if self._context:
            self._lib.heif_context_free(self._context)

    @property
    def size(self) -> tuple[int, int]:
        return self._lib.heif_image_handle_get_width(self._handle), self._lib.heif_image_handle_get_height(self._handle)

    @property
    def icc(self) -> bytes | None:
        size = self._lib.heif_image_handle_get_raw_color_profile_size(self._handle)
        if not 0 < size <= 1024**2:
            return None
        profile = ctypes.create_string_buffer(size)
        _done(self._lib.heif_image_handle_get_raw_color_profile(self._handle, profile))
        return profile.raw

    @property
    def transfer(self) -> int | None:
        found = POINTER(_Nclx)()
        if self._lib.heif_image_handle_get_nclx_color_profile(self._handle, byref(found)).code != 0 or not found:
            return None
        transfer = int(found.contents.transfer)
        self._lib.heif_nclx_color_profile_free(found)
        return transfer

    def pixels(self) -> Image.Image:
        decoded, stride = c_void_p(), c_int()
        _done(self._lib.heif_decode_image(self._handle, byref(decoded), _RGB, _INTERLEAVED_RGB, None))
        try:
            plane = self._lib.heif_image_get_plane_readonly(decoded, _INTERLEAVED_RGB, byref(stride))
            if not plane:
                raise OSError("heif_unreadable")
            rows = (c_uint8 * (stride.value * self.size[1])).from_address(plane)
            return Image.frombuffer("RGB", self.size, rows, "raw", "RGB", stride.value, 1).copy()
        finally:
            self._lib.heif_image_release(decoded)


__all__ = ["LIBRARY", "register"]
