"""The DS core's video driver for its OpenGL renderers (melonDS DS: 3D graphics at 2 to 8 times the console's size).
A context of its own, without any window; the picture the core draws is read back when it is asked for (`read`).

libretro.py has such a driver, which needs PyOpenGL and copies every picture twice; this one only does what
emu.NdsEmu needs. Everything runs in the thread that builds the session (an OpenGL context belongs to one thread).
"""
import ctypes
from copy import deepcopy

import moderngl
import numpy as np
from libretro.api.video import (HardwareContext, PixelFormat, Rotation, retro_hw_get_current_framebuffer_t,
                                retro_hw_get_proc_address_t)
from libretro.drivers.video.driver import FrameBufferSpecial, VideoDriver

# The cracks between two pieces of a scenery (their edges do not meet to the pixel, which the console's own drawing
# rules hide): black lines. In the 3D layer such a pixel is empty, with something drawn on both of its sides: it takes
# its neighbour's colour. Done in the core's own program that puts the layers together, as it is compiled.
CRACK = b"""vec4 BG0Fetch(vec2 coord)
{
    return texture(BGLayerTex[0], coord);
}"""
FILLED = b"""vec4 BG0Fetch(vec2 coord)
{
    vec4 c = texture(BGLayerTex[0], coord);
    if (!uEnable3D || c.a > 0) return c;
    ivec2 size = textureSize(BGLayerTex[0], 0), p = ivec2(floor(coord * vec2(size)));
    if (any(lessThan(p, ivec2(1))) || any(greaterThanEqual(p, size - 1))) return c;
    vec4 l = texelFetch(BGLayerTex[0], p - ivec2(1, 0), 0), r = texelFetch(BGLayerTex[0], p + ivec2(1, 0), 0);
    if (l.a > 0 && r.a > 0) return l;
    vec4 u = texelFetch(BGLayerTex[0], p - ivec2(0, 1), 0), d = texelFetch(BGLayerTex[0], p + ivec2(0, 1), 0);
    if (u.a > 0 && d.a > 0) return u;
    return c;
}"""

CONTEXTS = frozenset((HardwareContext.NONE, HardwareContext.OPENGL_CORE, HardwareContext.OPENGL))


class GlVideo(VideoDriver):
    def __init__(self):
        self.fbo = self.callback = self.av = None
        self.started = False
        self.ctx = moderngl.create_context(require=330, standalone=True)   # (raises without a card for it)
        self.size = (0, 0)       # the last picture's
        self.soft = None         # (bytes, width, height, pitch): a picture the core drew itself, without OpenGL
        self._format, self._rotation, self._shared = PixelFormat.RGB1555, Rotation.NONE, False
        self._proc = retro_hw_get_proc_address_t(self.get_proc_address)
        self.filled = False      # the cracks' program found in this core, and changed
        self._source = None      # (the core's glShaderSource, kept alive)
        self._fb = retro_hw_get_current_framebuffer_t(lambda: self.current_framebuffer)

    # --- what the core asks ---
    def set_context(self, callback):
        if callback is None or HardwareContext(callback.context_type) not in CONTEXTS:
            return None
        self.callback = deepcopy(callback)
        self.callback.get_current_framebuffer = self._fb
        self.callback.get_proc_address = self._proc
        return deepcopy(self.callback)

    def get_proc_address(self, sym):
        at = (self.ctx.mglo._context.load_opengl_function(sym.decode()) or None) if sym and self.ctx else None
        return self.shader_source(at) if at and sym == b"glShaderSource" else at

    def shader_source(self, at):
        """glShaderSource for the core: the program that puts the layers together changed on its way (see CRACK)."""
        if self._source is None:
            kind = ctypes.WINFUNCTYPE(None, ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_int))
            real = kind(at)

            def source(shader, count, strings, lengths):
                texts = [strings[i] if not lengths or lengths[i] < 0 else strings[i][:lengths[i]] for i in range(count)]
                text = b"".join(texts)
                if CRACK in text and b"uEnable3D" in text:
                    self.filled = True
                    text = text.replace(CRACK, FILLED)
                real(shader, 1, (ctypes.c_char_p * 1)(text), None)
            self._source = kind(source)
        return ctypes.cast(self._source, ctypes.c_void_p).value

    @property
    def current_framebuffer(self):
        return self.fbo.glo if self.fbo else 0

    @property
    def needs_reinit(self):
        return not self.started

    def reinit(self):
        """The picture the core draws into, as large as it says it may need; the core told once that OpenGL is there."""
        cb = self.callback
        if not cb:
            return
        g = self.av.geometry
        size = (g.max_width, g.max_height)
        if self.fbo is None or self.fbo.size != size:
            if self.fbo:
                self.fbo.release()
            self.fbo = self.ctx.framebuffer(self.ctx.texture(size, 4), self.ctx.depth_renderbuffer(size))
        if not self.started:
            self.started = True
            if cb.context_reset:
                cb.context_reset()
        self.ctx.error   # (read: the core's own errors are not ours)

    def refresh(self, data, width, height, pitch):
        if data is FrameBufferSpecial.HARDWARE:
            self.size, self.soft = (width, height), None
        elif data is not FrameBufferSpecial.DUPE:
            self.size, self.soft = (width, height), (bytes(data), width, height, pitch)

    # --- what we ask ---
    def read(self):
        """The last picture, RGB rows from the top, or None before the first one."""
        w, h = self.size
        if self.soft:
            raw, w, h, pitch = self.soft
            return np.frombuffer(raw, np.uint8)[:pitch * h].reshape(h, pitch)[:, :w * 4].reshape(h, w, 4)[:, :, 2::-1]
        if not (self.fbo and w):
            return None
        a = np.frombuffer(self.fbo.read((0, 0, w, h), 3, alignment=1), np.uint8).reshape(h, w, 3)
        return a[::-1] if self.callback.bottom_left_origin else a

    def read_into(self, buffer, offset):
        """The last picture straight into `buffer`, its rows as they are: whether they go from the bottom up (None: the
        picture is not the graphics card's). One copy instead of three: 10 MB at the largest size."""
        w, h = self.size
        if self.soft or not (self.fbo and w):
            return None
        self.fbo.read_into(buffer, (0, 0, w, h), 3, alignment=1, write_offset=offset)
        return bool(self.callback.bottom_left_origin)

    def leave(self):
        """Before the core stops: it lets go of what it made in the context."""
        if self.started and self.callback.context_destroy:
            self.callback.context_destroy()
        self.started = False

    def close(self):
        if self.ctx:
            self.ctx.release()
            self.ctx = self.fbo = None

    def screenshot(self, prerotate=True):
        return None

    # --- the rest of the interface ---
    supported_contexts = property(lambda self: CONTEXTS)
    can_dupe = property(lambda self: True)
    hw_render_interface = property(lambda self: None)

    @property
    def preferred_context(self):
        return HardwareContext.OPENGL_CORE

    def active_context(self):
        return HardwareContext(self.callback.context_type) if self.ctx and self.callback else HardwareContext.NONE

    def get_software_framebuffer(self, width, size, flags):
        return None

    @property
    def rotation(self):
        return self._rotation

    @rotation.setter
    def rotation(self, v):
        self._rotation = v

    @property
    def pixel_format(self):
        return self._format

    @pixel_format.setter
    def pixel_format(self, v):
        self._format = v

    @property
    def shared_context(self):
        return self._shared

    @shared_context.setter
    def shared_context(self, v):
        self._shared = bool(v)

    @property
    def geometry(self):
        return deepcopy(self.av.geometry) if self.av else None

    @geometry.setter
    def geometry(self, g):
        for k in ("base_width", "base_height", "aspect_ratio"):
            setattr(self.av.geometry, k, getattr(g, k))

    @property
    def system_av_info(self):
        return deepcopy(self.av) if self.av else None

    @system_av_info.setter
    def system_av_info(self, v):
        self.av = deepcopy(v)
        self.reinit()
