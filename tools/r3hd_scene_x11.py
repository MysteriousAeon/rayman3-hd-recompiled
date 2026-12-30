#!/usr/bin/env python3
"""D-498: the 3D window's drawing on Linux: the interface of tools/scene_gl/r3hd_scene_gl.cpp (OpenGL 1.1), through the system's libGL and
libX11. No compiled part, so it suits every Python and processor. tools/r3hd_scene_gl.py is its only user and describes the calls.

A context belongs to one X window: the viewport the editor's toolkit made, or for tests a window of its own that is never shown, drawing into a
framebuffer object. All data is checked for type, size and finite numbers, and kept here while it is needed. Nothing is drawn in a loop.
"""
import array
import ctypes as c
import ctypes.util
import math

LIMITS = {"texture_side": 4096, "offscreen_side": 4096, "viewport_side": 16384, "batch_vertices": 4 << 20, "overlay_vertices": 262144, "context_bytes": 1 << 30,
          "handles": 65536, "coordinate": 1.0e9, "alpha_ref": 0.7529, "readbacks": 1, "contexts": 8}
__version__ = "1"
P, I, U, F, UL = c.c_void_p, c.c_int, c.c_uint, c.c_float, c.c_ulong
TRIANGLES, LINES, POINTS, FLOAT, UBYTE, RGBA, TEX2D = 4, 1, 0, 0x1406, 0x1401, 0x1908, 0x0DE1
VERTEX, COLOR, TEXCOORD = 0x8074, 0x8076, 0x8078
FB, RB = 0x8D40, 0x8D41
_gl = _x = None


class Attributes(c.Structure):   # XWindowAttributes
    _fields_ = [(n, I) for n in ("x", "y", "width", "height", "border", "depth")] + [("visual", P), ("root", UL)] + \
        [(n, I) for n in ("cls", "bit_gravity", "win_gravity", "backing_store")] + [("planes", UL), ("pixel", UL), ("save_under", I), ("colormap", UL)] + \
        [("map_installed", I), ("map_state", I), ("all_events", c.c_long), ("your_events", c.c_long), ("not_passed_on", c.c_long), ("redirect", I), ("screen", P)]


class VisualInfo(c.Structure):   # XVisualInfo
    _fields_ = [("visual", P), ("id", UL), ("screen", I), ("depth", I), ("cls", I), ("red", UL), ("green", UL), ("blue", UL), ("colormap_size", I), ("bits", I)]


ErrorHandler = c.CFUNCTYPE(I, P, P)


def _libraries():
    global _gl, _x
    if _gl:
        return _gl, _x
    try:
        x = c.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        gl = c.CDLL(ctypes.util.find_library("GL") or "libGL.so.1")
    except OSError as e:
        raise RuntimeError(f"this system has no OpenGL for X11 windows ({e})")
    for lib, rows in ((x, {"XOpenDisplay": (P, c.c_char_p), "XCloseDisplay": (I, P), "XGetWindowAttributes": (I, P, UL, c.POINTER(Attributes)), "XVisualIDFromVisual": (UL, P),
                           "XGetVisualInfo": (c.POINTER(VisualInfo), P, c.c_long, c.POINTER(VisualInfo), c.POINTER(I)), "XFree": (I, P), "XSync": (I, P, I),
                           "XSetErrorHandler": (P, P), "XDefaultScreen": (I, P), "XRootWindow": (UL, P, I), "XCreateColormap": (UL, P, UL, P, I),
                           "XCreateWindow": (UL, P, UL, I, I, U, U, U, I, U, P, UL, P), "XDestroyWindow": (I, P, UL)}),
                      (gl, {"glXChooseVisual": (c.POINTER(VisualInfo), P, I, P), "glXGetConfig": (I, P, c.POINTER(VisualInfo), I, c.POINTER(I)),
                            "glXCreateContext": (P, P, c.POINTER(VisualInfo), P, I), "glXDestroyContext": (None, P, P), "glXMakeCurrent": (I, P, UL, P), "glXSwapBuffers": (None, P, UL),
                            "glXGetProcAddressARB": (P, c.c_char_p), "glGetString": (c.c_char_p, U), "glGetError": (U,), "glGenTextures": (None, I, P), "glDeleteTextures": (None, I, P),
                            "glBindTexture": (None, U, U), "glPixelStorei": (None, U, I), "glTexParameteri": (None, U, U, I),
                            "glTexImage2D": (None, U, I, I, I, I, I, U, U, P), "glViewport": (None, I, I, I, I), "glClearColor": (None, F, F, F, F), "glClear": (None, U),
                            "glDepthMask": (None, c.c_ubyte), "glMatrixMode": (None, U), "glLoadMatrixf": (None, P), "glEnable": (None, U), "glDisable": (None, U), "glDepthFunc": (None, U),
                            "glEnableClientState": (None, U), "glDisableClientState": (None, U), "glAlphaFunc": (None, U, F), "glBlendFunc": (None, U, U), "glPolygonOffset": (None, F, F),
                            "glVertexPointer": (None, I, U, I, P), "glTexCoordPointer": (None, I, U, I, P), "glColorPointer": (None, I, U, I, P), "glDrawArrays": (None, U, I, I),
                            "glColor4f": (None, F, F, F, F), "glLineWidth": (None, F), "glPointSize": (None, F), "glLineStipple": (None, I, c.c_ushort), "glFinish": (None,),
                            "glReadPixels": (None, I, I, I, I, U, U, P)})):
        for name, (result, *args) in rows.items():
            f = getattr(lib, name)
            f.restype, f.argtypes = result, args
    _gl, _x = gl, x
    return gl, x


def _numbers(values, n, low, high, what):
    out = [float(v) for v in values]
    if len(out) != n or not all(math.isfinite(v) and low <= v <= high for v in out):
        raise ValueError(f"{what} must be {n} finite numbers in [{low:g}, {high:g}]")
    return (F * n)(*out)


def _held(data, kind, what):
    """A copy of a buffer of float32 ('f') or bytes ('B') that OpenGL can read from, and its number of items."""
    try:
        m = memoryview(data)
    except TypeError:
        raise TypeError(f"{what} must be a contiguous buffer") from None
    if m.format.lstrip("<=@") != kind or m.itemsize != (4 if kind == "f" else 1) or not m.c_contiguous:
        raise TypeError(f"{what} must hold {'float32 items' if kind == 'f' else 'bytes'}")
    raw = m.tobytes()
    if kind == "f" and raw:
        values = array.array("f", raw)
        if not (-LIMITS["coordinate"] <= min(values) and max(values) <= LIMITS["coordinate"] and math.isfinite(math.fsum(values))):
            raise ValueError(f"{what} holds a value that is not finite or out of range")
    return raw, len(raw) // m.itemsize


def _vertices(pos, group, limit):
    raw, n = _held(pos, "f", "positions")
    if n % 3 or not group <= n // 3 <= limit or n // 3 % group:
        raise ValueError(f"positions must hold {group}..{limit} vertices in groups of {group}")
    return raw, n // 3


class Context:
    live = {}   # window -> context: one context per window

    def __init__(self, *, hwnd=None, offscreen=None):
        self.d = self.rc = self.own = None
        self.window, self.size = 0, None
        if (hwnd is None) == (offscreen is None):
            raise TypeError("give exactly one of hwnd= (the editor's own window) or offscreen=(w, h)")
        gl, x = self.gl, self.x = _libraries()
        if offscreen is not None:
            self.size = tuple(int(v) for v in offscreen)
            if len(self.size) != 2 or not all(1 <= v <= LIMITS["offscreen_side"] for v in self.size):
                raise ValueError("offscreen size must be 1..4096 per side")
        elif hwnd in Context.live:
            raise ValueError("this window already has an OpenGL context")
        if len(Context.live) >= LIMITS["contexts"]:
            raise RuntimeError("too many OpenGL contexts are open in this process")
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise RuntimeError("the X display cannot be opened")
        faults = []
        self.handler = ErrorHandler(lambda _d, _e: faults.append(1) or 0)   # Xlib's own handler would end the program
        before = x.XSetErrorHandler(c.cast(self.handler, P))
        try:
            info = self._window(hwnd)
            self.rc = gl.glXCreateContext(self.d, info, None, 1) if info else None
            if info:
                x.XFree(info)
            x.XSync(self.d, 0)
            if not self.rc or faults or not gl.glXMakeCurrent(self.d, self.window, self.rc):
                raise RuntimeError("OpenGL cannot draw into this window")
            x.XSync(self.d, 0)
            if faults:
                raise RuntimeError("OpenGL cannot draw into this window")
            text = [(gl.glGetString(e) or b"").decode("utf-8", "replace")[:200] for e in (0x1F00, 0x1F01, 0x1F02)]
            self.about = dict(zip(("vendor", "renderer", "version"), text))
            self.fbo = self._target() if self.size else None
        except Exception:
            self.close()
            raise
        finally:
            x.XSetErrorHandler(before)
        Context.live[self.window] = self
        self.textures, self.batches, self.next, self.bytes = {}, {}, 1, 0
        self.open, self.frame, self.reads = False, None, 0

    def _window(self, hwnd):
        """The window's own visual, if OpenGL can draw into it with two buffers and a depth buffer."""
        gl, x, d = self.gl, self.x, self.d
        if hwnd is None:
            wanted = (I * 12)(4, 5, 8, 8, 9, 8, 10, 8, 12, 24, 0, 0)   # RGBA, double buffer, 8 bits a colour, depth 24
            info = gl.glXChooseVisual(d, x.XDefaultScreen(d), wanted)
            if info:
                root = x.XRootWindow(d, info[0].screen)
                look = (UL * 15)()   # XSetWindowAttributes in words of 8 bytes: only the border (3) and the colormap (12) are named
                look[12] = x.XCreateColormap(d, root, info[0].visual, 0)
                self.window = self.own = x.XCreateWindow(d, root, 0, 0, 16, 16, 0, info[0].depth, 1, info[0].visual, 1 << 3 | 1 << 13, look)
            return info
        a = Attributes()
        if not isinstance(hwnd, int) or hwnd <= 0 or not x.XGetWindowAttributes(d, hwnd, a):
            raise ValueError("hwnd is not a live window")
        self.window, n = hwnd, I()
        info = x.XGetVisualInfo(d, 1, VisualInfo(id=x.XVisualIDFromVisual(a.visual)), n)
        value = I()

        def has(what):
            return gl.glXGetConfig(d, info, what, value) == 0 and value.value
        if not info or not (has(1) and has(4) and has(5) and has(12) >= 16):
            raise RuntimeError("this display's windows have no OpenGL with a depth buffer")
        return info

    def _target(self):
        def f(name, result, *args):
            at = self.gl.glXGetProcAddressARB(name.encode()) or self.gl.glXGetProcAddressARB(name.encode() + b"EXT")
            if not at:
                raise RuntimeError("framebuffer objects are not available")
            return c.CFUNCTYPE(result, *args)(at)
        fbo, rb = U(), (U * 2)()
        f("glGenFramebuffers", None, I, P)(1, c.byref(fbo))
        self.bind = f("glBindFramebuffer", None, U, U)
        self.bind(FB, fbo)
        f("glGenRenderbuffers", None, I, P)(2, rb)
        for name, form, place in zip(rb, (0x8058, 0x81A6), (0x8CE0, 0x8D00)):   # RGBA8 colour, 24-bit depth
            f("glBindRenderbuffer", None, U, U)(RB, name)
            f("glRenderbufferStorage", None, U, U, I, I)(RB, form, *self.size)
            f("glFramebufferRenderbuffer", None, U, U, U, U)(FB, place, RB, name)
        if f("glCheckFramebufferStatus", U, U)(FB) != 0x8CD5:
            raise RuntimeError("framebuffer incomplete")
        return fbo

    def _use(self, frame=None):
        if not self.rc:
            raise RuntimeError("the OpenGL context is closed")
        if frame is not None and self.open != frame:
            raise RuntimeError("no frame is open (begin first)" if frame else "end the frame first")
        if not self.gl.glXMakeCurrent(self.d, self.window, self.rc):
            raise RuntimeError("the OpenGL context could not be made current")
        return self.gl

    def make_current(self):
        self._use()

    def _room(self, add):
        if len(self.textures) + len(self.batches) >= LIMITS["handles"] or self.bytes + add > LIMITS["context_bytes"]:
            raise ValueError("the context's memory limit would be exceeded")

    def _keep(self, where, what, size):
        self.bytes += size
        self.next += 1
        where[self.next - 1] = (what, size)
        return self.next - 1

    def texture(self, w, h, rgba):
        gl = self._use(False)
        if not (1 <= w <= LIMITS["texture_side"] and 1 <= h <= LIMITS["texture_side"]):
            raise ValueError("texture size must be 1..4096 per side")
        raw, n = _held(rgba, "B", "texture data")
        if n != w * h * 4:
            raise ValueError("texture data must be exactly w*h*4 bytes")
        self._room(n)
        self._calm()
        name = U()
        gl.glGenTextures(1, c.byref(name))
        gl.glBindTexture(TEX2D, name)
        gl.glPixelStorei(0x0CF5, 1)
        for what, value in ((0x8191, 1), (0x2801, 0x2703), (0x2800, 0x2601), (0x2802, 0x2901), (0x2803, 0x2901)):   # mipmaps, linear, repeated
            gl.glTexParameteri(TEX2D, what, value)
        gl.glTexImage2D(TEX2D, 0, RGBA, w, h, 0, RGBA, UBYTE, raw)
        gl.glBindTexture(TEX2D, 0)
        if gl.glGetError():
            gl.glDeleteTextures(1, c.byref(name))
            raise RuntimeError("the texture upload failed")
        return self._keep(self.textures, name, n)

    def _calm(self):
        for _ in range(64):
            if not self.gl.glGetError():
                break

    def batch(self, texture, pos, uv, col):
        self._use()
        if texture and texture not in self.textures:
            raise ValueError("unknown texture handle")
        p, n = _vertices(pos, 3, LIMITS["batch_vertices"])
        u, m = _held(uv, "f", "uvs")
        k, b = _held(col, "B", "colours")
        if m != n * 2 or b != n * 4:
            raise ValueError("uvs must hold one pair and colours four bytes per vertex")
        self._room(n * 24)
        return self._keep(self.batches, (texture, p, u, k, n), n * 24)

    def lines(self, pos):
        self._use()
        p, n = _vertices(pos, 2, LIMITS["batch_vertices"])
        self._room(n * 12)
        return self._keep(self.batches, (None, p, None, None, n), n * 12)

    def release(self, handle):
        gl = self._use(False)
        for where in (self.textures, self.batches):
            if handle in where:
                what, size = where.pop(handle)
                self.bytes -= size
                if where is self.textures:
                    gl.glDeleteTextures(1, c.byref(what))
                return
        raise ValueError("unknown handle")

    def begin(self, w, h, clear, projection, view):
        gl = self._use()
        if self.open:
            raise RuntimeError("a frame is already open")
        most = self.size or (LIMITS["viewport_side"],) * 2
        if not (1 <= w <= most[0] and 1 <= h <= most[1]):
            raise ValueError("frame size out of range for this context")
        clear = _numbers(clear, 3, 0, 1, "clear colour")
        projection, view = (_numbers(m, 16, -LIMITS["coordinate"], LIMITS["coordinate"], what) for m, what in ((projection, "projection"), (view, "view")))
        if self.fbo:
            self.bind(FB, self.fbo)
        gl.glViewport(0, 0, w, h)
        gl.glClearColor(*clear, 1)
        gl.glDepthMask(1)
        gl.glClear(0x4100)
        for mode, matrix in ((0x1701, projection), (0x1700, view)):
            gl.glMatrixMode(mode)
            gl.glLoadMatrixf(matrix)
        gl.glDisable(0x0B44)
        gl.glEnable(0x0B71)
        gl.glDepthFunc(0x0203)
        gl.glEnableClientState(VERTEX)
        self.open, self.frame = True, (w, h)

    def _reset(self):
        gl = self.gl
        gl.glDisableClientState(COLOR)
        gl.glDisableClientState(TEXCOORD)
        for what in (TEX2D, 0x0BC0, 0x0BE2, 0x8037, 0x0B24):   # texture, alpha test, blending, polygon offset, stipple
            gl.glDisable(what)
        gl.glDepthMask(1)
        gl.glEnable(0x0B71)
        gl.glBindTexture(TEX2D, 0)

    def draw(self, batch, mode, backdrop):
        gl = self._use(True)
        if batch not in self.batches or self.batches[batch][0][0] is None:
            raise ValueError("unknown triangle batch handle")
        if mode not in (0, 1, 2, 3):
            raise ValueError("mode must be 0..3")
        texture, pos, uv, col, n = self.batches[batch][0]
        self._reset()
        if mode == 1:
            gl.glEnable(0x0BC0)
            gl.glAlphaFunc(0x0206, LIMITS["alpha_ref"])
        if backdrop or mode >= 2:
            gl.glEnable(0x0BE2)
            gl.glBlendFunc(0x0302, 1 if mode == 3 else 0x0303)
            gl.glDepthMask(0)
        elif mode == 0:
            gl.glEnable(0x8037)
            gl.glPolygonOffset(1, 1)
        if texture in self.textures:
            gl.glEnable(TEX2D)
            gl.glBindTexture(TEX2D, self.textures[texture][0])
        gl.glEnableClientState(COLOR)
        gl.glEnableClientState(TEXCOORD)
        gl.glVertexPointer(3, FLOAT, 0, pos)
        gl.glTexCoordPointer(2, FLOAT, 0, uv)
        gl.glColorPointer(4, UBYTE, 0, col)
        gl.glDrawArrays(TRIANGLES, 0, n)
        self._reset()

    def draw_lines(self, lines, rgb, width):
        gl = self._use(True)
        if lines not in self.batches or self.batches[lines][0][0] is not None:
            raise ValueError("unknown line set handle")
        rgb = _numbers(rgb, 3, 0, 1, "colour")
        if not 0.5 <= width <= 16:
            raise ValueError("line width must be 0.5..16")
        self._reset()
        gl.glColor4f(*rgb, 1)
        gl.glLineWidth(width)
        _, pos, _, _, n = self.batches[lines][0]
        gl.glVertexPointer(3, FLOAT, 0, pos)
        gl.glDrawArrays(LINES, 0, n)

    def _overlay(self, pos, col, kind, prepare):
        gl = self._use(True)
        if not len(pos) and not len(col):
            return
        p, n = _vertices(pos, 2 if kind == LINES else 1, LIMITS["overlay_vertices"])
        k, b = _held(col, "B", "colours")
        if b != n * 4:
            raise ValueError("colours must hold four bytes per vertex")
        self._reset()
        gl.glDisable(0x0B71)
        prepare(gl)
        gl.glEnableClientState(COLOR)
        gl.glVertexPointer(3, FLOAT, 0, p)
        gl.glColorPointer(4, UBYTE, 0, k)
        gl.glDrawArrays(kind, 0, n)
        self._reset()

    def overlay_lines(self, pos, col, width, factor, pattern):
        if not 0.5 <= width <= 16 or not 0 <= factor <= 256 or not 0 <= pattern <= 0xFFFF:
            raise ValueError("line width must be 0.5..16, stipple factor 0..256 and pattern 0..0xFFFF")

        def prepare(gl):
            gl.glLineWidth(width)
            if factor:
                gl.glEnable(0x0B24)
                gl.glLineStipple(factor, pattern)
        self._overlay(pos, col, LINES, prepare)

    def overlay_points(self, pos, col, size):
        if not 1 <= size <= 64:
            raise ValueError("point size must be 1..64")
        self._overlay(pos, col, POINTS, lambda gl: gl.glPointSize(size))

    def end(self):
        gl = self._use(True)
        self._reset()
        gl.glDisableClientState(VERTEX)
        self.open = False

    def finish(self):
        self._use().glFinish()

    def present(self):
        gl = self._use(False)
        if self.size:
            raise RuntimeError("an offscreen context has nothing to present")
        gl.glXSwapBuffers(self.d, self.window)

    def read_pixels(self):
        gl = self._use(False)
        if not self.size or not self.frame:
            raise RuntimeError("draw and end one frame of an offscreen context first")
        if self.reads >= LIMITS["readbacks"]:
            raise RuntimeError("this context's one readback was used")
        self.reads += 1
        self._calm()
        out = c.create_string_buffer(self.frame[0] * self.frame[1] * 4)
        gl.glPixelStorei(0x0D05, 1)
        gl.glReadPixels(0, 0, *self.frame, RGBA, UBYTE, out)
        if gl.glGetError():
            raise RuntimeError("the readback failed")
        return out.raw

    def error(self):
        return self._use().glGetError()

    def info(self):
        if not self.rc:
            return {"closed": True}
        return {**self.about, "offscreen": bool(self.size), "size": self.size or (0, 0), "window_visible": not self.size, "textures": len(self.textures),
                "batches": len(self.batches), "bytes": self.bytes, "readbacks": self.reads, "closed": False}

    def close(self):
        """Frees everything; twice is harmless, also after the window has gone."""
        if not self.d:
            return
        gl, x, d, self.d = self.gl, self.x, self.d, None
        keep = ErrorHandler(lambda _d, _e: 0)
        before = x.XSetErrorHandler(c.cast(keep, P))
        Context.live.pop(self.window, None)
        if self.rc:
            gl.glXMakeCurrent(d, 0, None)
            gl.glXDestroyContext(d, self.rc)   # with it go its textures and buffers
            self.rc = None
        if self.own:
            x.XDestroyWindow(d, self.own)
        x.XSync(d, 0)
        x.XCloseDisplay(d)
        x.XSetErrorHandler(before)
        self.textures, self.batches = {}, {}

    def __del__(self):
        self.close()
