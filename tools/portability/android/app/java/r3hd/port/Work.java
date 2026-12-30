package r3hd.port;

import android.content.Context;
import android.net.Uri;
import android.util.Log;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.zip.ZipFile;

/** What takes a while after the game's files are there: the graphics file, and the files for the console (G6-P340, G6-P343). One at a time; it goes on when the page is left. */
final class Work {
    private static Work now;
    private final Context app;
    private final File game, pack, mark;
    private volatile ShaderMaker maker;
    private volatile SwitchSetup setup;
    private volatile boolean stop;
    volatile boolean running = true, ready;
    volatile String result = "";

    static synchronized Work current() {
        return now;
    }

    static synchronized void forget() {
        if (now != null && !now.running) {
            now = null;
        }
    }

    private Work(StartActivity a) {
        app = a.getApplicationContext();
        game = new File(StartActivity.folder(a), "content");
        pack = StartActivity.shaders(a);
        mark = StartActivity.failedMark(a);
    }

    private interface Job {
        String run() throws Exception;
    }

    private static synchronized void begin(Work w, String name, Job job) {
        if (now != null && now.running) {
            return;
        }
        now = w;
        new Thread(() -> {
            try {
                w.result = job.run();
            } catch (Exception | StackOverflowError e) {
                Log.w("r3hd", name, e);
                w.result = w.stop ? Words.of("Stopped.") : e instanceof Importer.Problem ? e.getMessage() : Words.of("That did not work: %s", e.getMessage());
            }
            w.running = false;
        }, name).start();
    }

    static void graphics(StartActivity a) {
        Work w = new Work(a);
        begin(w, "graphics", () -> {
            try {
                w.graphics();
            } catch (Exception e) {
                if (w.stop) {
                    throw e;
                }
                Log.w("r3hd", "graphics", e);
                return Words.of("The graphics file could not be made. The game uses the compatible renderer. (%s)", e.getMessage());
            }
            w.mark.delete();
            new Settings(w.app).choose("renderer", "plume");
            return Words.of("The graphics file is in place. The next start uses the native renderer; the settings can change that.");
        });
    }

    static void card(StartActivity a, Uri archive, Uri folder, boolean update) {
        Work w = new Work(a);
        begin(w, "card", () -> w.card(archive, folder, update));
    }

    void stop() {
        stop = true;
        ShaderMaker m = maker;
        SwitchSetup s = setup;
        if (m != null) {
            m.stop = true;
        }
        if (s != null) {
            s.stop = true;
        }
    }

    int percent() {
        ShaderMaker m = maker;
        SwitchSetup s = setup;
        return s != null ? s.percent : m != null ? m.percent() : 0;
    }

    String says() {
        SwitchSetup s = setup;
        return s != null ? Words.of("Preparing the files for the console: %s %", s.percent) + "\n" + s.file : Words.of("Making the graphics file: %s %", percent());
    }

    /** The headers of the conversion and the checksum of the tested result are assets. */
    private void graphics() throws Exception {
        File headers = new File(app.getCacheDir(), "shader_headers"), shaders = new File(headers, "shaders");
        shaders.mkdirs();
        for (String name : app.getAssets().list("shaders")) {
            try (InputStream in = app.getAssets().open("shaders/" + name); OutputStream out = new FileOutputStream(new File(shaders, name))) {
                out.write(Words.read(in));
            }
        }
        String expect = new String(Words.read(app.getAssets().open("shader_pack.txt")), StandardCharsets.UTF_8).trim();
        maker = new ShaderMaker(new File(app.getApplicationInfo().nativeLibraryDir), headers, new File(app.getCacheDir(), "shader_work"));
        try {
            maker.stop = stop;
            maker.make(new File(game, "psm"), expect, pack);
        } finally {
            maker = null;
            ShaderMaker.clear(headers);
        }
    }

    private String card(Uri archive, Uri folder, boolean update) throws Exception {
        File copy = new File(app.getCacheDir(), "switch_setup.zip");
        try {
            try (InputStream in = app.getContentResolver().openInputStream(archive); OutputStream out = new FileOutputStream(copy)) {
                byte[] b = new byte[1 << 17];
                for (int n; in != null && (n = in.read(b)) > 0 && copy.length() < 1L << 30; ) {
                    out.write(b, 0, n);
                    if (stop) {
                        throw new ShaderMaker.Stopped();
                    }
                }
            }
            String why = "";
            if (!ShaderPack.ready(pack)) {
                try {
                    graphics();
                } catch (Exception e) {
                    if (stop) {
                        throw e;
                    }
                    Log.w("r3hd", "graphics", e);
                    why = String.valueOf(e.getMessage());   // the console's folder is complete without it
                }
            }
            Map<String, Object[]> list = new LinkedHashMap<>();
            try (BufferedReader in = new BufferedReader(new InputStreamReader(app.getAssets().open("content.tsv"), StandardCharsets.UTF_8))) {
                for (String line; (line = in.readLine()) != null; ) {
                    String[] row = line.split("\t");
                    list.put(row[0], new Object[] {Long.parseLong(row[1]), row[2]});
                }
            }
            boolean phone = CardPlace.onPhone(folder);
            SwitchSetup.Result r;
            try (ZipFile zip = open(copy)) {
                SwitchSetup s = new SwitchSetup(zip);
                s.stop = stop;
                setup = s;
                if (update && phone) {   // a card in the phone is updated in its place, where settings and saves can be seen
                    r = s.update(new CardPlace(app, folder), CardPlace.chosen(folder), ShaderPack.ready(pack) ? pack : null, GameIcon.jpeg(game));
                    StringBuilder t = new StringBuilder(Words.of("The update is complete and checked: %s", r.home));
                    if (!r.noNative.isEmpty()) {
                        t.append('\n').append(Words.of("It has no graphics file: %s", r.noNative + (why.isEmpty() ? "" : ": " + why)));
                    }
                    return t.append("\n\n").append(Words.of("Copy this folder \"switch\" to the top of the console's memory card and let it merge with the one there. It brings no settings.txt and no saved games, so yours stay; new default settings are in settings_new.txt.")).toString();
                }
                r = s.prepare(new CardPlace(app, folder), CardPlace.chosen(folder), list, game, ShaderPack.ready(pack) ? pack : null, GameIcon.jpeg(game));
            }
            StringBuilder t = new StringBuilder(Words.of("The console's folder is complete and checked: %s", r.home));
            t.append('\n').append(r.nativeOn ? Words.of("The console uses the native renderer.") : Words.of("The console uses the compatible renderer."));
            if (!r.noNative.isEmpty()) {
                t.append(" (").append(r.noNative).append(why.isEmpty() ? "" : ": " + why).append(')');
            }
            if (!r.settingsKept.isEmpty()) {
                t.append('\n').append(Words.of("Your own settings.txt was kept. The new one is beside it as settings_new.txt."));
            }
            if (!r.aside.isEmpty()) {
                t.append('\n').append(Words.of("An incomplete game was there. It is now called %s; you can delete it.", r.aside));
            }
            t.append(phone ? "\n\n" : "\n");
            return t.append(phone ? Words.of("Copy the folder \"switch\" to the top of the console's memory card, for example over USB with Hekate (Tools, USB Tools, SD Card). If the card already has a folder \"switch\", let them merge; never replace it. For a console that already has the game, choose \"Update\" instead, so that its settings stay.")
                : Words.of("Eject the card in Android's settings before you take it out.")).toString();
        } finally {
            setup = null;
            copy.delete();
        }
    }

    private static ZipFile open(File f) throws IOException {
        try {
            return new ZipFile(f);
        } catch (IOException e) {
            throw new Importer.Problem(Words.of("This is not the setup archive for the Nintendo Switch."));
        }
    }
}
