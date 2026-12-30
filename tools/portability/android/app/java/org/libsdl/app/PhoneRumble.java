package org.libsdl.app;

import android.os.VibrationEffect;
import android.os.Vibrator;

/** The phone vibrates in place of the controller the screen stands for; every real controller keeps SDL's own way. */
final class PhoneRumble extends SDLHapticHandler {
    private final SDLHapticHandler real;
    private final Vibrator phone;

    PhoneRumble(SDLHapticHandler real, Vibrator phone) {
        this.real = real;
        this.phone = phone;
    }

    @Override void rumble(int id, float slow, float fast, int length) {
        if (id != ScreenPad.ID) {
            real.rumble(id, slow, fast, length);
            return;
        }
        int strength = Math.round(255 * Math.min(1, slow * .6f + fast * .4f));   // the weights SDL uses where a controller has one motor
        if (strength < 1 || length < 1) {
            phone.cancel();
        } else {
            phone.vibrate(VibrationEffect.createOneShot(length, strength));   // full or nothing where the phone knows no strength
        }
    }

    @Override void run(int id, float intensity, int length) {
        real.run(id, intensity, length);
    }

    @Override void stop(int id) {
        real.stop(id);
    }

    @Override void pollHapticDevices() {
        real.pollHapticDevices();
    }
}
