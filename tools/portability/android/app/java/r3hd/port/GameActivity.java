package r3hd.port;

import android.app.ActivityManager;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.os.BatteryManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.Process;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Log;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Toast;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileReader;
import java.io.FileWriter;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.Reader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import org.libsdl.app.SDLActivity;

/** SDL's activity with this port's libraries, folders and settings. It has a process of its own, so every start begins with clean memory. */
public final class GameActivity extends SDLActivity {
    private final List<String> options = new ArrayList<>();
    private static final Map<String, String> given = new LinkedHashMap<>();
    private TouchPad pad;
    private AudioFocusRequest sound;
    private AlertDialog menu;
    private SaveHistory history;
    private File notes;
    private final long begun = SystemClock.elapsedRealtime();
    private volatile boolean front;
    private volatile String renderer = "-";   // what the game itself says that it uses

    @Override protected String[] getLibraries() {
        return new String[] {"c++_shared", "rexruntime", "r3hd"};   // SDL is a part of rexruntime
    }

    @Override protected String getMainFunction() {
        return "main";
    }

    @Override protected String[] getArguments() {
        return options.toArray(new String[0]);
    }

    @Override protected void onCreate(Bundle saved) {
        Words.begin(this);
        File at = StartActivity.folder(this), home = getFilesDir();
        options.clear();
        history = new SaveHistory(home);
        set("HOME", home.getPath());
        set("TMPDIR", getCacheDir().getPath());
        set("R3HD_PLAY", "1");                   // as tools/play.ps1: no test pictures, no line for every movement of a stick
        set("R3HD_SCALE_LOWEST", "0.5");         // with "lower when slow" switched on: down to 640x360 (D-531)
        set("R3HD_SETTINGS_MENU", "off");        // the page "PC Settings" in the game has window modes and cannot save here; the app has its own page
        set("SDL_TV_REMOTE_AS_JOYSTICK", "0");   // a remote control or key panel must not take the first controller's place
        option("game_data_root", new File(at, "content"));
        option("user_data_root", new File(home, "user"));
        option("cache_root", new File(getCacheDir(), "r3hd"));
        option("log_file", new File(at, "r3hd.log"));
        options.add("--gpu_plugin=xenos");
        options.add("--license_mask=1");
        // many phones have neither; the runtime then prepares points and rectangles itself, with the same picture (E-828)
        options.add("--vulkan_require_geometry_shader=false");
        options.add("--vulkan_require_fill_mode_non_solid=false");
        Settings settings = new Settings(this);
        Map<String, String> environment = new LinkedHashMap<>();
        settings.apply(environment, options);
        environment.put("R3HD_NATIVE_SHADERS", StartActivity.shaders(this).getPath());   // checked by the game itself; without a usable one it takes the compatible renderer
        for (Map.Entry<String, String> e : environment.entrySet()) {
            set(e.getKey(), e.getValue());
        }
        File log = new File(at, "r3hd.log");   // the log of the start before this one is kept for a report
        guard(log, environment.toString() + options, settings);
        log.renameTo(new File(at, "r3hd-before.log"));
        try (Reader in = new InputStreamReader(getAssets().open("device_test.txt"), StandardCharsets.UTF_8)) {
            read(in, false);                   // only in the package of a test round (build_app.py --device-test)
        } catch (IOException e) {
            Log.i("r3hd", "no test round");
        }
        File own = new File(at, Renderer.OWN);
        if (Renderer.ofTestVersion(at)) {   // the start page does the same; this is for a start that does not come from there
            Log.w("r3hd", "settings.txt of a test version, set aside " + Renderer.aside(at, Renderer.ASIDE));
        } else if (own.isFile()) {
            try (Reader in = new FileReader(own)) {
                read(in, true);
            } catch (IOException e) {
                Log.w("r3hd", "settings.txt cannot be read", e);
            }
        }
        notes = new File(at, "r3hd-device.log");   // a short text of its own, over several starts, for the report
        if (notes.length() > 200_000) {
            notes.delete();
        }
        Thread watch = new Thread(() -> {
            keep(true);
            for (; ; ) {
                note();
                keep(false);
                SystemClock.sleep(20_000);
            }
        }, "notes");
        watch.setDaemon(true);
        watch.start();
        Thread truth = new Thread(() -> truth(log), "renderer");
        truth.setDaemon(true);
        truth.start();
        WindowManager.LayoutParams window = getWindow().getAttributes();
        window.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        getWindow().setAttributes(window);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        super.onCreate(saved);
        // Once more, from inside the program: where its code is translated for another processor, that code has an environment of its own.
        try {
            for (Map.Entry<String, String> e : given.entrySet()) {
                if (!e.getValue().isEmpty()) {
                    nativeSetenv(e.getKey(), e.getValue());
                }
            }
        } catch (UnsatisfiedLinkError e) {
            Log.e("r3hd", "the libraries were not loaded", e);
        }
        if (mLayout != null && !"off".equals(Os.getenv("R3HD_TOUCH"))) {
            pad = new TouchPad(this, settings);
            mLayout.addView(pad, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        }
    }

    /** The native renderer was asked for and the game took the other one: said on the screen, not only in a log. */
    private void truth(File log) {
        for (long end = SystemClock.elapsedRealtime() + 120_000; SystemClock.elapsedRealtime() < end; ) {
            Renderer now = Renderer.last(log);
            if (!now.used.equals(Renderer.UNKNOWN)) {
                renderer = now.used;
                if (now.used.equals(Renderer.COMPATIBLE) && "plume".equals(given.get("R3HD_RENDERER"))) {
                    runOnUiThread(() -> Toast.makeText(this, Words.of("This start uses the compatible renderer: %s", now.why()), Toast.LENGTH_LONG).show());
                    return;
                }
                if (!now.used.equals(Renderer.NATIVE)) {
                    return;
                }
            }
            SystemClock.sleep(now.used.equals(Renderer.NATIVE) ? 5000 : 500);   // a native start that fails says so a little later
        }
    }

    /** SDL would follow the phone's rotation lock, and with that a portrait picture under controls made for landscape. Either landscape side, always. */
    @Override public void setOrientationBis(int w, int h, boolean resizable, String hint) {
        setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
    }

    /** Two starts in a row without a picture: this one uses basic graphics. What the person chose stays stored. */
    private void guard(File log, String chosen, Settings settings) {
        String begin = "";
        try (InputStream in = new FileInputStream(log)) {
            byte[] b = new byte[1 << 20];   // both lines stand near the beginning
            int n = 0;
            for (int k; n < b.length && (k = in.read(b, n, b.length - n)) > 0; n += k) { }
            begin = new String(b, 0, n, StandardCharsets.UTF_8);
        } catch (IOException e) {
            Log.i("r3hd", "no log of a start before");
        }
        SharedPreferences kept = getSharedPreferences("guard", MODE_PRIVATE);
        StartGuard g = new StartGuard(kept.getString("starts", null), begin.contains(StartGuard.ASKED),
            StartGuard.good(begin.contains(StartGuard.PICTURE), kept.getBoolean("front", false), kept.getBoolean("played", false)),
            Integer.toHexString(chosen.hashCode()), System.currentTimeMillis());
        kept.edit().putString("starts", g.next).putBoolean("front", false).putBoolean("played", false).commit();
        new Handler(Looper.getMainLooper()).postDelayed(() -> kept.edit().putBoolean("played", true).apply(), StartGuard.PLAYED);
        if (g.basic) {
            Map<String, String> environment = new LinkedHashMap<>();
            settings.basic(this, environment, options);
            for (Map.Entry<String, String> e : environment.entrySet()) {
                set(e.getKey(), e.getValue());
            }
            Toast.makeText(this, Words.of("Two starts failed. This one uses basic graphics."), Toast.LENGTH_LONG).show();
        }
        set("R3HD_BASIC_GRAPHICS", g.basic ? "1" : "0");   // for the report
    }

    private void keep(boolean atOnce) {
        try {
            history.look(atOnce);
        } catch (IOException | RuntimeException e) {
            Log.w("r3hd", "the saves were not copied", e);
        }
    }

    /** What the game's own log cannot know: memory of the program and the phone, heat, battery, and what the fingers used. */
    private synchronized void note() {
        long now = 0, most = 0;
        try (BufferedReader in = new BufferedReader(new FileReader("/proc/self/status"))) {
            for (String line; (line = in.readLine()) != null; ) {
                if (line.startsWith("VmRSS:") || line.startsWith("VmHWM:")) {
                    long mb = Long.parseLong(line.replaceAll("\\D", "")) >> 10;
                    if (line.startsWith("VmRSS:")) {
                        now = mb;
                    } else {
                        most = mb;
                    }
                }
            }
        } catch (IOException | NumberFormatException e) {
            Log.w("r3hd", "memory", e);
        }
        ActivityManager.MemoryInfo phone = new ActivityManager.MemoryInfo();
        getSystemService(ActivityManager.class).getMemoryInfo(phone);
        String line = String.format(Locale.ROOT, "R3HD_DEVICE start=%d seconds=%d own_mb=%d own_peak_mb=%d phone_mb=%d phone_free_mb=%d phone_low=%d heat=%d battery=%d "
            + "front=%d screen_controls=%d touched=%s controllers=%d basic=%s renderer_asked=%s renderer=%s surface=%dx%d%n", Process.myPid(), (SystemClock.elapsedRealtime() - begun) / 1000, now, most, phone.totalMem >> 20,
            phone.availMem >> 20, phone.lowMemory ? 1 : 0, getSystemService(PowerManager.class).getCurrentThermalStatus(),
            getSystemService(BatteryManager.class).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY), front ? 1 : 0, TouchPad.shown ? 1 : 0,
            TouchPad.touched.isEmpty() ? "-" : String.join(",", TouchPad.touched), TouchPad.controllers, given.get("R3HD_BASIC_GRAPHICS"), given.get("R3HD_RENDERER"), renderer,
            pad == null ? 0 : pad.getWidth(), pad == null ? 0 : pad.getHeight());
        try (FileWriter out = new FileWriter(notes, true)) {
            out.write(line);
        } catch (IOException e) {
            Log.w("r3hd", "notes", e);
        }
    }

    @Override protected void onResume() {
        super.onResume();
        front = true;
        inFront(true);
        if (sound == null) {
            sound = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_GAME).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build()).setOnAudioFocusChangeListener(change -> { }).build();
        }
        getSystemService(AudioManager.class).requestAudioFocus(sound);   // music of other apps stops while the game is in front
    }

    /** For StartGuard: an end while this says "in front" was not the person's. */
    private void inFront(boolean now) {
        getSharedPreferences("guard", MODE_PRIVATE).edit().putBoolean("front", now).commit();
    }

    @Override protected void onPause() {
        front = false;
        inFront(false);
        new Thread(() -> {
            note();
            keep(true);   // Android may end an app that is not in front at any moment
        }, "note").start();
        if (sound != null) {
            getSystemService(AudioManager.class).abandonAudioFocusRequest(sound);
        }
        super.onPause();
    }

    /** Android's Back opens the app's menu; on a controller the button B stays the game's. */
    @Override public boolean dispatchKeyEvent(KeyEvent e) {
        if (e.getKeyCode() == KeyEvent.KEYCODE_BACK && !e.isFromSource(InputDevice.SOURCE_GAMEPAD)) {
            if (e.getAction() == KeyEvent.ACTION_UP && !e.isCanceled()) {
                showMenu();
            }
            return true;
        }
        return super.dispatchKeyEvent(e);
    }

    private void showMenu() {
        if (pad != null && pad.editing()) {
            pad.edit(false);
            return;
        }
        if (menu != null && menu.isShowing()) {
            return;
        }
        boolean touch = pad != null && pad.isShown();
        String[] rows = touch ? new String[] {Words.of("Continue"), Words.of("Change the controls"), Words.of("Close the game")}
            : new String[] {Words.of("Continue"), Words.of("Close the game")};
        menu = new AlertDialog.Builder(this).setTitle(Words.of("Progress since the last save is lost when the game closes"))
            .setItems(rows, (dialog, which) -> {
                if (which == rows.length - 1) {
                    leave();
                } else if (which == 1) {
                    pad.edit(true);
                }
            }).create();
        menu.show();
    }

    /** The game's own way out, as closing its window on a computer; if it does not answer, the process ends after five seconds. */
    private void leave() {
        startActivity(new Intent(this, StartActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        nativeSendQuit();
        new Thread(() -> {
            try {
                Thread.sleep(5000);
            } catch (InterruptedException e) {
                return;
            }
            Process.killProcess(Process.myPid());
        }, "leave").start();
    }

    @Override protected void onDestroy() {
        super.onDestroy();
        if (isFinishing()) {
            Process.killProcess(Process.myPid());
        }
    }

    /** settings.txt: one NAME=value (environment) or --option=value a line; # begins a comment. R3HD_TOUCH=off hides the screen controls. persons: from the person's own file. */
    private void read(Reader from, boolean persons) throws IOException {
        BufferedReader in = new BufferedReader(from);
        for (String line; (line = in.readLine()) != null; ) {
            line = line.trim();
            int eq = line.indexOf('=');
            if (persons && Renderer.ours(line)) {
                Log.w("r3hd", "settings.txt: the app decides this: " + line);
            } else if (line.startsWith("--")) {
                options.add(line);
            } else if (eq > 0 && !line.startsWith("#")) {
                set(line.substring(0, eq), line.substring(eq + 1));
            }
        }
    }

    private void option(String name, File folder) {
        options.add("--" + name + "=" + folder.getPath());
    }

    private static void set(String name, String value) {
        given.put(name, value);   // an empty value: nothing is set, as the PC's launcher does it
        try {
            if (value.isEmpty()) {
                Os.unsetenv(name);
            } else {
                Os.setenv(name, value, true);
            }
        } catch (ErrnoException e) {
            Log.w("r3hd", name, e);
        }
    }
}
