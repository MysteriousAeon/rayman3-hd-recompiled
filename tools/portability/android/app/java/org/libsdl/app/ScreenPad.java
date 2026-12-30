package org.libsdl.app;

import android.os.Vibrator;

/** One more controller for SDL, moved by the program instead of a device. In SDL's package because its functions are not public. */
public final class ScreenPad {
    static final int ID = 0x52334844;   // no Android device has this number; SDL only removes devices it found itself
    public static final int LEFT_X = 0, LEFT_Y = 1, RIGHT_X = 2, RIGHT_Y = 3, LEFT_TRIGGER = 4, RIGHT_TRIGGER = 5;
    // SDL's button numbers: A B X Y, back guide start, stick clicks, shoulders, directions
    private static final int BUTTONS = 0x7fff & ~(1 << 5);
    private static final float[] last = new float[6];
    private static boolean added;

    private ScreenPad() {}

    /** phone: what vibrates for this controller, or null. */
    public static void add(Vibrator phone) {
        if (!added) {
            added = true;
            boolean rumble = phone != null && phone.hasVibrator() && SDLControllerManager.mHapticHandler != null;
            if (rumble && !(SDLControllerManager.mHapticHandler instanceof PhoneRumble)) {
                SDLControllerManager.mHapticHandler = new PhoneRumble(SDLControllerManager.mHapticHandler, phone);
            }
            SDLControllerManager.nativeAddJoystick(ID, "Screen controls", "r3hd-screen-controls", 0, 0, BUTTONS, 6, 0x3f, 0, rumble, false);
            java.util.Arrays.fill(last, 0);
        }
    }

    public static void remove() {
        if (added) {
            added = false;
            SDLControllerManager.nativeRemoveJoystick(ID);
        }
    }

    /** keycode: KeyEvent.KEYCODE_BUTTON_... */
    public static void button(int keycode, boolean down) {
        if (added && down) {
            SDLControllerManager.onNativePadDown(ID, keycode);
        } else if (added) {
            SDLControllerManager.onNativePadUp(ID, keycode);
        }
    }

    /** Sticks -1..1 (right and down are positive), triggers 0..1. */
    public static void axis(int axis, float value) {
        if (added && last[axis] != value) {
            if (last[axis] == 0) {   // SDL takes the first value it sees as the rest position, and sees none before the game opens the controller
                send(axis, 0);
            }
            last[axis] = value;
            send(axis, value);
        }
    }

    private static void send(int axis, float value) {
        SDLControllerManager.onNativeJoy(ID, axis, axis >= LEFT_TRIGGER ? value * 2 - 1 : value);
    }
}
