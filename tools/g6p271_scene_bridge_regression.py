#!/usr/bin/env python3
"""G6-P271 / D-498: both drawing parts of the 3D window keep the same rules and paint the same picture: tools/scene_gl/r3hd_scene_gl.cpp on Windows,
tools/r3hd_scene_x11.py on Linux. Made-up shapes, no game files. Everything is drawn into a target that is never shown.

    python -B tools/g6p271_scene_bridge_regression.py [--window]     --window: also into a window (container only: it is shown there)
"""
import array
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_scene_gl as sg  # noqa: E402

ONE = [1.0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
R = []


def check(name, ok, detail=""):
    R.append(bool(ok))
    if not ok:
        print("FAIL", name, detail)


def f(*v):
    return array.array("f", v)


def square(x, y, z=0.0, s=0.2):
    a, b, c, d = (x - s, y - s, z), (x + s, y - s, z), (x + s, y + s, z), (x - s, y + s, z)
    return f(*a, *b, *c, *a, *c, *d)


def fails(kind, call):
    try:
        call()
    except kind:
        return True
    except Exception as e:  # noqa: BLE001 - another kind is a failure with a name
        print("  another error:", type(e).__name__, e)
    return False


def picture(b):
    """One frame with each way of drawing; returns the colour at the middle of each shape."""
    n = b.Context(offscreen=(200, 200))
    uv, white, half = f(*[0.5] * 12), bytes([255] * 24), bytes([255, 255, 255, 128] * 6)
    red = n.texture(2, 2, bytes([255, 0, 0, 255] * 4))
    thin = n.texture(1, 1, bytes([0, 255, 0, 100]))      # below the alpha limit
    solid = n.texture(1, 1, bytes([0, 255, 0, 255]))
    n.begin(200, 200, (0.0, 0.0, 1.0), ONE, ONE)
    n.draw(n.batch(red, square(-0.7, 0.7), uv, white), 0, False)
    n.draw(n.batch(thin, square(-0.2, 0.7), uv, white), 1, False)
    n.draw(n.batch(solid, square(0.3, 0.7), uv, white), 1, False)
    n.draw(n.batch(red, square(0.75, 0.7), uv, half), 2, False)
    n.draw(n.batch(red, square(-0.7, 0.2), uv, half), 3, False)
    n.draw(n.batch(0, square(-0.2, 0.2, 0.5), uv, bytes([255, 255, 0, 255] * 6)), 0, False)
    n.draw(n.batch(0, square(-0.2, 0.2, 0.8), uv, white), 0, False)             # behind: not seen
    n.draw(n.batch(0, square(0.3, 0.2, 0.0), uv, bytes([0, 0, 0, 255] * 6)), 0, True)    # a backdrop writes no depth
    n.draw(n.batch(0, square(0.3, 0.2, 0.8), uv, white), 0, False)
    n.draw_lines(n.lines(f(-0.9, -0.3, 0, 0.9, -0.3, 0)), (1.0, 1.0, 1.0), 6.0)
    n.overlay_lines(f(-0.9, -0.5, 0, 0.9, -0.5, 0), bytes([255, 0, 255, 255] * 2), 6.0, 0, 0xFFFF)
    n.overlay_points(f(0, -0.8, 0), bytes([0, 255, 255, 255]), 12.0)
    n.end()
    raw, err = n.read_pixels(), n.error()
    at = lambda x, y: tuple(raw[(int((y + 1) * 100) * 200 + int((x + 1) * 100)) * 4:][:3])  # noqa: E731
    out = {k: at(*p) for k, p in {"texture": (-.7, .7), "thin": (-.2, .7), "solid": (.3, .7), "blend": (.75, .7), "add": (-.7, .2), "front": (-.2, .2),
                                  "over a backdrop": (.3, .2), "line": (0, -.3), "overlay": (0, -.5), "point": (0, -.8), "nothing": (.8, -.9)}.items()}
    check("no OpenGL error", err == 0, err)
    check("one readback only", fails(RuntimeError, n.read_pixels))
    for h in (red, thin, solid):
        n.release(h)
    check("released textures are gone", n.info()["textures"] == 0 and fails(ValueError, lambda: n.release(red)))
    n.close()
    n.close()
    check("a closed context", n.info() == {"closed": True} and fails(RuntimeError, n.finish))
    return out


def rules(b):
    n = b.Context(offscreen=(64, 64))
    tri, uv, col = f(0, 0, 0, 1, 0, 0, 0, 1, 0), f(*[0] * 6), bytes(12)
    good = n.batch(0, tri, uv, col)
    for name, kind, call in (
            ("no window and no size", TypeError, lambda: b.Context()),
            ("both", TypeError, lambda: b.Context(hwnd=1, offscreen=(8, 8))),
            ("a size of nothing", ValueError, lambda: b.Context(offscreen=(0, 8))),
            ("too large", ValueError, lambda: b.Context(offscreen=(5000, 8))),
            ("no such window", ValueError, lambda: b.Context(hwnd=0x7FFFFFF1)),
            ("a texture of another length", ValueError, lambda: n.texture(2, 2, bytes(15))),
            ("a texture too large", ValueError, lambda: n.texture(4097, 1, bytes(4097 * 4))),
            ("text as positions", TypeError, lambda: n.batch(0, "abc", uv, col)),
            ("bytes as positions", TypeError, lambda: n.batch(0, bytes(36), uv, col)),
            ("doubles as positions", TypeError, lambda: n.batch(0, array.array("d", tri), uv, col)),
            ("half a triangle", ValueError, lambda: n.batch(0, tri[:6], uv, col)),
            ("not a number", ValueError, lambda: n.batch(0, f(float("nan"), *tri[1:]), uv, col)),
            ("endless", ValueError, lambda: n.batch(0, f(float("inf"), *tri[1:]), uv, col)),
            ("too far away", ValueError, lambda: n.batch(0, f(2e9, *tri[1:]), uv, col)),
            ("few colours", ValueError, lambda: n.batch(0, tri, uv, col[:8])),
            ("few uvs", ValueError, lambda: n.batch(0, tri, uv[:4], col)),
            ("an unknown texture", ValueError, lambda: n.batch(99, tri, uv, col)),
            ("one point as a line", ValueError, lambda: n.lines(tri[:3])),
            ("drawing without a frame", RuntimeError, lambda: n.draw(good, 0, False)),
            ("a frame larger than the target", ValueError, lambda: n.begin(65, 64, (0, 0, 0), ONE, ONE)),
            ("a colour above one", ValueError, lambda: n.begin(64, 64, (0, 0, 2), ONE, ONE)),
            ("a short matrix", ValueError, lambda: n.begin(64, 64, (0, 0, 0), ONE[:15], ONE)),
            ("reading before a frame", RuntimeError, n.read_pixels),
            ("showing a hidden target", RuntimeError, n.present)):
        check(f"refused: {name}", fails(kind, call))
    n.begin(64, 64, (0, 0, 0), ONE, ONE)
    for name, kind, call in (
            ("a second frame", RuntimeError, lambda: n.begin(64, 64, (0, 0, 0), ONE, ONE)),
            ("an unknown mode", ValueError, lambda: n.draw(good, 4, False)),
            ("triangles as lines", ValueError, lambda: n.draw_lines(good, (1, 1, 1), 1.0)),
            ("a line too wide", ValueError, lambda: n.overlay_lines(f(0, 0, 0, 1, 1, 1), bytes(8), 99.0, 0, 0)),
            ("a point too large", ValueError, lambda: n.overlay_points(f(0, 0, 0), bytes(4), 99.0)),
            ("a texture inside a frame", RuntimeError, lambda: n.texture(1, 1, bytes(4))),
            ("a release inside a frame", RuntimeError, lambda: n.release(good))):
        check(f"refused: {name}", fails(kind, call))
    n.draw(good, 0, False)
    n.overlay_lines(f(), b"", 1.0, 0, 0xFFFF)
    n.end()
    check("the frame still ends well", n.error() == 0)
    many = []
    check("no more than eight at once", fails(RuntimeError, lambda: [many.append(b.Context(offscreen=(8, 8))) for _ in range(9)]) and len(many) == 7, len(many))
    for c in many + [n]:
        c.close()
    check("closing makes room again", b.Context(offscreen=(8, 8)).close() is None)


def window(b):
    """Into a Tk frame, as the editor does; the frame may go before the context."""
    import tkinter as tk
    root = tk.Tk()
    frame = tk.Frame(root, width=100, height=100, background="")
    frame.pack()
    root.update()
    n = b.Context(hwnd=frame.winfo_id())
    check("one context per window", fails(ValueError, lambda: b.Context(hwnd=frame.winfo_id())))
    n.begin(100, 100, (0.0, 1.0, 0.0), ONE, ONE)
    n.end()
    n.present()
    n.finish()
    root.update()
    check("drawn into a window", n.error() == 0 and not n.info()["offscreen"])
    frame.destroy()
    root.update()
    n.close()
    check("closed after its window went", n.info() == {"closed": True})
    root.destroy()


def main():
    b = sg.bridge()
    got = picture(b)
    want = {"texture": (255, 0, 0), "thin": (0, 0, 255), "solid": (0, 255, 0), "blend": (128, 0, 127), "add": (128, 0, 255), "front": (255, 255, 0),
            "over a backdrop": (255, 255, 255), "line": (255, 255, 255), "overlay": (255, 0, 255), "point": (0, 255, 255), "nothing": (0, 0, 255)}
    for k in want:
        check(f"painted: {k}", all(abs(x - y) <= 2 for x, y in zip(got[k], want[k])), (got[k], want[k]))
    rules(b)
    if "--window" in sys.argv:
        window(b)
    print(f"G6P271_SCENE_BRIDGE {'PASS' if all(R) else 'FAIL'} {sum(R)}/{len(R)} ({b.__name__})")
    return 0 if all(R) else 1


if __name__ == "__main__":
    import r3hd_gui_test  # D-519: windows only on a private desktop
    r3hd_gui_test.private(__file__)
    sys.exit(main())
