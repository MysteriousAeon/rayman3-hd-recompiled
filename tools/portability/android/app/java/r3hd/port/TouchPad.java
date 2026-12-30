package r3hd.port;

import android.content.Context;
import android.os.SystemClock;
import android.content.SharedPreferences;
import android.view.DisplayCutout;
import android.view.HapticFeedbackConstants;
import android.view.WindowInsets;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.hardware.input.InputManager;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import org.libsdl.app.ScreenPad;

/**
 * The controls on the screen: the left stick appears where the left thumb lands, the right side of the screen turns the camera, and the
 * Xbox buttons lie under the right thumb. They leave the screen while a real controller is connected. Each button can be moved,
 * made larger or smaller, and hidden.
 */
final class TouchPad extends View implements InputManager.InputDeviceListener {
    private static final int NONE = -1, STICK = 100, CAMERA = 101;
    static final java.util.Set<String> touched = new java.util.concurrent.ConcurrentSkipListSet<>();   // for the report
    static volatile boolean shown;
    static volatile int controllers;
    private static final long SHORTEST = 50;   // milliseconds

    /** x and y in heights of the screen; a negative x counts from the right edge, 9 is the middle. */
    private static final class Button {
        final String name;
        final int key, axis;
        final float x, y, r;
        float dx, dy;   // moved by the person, in heights of the screen
        float grow = 1; // made larger or smaller by the person
        boolean hidden;
        int pointer = NONE;
        long since;     // when it was last pressed
        Runnable release;

        Button(String name, int key, int axis, float x, float y, float r) {
            this.name = name;
            this.key = key;
            this.axis = axis;
            this.x = x;
            this.y = y;
            this.r = r;
        }
    }

    private final Button[] buttons = {
        new Button("A", KeyEvent.KEYCODE_BUTTON_A, NONE, -.27f, .85f, .085f), new Button("B", KeyEvent.KEYCODE_BUTTON_B, NONE, -.12f, .70f, .085f),
        new Button("X", KeyEvent.KEYCODE_BUTTON_X, NONE, -.42f, .70f, .085f), new Button("Y", KeyEvent.KEYCODE_BUTTON_Y, NONE, -.27f, .55f, .085f),
        new Button("RT", NONE, ScreenPad.RIGHT_TRIGGER, -.12f, .30f, .08f), new Button("RB", KeyEvent.KEYCODE_BUTTON_R1, NONE, -.12f, .11f, .07f),
        new Button("LT", NONE, ScreenPad.LEFT_TRIGGER, .12f, .30f, .08f), new Button("LB", KeyEvent.KEYCODE_BUTTON_L1, NONE, .12f, .11f, .07f),
        new Button("BACK", KeyEvent.KEYCODE_BUTTON_SELECT, NONE, 8.88f, .07f, .05f), new Button("START", KeyEvent.KEYCODE_BUTTON_START, NONE, 9.12f, .07f, .05f)};
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final InputManager devices;
    private int stick = NONE, camera = NONE;
    private float stickX, stickY, thumbX, thumbY, cameraX, cameraY;
    private final SharedPreferences places;
    private final float scale;
    private final int strength;
    private final boolean swipe, tick, rumble;
    private static final String[] TOOLS = {"\u2212", "+", "Hide", "As before", "Done"};
    private boolean editing;
    private Button chosen;          // while editing: the one "larger", "smaller" and "Hide" are for
    private int left, right;        // what the camera hole or round corners take from each side
    private long swiped;
    private final Runnable rest = () -> move(ScreenPad.RIGHT_X, 0, 0, 1);

    TouchPad(Context context, Settings settings) {
        super(context);
        places = context.getSharedPreferences("touch", Context.MODE_PRIVATE);
        scale = number(settings.value("touch_size"), 100) / 100f;
        strength = number(settings.value("touch_opacity"), 100);
        swipe = settings.value("touch_camera").equals("swipe");
        tick = settings.value("touch_tick").equals("on");
        rumble = settings.value("touch_rumble").equals("on");
        for (Button b : buttons) {
            b.dx = places.getFloat(b.name + ".x", 0);
            b.dy = places.getFloat(b.name + ".y", 0);
            b.grow = Math.max(.6f, Math.min(2, places.getFloat(b.name + ".size", 1)));
            b.hidden = places.getBoolean(b.name + ".hidden", false);
        }
        devices = (InputManager) context.getSystemService(Context.INPUT_SERVICE);
        paint.setTextAlign(Paint.Align.CENTER);
    }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        devices.registerInputDeviceListener(this, null);
        postDelayed(this::choose, 4000);   // SDL's own list of controllers is made during its start
    }

    @Override protected void onDetachedFromWindow() {
        devices.unregisterInputDeviceListener(this);
        super.onDetachedFromWindow();
    }

    @Override public void onInputDeviceAdded(int id) { choose(); }
    @Override public void onInputDeviceRemoved(int id) { choose(); }
    @Override public void onInputDeviceChanged(int id) { choose(); }

    /** A real controller wins; without one the screen is the controller. */
    private void choose() {
        boolean real = false;
        int found = 0;
        for (int id : InputDevice.getDeviceIds()) {
            InputDevice d = InputDevice.getDevice(id);
            real = d != null && !d.isVirtual() && d.supportsSource(InputDevice.SOURCE_GAMEPAD) && d.supportsSource(InputDevice.SOURCE_JOYSTICK);
            found += real ? 1 : 0;
        }
        real = found > 0;
        controllers = Math.max(controllers, found);
        shown = !real;
        if (real) {
            letGo();
            ScreenPad.remove();
        } else {
            ScreenPad.add(rumble ? (android.os.Vibrator) getContext().getSystemService(Context.VIBRATOR_SERVICE) : null);
        }
        setVisibility(real ? GONE : VISIBLE);
    }

    private static int number(String s, int normal) {
        try {
            return Integer.parseInt(s);
        } catch (NumberFormatException e) {
            return normal;
        }
    }

    @Override public WindowInsets onApplyWindowInsets(WindowInsets all) {
        DisplayCutout cut = all.getDisplayCutout();
        left = cut == null ? 0 : cut.getSafeInsetLeft();
        right = cut == null ? 0 : cut.getSafeInsetRight();
        invalidate();
        return super.onApplyWindowInsets(all);
    }

    private float r(Button b) {
        return b.r * scale * b.grow * getHeight();
    }

    private float px(Button b) {
        float x = (b.x > 5 ? getWidth() / 2f + (b.x - 9) * getHeight() : b.x < 0 ? getWidth() - right + b.x * getHeight() : left + b.x * getHeight())
            + b.dx * getHeight();
        return Math.max(r(b), Math.min(getWidth() - r(b), x));
    }

    private float py(Button b) {
        return Math.max(r(b), Math.min(getHeight() - r(b), (b.y + b.dy) * getHeight()));
    }

    boolean editing() {
        return editing;
    }

    /** While editing, a finger moves a button instead of pressing it; the places are kept when it ends. */
    void edit(boolean on) {
        letGo();
        editing = on;
        chosen = null;
        if (!on) {
            SharedPreferences.Editor e = places.edit();
            for (Button b : buttons) {
                e.putFloat(b.name + ".x", b.dx).putFloat(b.name + ".y", b.dy).putFloat(b.name + ".size", b.grow).putBoolean(b.name + ".hidden", b.hidden);
            }
            e.apply();
        }
        invalidate();
    }

    /** The row of five in the middle while editing: which one is at x and y, or -1. */
    private int tool(float x, float y) {
        float w = .2f * getHeight(), at = x - (getWidth() / 2f - w * TOOLS.length / 2);
        return Math.abs(y - .53f * getHeight()) <= .06f * getHeight() && at >= 0 && at < w * TOOLS.length ? (int) (at / w) : -1;
    }

    private void use(int tool) {
        if (tool == 4) {
            edit(false);
        } else if (tool == 3) {
            for (Button b : buttons) {
                b.dx = b.dy = 0;
                b.grow = 1;
                b.hidden = false;
            }
        } else if (chosen != null && tool == 2) {
            chosen.hidden = !chosen.hidden;
        } else if (chosen != null) {
            chosen.grow = Math.max(.6f, Math.min(2, chosen.grow + (tool == 0 ? -.1f : .1f)));
        }
    }

    private void drag(MotionEvent e) {
        int i = e.getActionIndex(), action = e.getActionMasked();
        if (action == MotionEvent.ACTION_DOWN || action == MotionEvent.ACTION_POINTER_DOWN) {
            Button b = at(e.getX(i), e.getY(i));
            int tool = tool(e.getX(i), e.getY(i));   // the row lies above a button that was dragged under it
            if (tool >= 0) {
                use(tool);
            } else if (b != null) {
                b.pointer = e.getPointerId(i);
                chosen = b;
            }
        }
        for (Button b : buttons) {
            int p = b.pointer == NONE ? -1 : e.findPointerIndex(b.pointer);
            if (p >= 0) {
                b.dx += (e.getX(p) - px(b)) / getHeight();
                b.dy += (e.getY(p) - py(b)) / getHeight();
            }
            boolean gone = action == MotionEvent.ACTION_CANCEL || (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_POINTER_UP) && p == i;
            if (gone) {
                b.pointer = NONE;
            }
        }
        invalidate();
    }

    private Button at(float x, float y) {
        for (Button b : buttons) {
            if ((editing || !b.hidden) && Math.hypot(x - px(b), y - py(b)) <= r(b) * 1.15f) {
                return b;
            }
        }
        return null;
    }

    /** A tap shorter than two pictures of the game would be lost, so every press lasts at least SHORTEST. */
    private void press(Button b, boolean down) {
        long now = SystemClock.uptimeMillis();
        removeCallbacks(b.release);
        if (down) {
            b.since = now;
            touched.add(b.name);
            if (tick) {
                performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
            }
        } else if (now - b.since < SHORTEST) {
            b.release = () -> press(b, false);
            postDelayed(b.release, b.since + SHORTEST - now);
            return;
        }
        if (b.axis != NONE) {
            ScreenPad.axis(b.axis, down ? 1 : 0);
        } else {
            ScreenPad.button(b.key, down);
        }
    }

    /** Full deflection at reach heights of the screen, a small rest zone, and never more than 1 in any direction. */
    private void move(int axisX, float dx, float dy, float reach) {
        float full = reach * getHeight(), length = (float) Math.hypot(dx, dy), rest = .12f * full;
        float strength = length <= rest ? 0 : Math.min(1, (length - rest) / (full - rest));
        ScreenPad.axis(axisX, length == 0 ? 0 : dx / length * strength);
        ScreenPad.axis(axisX + 1, length == 0 ? 0 : dy / length * strength);
    }

    private void letGo() {
        for (Button b : buttons) {
            if (b.pointer != NONE) {
                b.pointer = NONE;
                if (!editing) {
                    press(b, false);
                }
            }
        }
        stick = camera = NONE;
        move(ScreenPad.LEFT_X, 0, 0, 1);
        move(ScreenPad.RIGHT_X, 0, 0, 1);
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        if (editing) {
            drag(e);
            return true;
        }
        int i = e.getActionIndex(), id = e.getPointerId(i);
        float x = e.getX(i), y = e.getY(i);
        switch (e.getActionMasked()) {
        case MotionEvent.ACTION_DOWN:
        case MotionEvent.ACTION_POINTER_DOWN:
            Button hit = at(x, y);
            if (hit != null && hit.pointer == NONE) {
                hit.pointer = id;
                press(hit, true);
            } else if (hit == null && x < getWidth() * .45f && stick == NONE) {
                stick = id;
                touched.add("stick");
                stickX = thumbX = x;
                stickY = thumbY = y;
            } else if (hit == null && x >= getWidth() * .45f && camera == NONE) {
                camera = id;
                touched.add("camera");
                cameraX = x;
                cameraY = y;
                swiped = e.getEventTime();
            }
            break;
        case MotionEvent.ACTION_MOVE:
            for (int p = 0; p < e.getPointerCount(); p++) {
                if (e.getPointerId(p) == stick) {
                    thumbX = e.getX(p);
                    thumbY = e.getY(p);
                    move(ScreenPad.LEFT_X, thumbX - stickX, thumbY - stickY, .16f);
                } else if (e.getPointerId(p) == camera) {
                    if (swipe) {   // the finger's speed turns the camera; it stops when the finger rests
                        float seconds = Math.max(.004f, (e.getEventTime() - swiped) / 1000f);
                        move(ScreenPad.RIGHT_X, (e.getX(p) - cameraX) / seconds, (e.getY(p) - cameraY) / seconds, 1.2f);
                        cameraX = e.getX(p);
                        cameraY = e.getY(p);
                        swiped = e.getEventTime();
                        removeCallbacks(rest);
                        postDelayed(rest, 60);
                    } else {
                        move(ScreenPad.RIGHT_X, e.getX(p) - cameraX, e.getY(p) - cameraY, .22f);
                    }
                }
            }
            break;
        case MotionEvent.ACTION_UP:
        case MotionEvent.ACTION_POINTER_UP:
            for (Button b : buttons) {
                if (b.pointer == id) {
                    b.pointer = NONE;
                    press(b, false);
                }
            }
            if (id == stick) {
                stick = NONE;
                move(ScreenPad.LEFT_X, 0, 0, 1);
            } else if (id == camera) {
                camera = NONE;
                move(ScreenPad.RIGHT_X, 0, 0, 1);
            }
            break;
        case MotionEvent.ACTION_CANCEL:   // Android took the touches away: nothing may stay pressed
            letGo();
            break;
        default:
            return true;
        }
        invalidate();
        return true;
    }

    @Override protected void onWindowVisibilityChanged(int visibility) {
        super.onWindowVisibilityChanged(visibility);
        if (visibility != VISIBLE) {
            letGo();
        }
    }

    @Override protected void onDraw(Canvas c) {
        float h = getHeight();
        paint.setStrokeWidth(h * .005f);
        for (Button b : buttons) {
            if (b.hidden && !editing) {
                continue;
            }
            circle(c, px(b), py(b), r(b), b.pointer != NONE || editing && b == chosen);
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(b.hidden ? 0x40ffffff : faded(0xb0ffffff));
            paint.setTextSize(r(b) * (b.name.length() > 2 ? .55f : .9f));
            c.drawText(b.name, px(b), py(b) - (paint.ascent() + paint.descent()) / 2, paint);
        }
        if (editing) {
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0xc0000000);
            c.drawRect(getWidth() / 2f - .52f * h, .36f * h, getWidth() / 2f + .52f * h, .62f * h, paint);
            paint.setColor(0xffffffff);
            paint.setTextSize(.038f * h);
            c.drawText(Words.of("Drag the buttons. Touch one to change its size."), getWidth() / 2f, .43f * h, paint);
            for (int i = 0; i < TOOLS.length; i++) {
                String s = i < 2 ? TOOLS[i] : i == 2 ? (chosen != null && chosen.hidden ? Words.of("Show") : Words.of("Hide")) : i == 3 ? Words.of("As before") : Words.of("Done");
                float x = getWidth() / 2f + (i - 2) * .2f * h;
                paint.setColor(chosen == null && i < 3 ? 0x20ffffff : 0x50ffffff);
                c.drawRoundRect(x - .09f * h, .47f * h, x + .09f * h, .59f * h, .02f * h, .02f * h, paint);
                paint.setColor(chosen == null && i < 3 ? 0x60ffffff : 0xffffffff);
                paint.setTextSize((i < 2 ? .06f : .032f) * h);
                c.drawText(s, x, .53f * h - (paint.ascent() + paint.descent()) / 2, paint);
            }
            return;
        }
        if (stick != NONE) {
            float dx = thumbX - stickX, dy = thumbY - stickY, far = Math.max(1, (float) Math.hypot(dx, dy) / (.16f * h));
            circle(c, stickX, stickY, .16f * h, false);
            circle(c, stickX + dx / far, stickY + dy / far, .07f * h, true);
        } else {
            circle(c, left + .33f * h, .70f * h, .16f * h, false);
        }
    }

    private int faded(int color) {
        return Math.min(255, (color >>> 24) * strength / 100) << 24 | color & 0xffffff;
    }

    private void circle(Canvas c, float x, float y, float r, boolean on) {
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(faded(on ? 0x60ffffff : 0x28000000));
        c.drawCircle(x, y, r, paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setColor(faded(0x70ffffff));
        c.drawCircle(x, y, r, paint);
    }
}
