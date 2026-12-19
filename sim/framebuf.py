"""
sim/framebuf.py — MicroPython framebuf.FrameBuffer (MONO_HLSB) shim for Graphics._glyphs().
"""

from PIL import Image, ImageDraw, ImageFont

MONO_VLSB = 0
MONO_HLSB = 3
MONO_HMSB = 4
RGB565 = 1
GS4_HMSB = 2
GS8 = 6

_FONT = ImageFont.load_default()


class FrameBuffer:
    def __init__(self, buffer, width: int, height: int, format: int, stride: int = None):
        self.buf = buffer
        self.width = int(width)
        self.height = int(height)
        self.format = format
        self.stride = stride or width

    def fill(self, c: int):
        val = 0xFF if c else 0x00
        for i in range(len(self.buf)):
            self.buf[i] = val

    def pixel(self, x: int, y: int, c: int = None):
        if not (0 <= x < self.width and 0 <= y < self.height):
            return 0
        if self.format == MONO_HLSB:
            bpr = (self.width + 7) // 8
            idx = y * bpr + (x >> 3)
            bit = 0x80 >> (x & 7)
            if c is None:
                return 1 if (self.buf[idx] & bit) else 0
            if c:
                self.buf[idx] |= bit
            else:
                self.buf[idx] &= ~bit
        return 0

    def text(self, s: str, x: int, y: int, c: int = 1):
        if not s:
            return
        img = Image.new("1", (self.width, self.height), 0)
        draw = ImageDraw.Draw(img)
        # Render each char into an 8x8 box cleanly
        draw.text((x, y - 2), s, fill=1, font=_FONT)
        px = img.load()
        for py in range(self.height):
            for pxx in range(self.width):
                if px[pxx, py]:
                    self.pixel(pxx, py, 1 if c else 0)
