"""UI QA snapshots. Linux X11 uses only the standard library, no app dependency."""
import ctypes as c
import struct
import sys
import zlib
from pathlib import Path


def save_widget(widget, path):
    widget.update_idletasks()
    if sys.platform == "win32":
        from PIL import ImageGrab
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        ImageGrab.grab(bbox=(x, y, x + widget.winfo_width(), y + widget.winfo_height()), include_layered_windows=True).save(path)
        return
    lib = c.CDLL("libX11.so.6")
    display_type, window_type = c.c_void_p, c.c_ulong
    class XImage(c.Structure):
        _fields_ = [(name, c.c_int) for name in ("width", "height", "xoffset", "format")] + [("data", c.c_void_p)] + [
            (name, c.c_int) for name in ("byte_order", "bitmap_unit", "bitmap_bit_order", "bitmap_pad", "depth", "bytes_per_line", "bits_per_pixel")] + [
            (name, window_type) for name in ("red_mask", "green_mask", "blue_mask")]
    lib.XOpenDisplay.argtypes = [c.c_char_p]
    lib.XOpenDisplay.restype = display_type
    lib.XGetImage.argtypes = [display_type, window_type, c.c_int, c.c_int, c.c_uint, c.c_uint, window_type, c.c_int]
    lib.XGetImage.restype = c.POINTER(XImage)
    lib.XDestroyImage.argtypes = [c.POINTER(XImage)]
    lib.XCloseDisplay.argtypes = [display_type]
    display = lib.XOpenDisplay(None)
    if not display:
        raise RuntimeError("X11 display unavailable")
    value = None
    try:
        value = lib.XGetImage(display, widget.winfo_id(), 0, 0, widget.winfo_width(), widget.winfo_height(), 0xffffffff, 2)
        if not value:
            raise RuntimeError("X11 snapshot unavailable")
        image = value.contents
        if image.bits_per_pixel != 32 or image.byte_order != 0 or image.red_mask != 0xff0000:
            raise RuntimeError("Unsupported X11 pixel format")
        raw = c.string_at(image.data, image.bytes_per_line * image.height)
        rows = []
        for y in range(image.height):
            line = raw[y * image.bytes_per_line:y * image.bytes_per_line + image.width * 4]
            rgb = bytearray(image.width * 3)
            rgb[0::3], rgb[1::3], rgb[2::3] = line[2::4], line[1::4], line[0::4]
            rows.append(b"\0" + rgb)
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", image.width, image.height, 8, 2, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")
        Path(path).write_bytes(png)
    finally:
        if value:
            lib.XDestroyImage(value)
        lib.XCloseDisplay(display)
