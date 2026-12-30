package r3hd.port;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.AlertDialog;
import android.app.ApplicationExitInfo;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.FeatureInfo;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.DocumentsContract;
import android.system.Os;
import android.system.OsConstants;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.text.DateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/** The app's first page: brings in the person's own game files, starts the game, settings, saved games, a report for problems. */
public final class StartActivity extends Activity {
    private static final int PACKAGE = 1, FOLDER = 2, SAVES_OUT = 3, SAVES_IN = 4, REPORT = 5, GRAPHICS = 6, ARCHIVE = 7, CARD = 8;
    private final Handler clock = new Handler(Looper.getMainLooper());
    private LinearLayout page;
    private TextView progress;
    private ProgressBar bar;
    private String message = "";
    private boolean aside;   // a settings.txt of a test version was found just now

    static File folder(Activity a) {
        return a.getExternalFilesDir(null);
    }

    /** Kept by the app itself: "clear cache" leaves it, and no backup takes it away from this device. */
    static File shaders(Activity a) {
        return new File(a.getNoBackupFilesDir(), ShaderPack.NAME);
    }

    /** The game's mark of a start of the native renderer that failed; while it is there, the compatible one is used. */
    static File failedMark(Activity a) {
        return new File(a.getCacheDir(), "r3hd/plume_failed.flag");
    }

    static boolean ready(Activity a) {
        File at = folder(a);
        return at != null && new File(at, "content/GAMEDATAbin").isDirectory();
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        page.setPadding(pad, pad, pad, pad);
        page.setFitsSystemWindows(true);
        ScrollView all = new ScrollView(this);
        all.addView(page);
        setContentView(all);
    }

    @Override protected void onResume() {
        super.onResume();
        if (folder(this) != null && Renderer.ofTestVersion(folder(this)) && Renderer.aside(folder(this), Renderer.ASIDE)) {
            aside = true;
        }
        show();
    }

    @Override protected void onPause() {
        clock.removeCallbacksAndMessages(null);
        super.onPause();
    }

    private TextView text(String s, float size) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setPadding(0, 0, 0, (int) (12 * getResources().getDisplayMetrics().density));
        page.addView(t);
        return t;
    }

    private void button(String label, Runnable what) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setOnClickListener(v -> what.run());
        page.addView(b);
    }

    private void show() {
        clock.removeCallbacksAndMessages(null);
        Words.begin(this);
        page.removeAllViews();
        Bitmap picture = folder(this) == null ? null : GameIcon.picture(new File(folder(this), "content"));
        if (picture != null) {
            ImageView v = new ImageView(this);
            v.setImageBitmap(picture);
            int size = (int) (72 * getResources().getDisplayMetrics().density);
            page.addView(v, new LinearLayout.LayoutParams(size, size));
        }
        text("Rayman 3 HD Recompiled", 24);
        Importer import_ = Importer.current();
        Work work = Work.current();
        if (folder(this) == null) {
            text(Words.of("This device's storage is not available."), 16);
        } else if (import_ != null && import_.running) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            progress = text("", 16);
            bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
            page.addView(bar);
            button(Words.of("Stop"), () -> import_.stop = true);
            watch(import_);
            return;
        } else if (work != null && work.running) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            progress = text("", 16);
            bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
            page.addView(bar);
            button(Words.of("Stop"), work::stop);
            watch(work);
            return;
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            if (import_ != null) {
                message = import_.finished ? Words.of("All game files are in place and checked.") : import_.problem;
                Importer.forget();
                if (import_.finished && !ShaderPack.ready(shaders(this))) {   // one setup: the graphics file is made right after the game's files
                    message = "";
                    Work.graphics(this);
                    show();
                    return;
                }
            }
            if (work != null) {
                message = work.result;
                Work.forget();
            }
            if (!message.isEmpty()) {
                text(message, 16).setTextIsSelectable(true);
            }
            if (ready(this)) {
                menu();
            } else {
                askForFiles();
            }
        }
        button(Words.of("Save a report about a problem"), () -> create("application/zip", "r3hd-report.zip", REPORT));
        button(Words.of("Licences of the parts of this app"), () -> licences("legal"));
    }

    /** The texts in assets/legal: first what the app consists of, then each licence. */
    private void licences(String folder) {
        try {
            ArrayList<String> names = new ArrayList<>();
            for (String name : getAssets().list(folder)) {
                names.add(name);
            }
            names.remove("licenses");
            for (String name : getAssets().list(folder + "/licenses")) {
                names.add("licenses/" + name);
            }
            String[] rows = names.toArray(new String[0]);
            new AlertDialog.Builder(this).setTitle(Words.of("Licences of the parts of this app")).setItems(rows, (d, i) -> {
                try (InputStream in = getAssets().open(folder + "/" + rows[i])) {
                    ByteArrayOutputStream text = new ByteArrayOutputStream();
                    byte[] block = new byte[8192];
                    for (int n; (n = in.read(block)) > 0;) {
                        text.write(block, 0, n);
                    }
                    new AlertDialog.Builder(this).setTitle(rows[i]).setMessage(text.toString("UTF-8")).setNegativeButton(Words.of("Close"), null).show();
                } catch (IOException e) {
                    message = e.toString();
                    show();
                }
            }).setNegativeButton(Words.of("Close"), null).show();
        } catch (IOException e) {
            message = e.toString();
            show();
        }
    }

    private void menu() {
        boolean waits = gameRuns();
        String end = waits ? Words.of("The game is waiting where you left it.") : lastEnd();
        if (end != null) {
            text(end, 14);
        }
        if (waits) {
            clock.postDelayed(this::stillWaits, 1500);
        }
        button(waits ? Words.of("Continue") : Words.of("Play"), () -> {
            message = "";
            startActivity(new Intent(this, GameActivity.class));
        });
        button(Words.of("Settings"), () -> startActivity(new Intent(this, SettingsActivity.class)));
        if (GameIcon.offered(this)) {
            button(Words.of("Put the game's own picture on the home screen"), () -> GameIcon.pin(this));
        }
        graphics(waits);
        int n = Saves.count(getFilesDir());
        text("\n" + (n == 0 ? Words.of("No saved games yet.") : Words.of("Saved games: %s", n)), 16);
        if (n > 0) {
            button(Words.of("Copy the saved games to a file"), () -> create("application/zip", "r3hd-saves.zip", SAVES_OUT));
        }
        button(Words.of("Bring in saved games from a file"), () -> open(SAVES_IN));
        SaveHistory history = new SaveHistory(getFilesDir());
        List<SaveHistory.State> earlier = history.list();
        if (!earlier.isEmpty()) {
            button(Words.of("Earlier saves"), () -> earlier(history, earlier));
        }
    }

    /** G6-P338, G6-P340: the native renderer needs a file that only the person can make from the game: here, or on a computer. */
    private void graphics(boolean waits) {
        File at = folder(this);
        boolean chosen = new Settings(this).value("renderer").equals("plume"), there = ShaderPack.ready(shaders(this));
        String state = !there ? shaders(this).isFile() ? Words.of("The graphics file belongs to another version or is damaged. The compatible renderer is used until you make a new one.")
                                  : Words.of("For the faster native renderer the app needs a graphics file. It makes it from your own game, in about a minute.")
            : chosen ? Words.of("Native renderer: chosen, and its graphics file is right") : Words.of("Native renderer: ready, but not chosen in the settings");
        text("\n" + state, 16);
        String last = Renderer.last(new File(at, "r3hd.log")).says();
        if (!last.isEmpty()) {
            text(last, 14);
        }
        if (aside) {
            text(Words.of("A settings.txt of an earlier test version led the game to an old graphics file. It has been set aside; your saves and settings stay."), 14);
        } else if (!waits && new File(at, Renderer.OWN).isFile()) {
            text(Words.of("Your own settings.txt is in effect. Except for the renderer, its lines count more than the settings of this app."), 14);
            button(Words.of("Set settings.txt aside"), () -> {
                Renderer.aside(at, "settings_off.txt");
                show();
            });
        }
        if (there && chosen && !waits && failedMark(this).isFile()) {
            text(Words.of("The native renderer did not start the last time, so the compatible one is used."), 14);
            button(Words.of("Try the native renderer again"), () -> {
                failedMark(this).delete();
                show();
            });
        }
        if (!waits) {
            button(there ? Words.of("Make the graphics file again") : Words.of("Make the graphics file"), () -> {
                message = "";
                Work.graphics(this);
                show();
            });
            button(Words.of("Bring in a graphics file made on a computer"), () -> open(GRAPHICS));
            text("\n" + Words.of("This app can also prepare all files for a Nintendo Switch with homebrew, in a folder on this phone. No computer and no card reader are needed."), 16);
            button(Words.of("Prepare the files for a Nintendo Switch"), this::card);
        }
    }

    /** G6-P340: the same archive as for the computer; the game comes from this app. */
    private void card() {
        new AlertDialog.Builder(this).setTitle(Words.of("Prepare the files for a Nintendo Switch"))
            .setMessage(Words.of("You need the file Rayman3HDRecompiled-...-switch-setup.zip from the project's page.\n\n1. Choose that file.\n2. Choose a folder on this phone, for example Documents. The app makes the folder \"switch\" in it.\n3. Copy the folder \"switch\" to the top of the console's memory card in the way you like, for example over USB with Hekate.\n\nFirst setup: everything, with the game from this app. It needs about 3 GB of free space.\nUpdate: only the new program, for a console that already has the game. Its settings and saved games stay.\n\nIf the memory card itself is in this phone, you can choose its folder \"switch\" in step 2 instead."))
            .setPositiveButton(Words.of("First setup"), (d, i) -> archive(false)).setNeutralButton(Words.of("Update"), (d, i) -> archive(true))
            .setNegativeButton(Words.of("Close"), null).show();
    }

    private void archive(boolean update) {
        getSharedPreferences("card", MODE_PRIVATE).edit().putBoolean("update", update).apply();
        open(ARCHIVE);
    }

    private void watch(Work w) {
        progress.setText(w.says());
        bar.setProgress(w.percent());
        clock.postDelayed(w.running ? () -> watch(w) : this::show, 250);
    }

    /** D-497: the game writes over a save at every level; the copies made after each change can be brought back one by one. */
    private void earlier(SaveHistory history, List<SaveHistory.State> states) {
        if (gameRuns()) {
            message = Words.of("The game is still open. Leave it first: Back, then Close the game.");
            show();
            return;
        }
        String[] rows = new String[states.size()];
        DateFormat when = DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT);
        for (int i = 0; i < rows.length; i++) {
            SaveHistory.State s = states.get(i);
            rows[i] = s.name + ", " + when.format(new Date(s.time)) + "\n" + s.place() + ", " + s.score;
        }
        new AlertDialog.Builder(this).setTitle(Words.of("Bring back an earlier save. The present one is kept in this list.")).setItems(rows, (d, i) -> {
            try {
                history.bring(states.get(i));
                message = Words.of("The save of %s was brought back.", states.get(i).name);
            } catch (IOException | RuntimeException e) {
                message = Words.of("That did not work: %s", e.getMessage());
            }
            show();
        }).setNegativeButton(Words.of("Close"), null).show();
    }

    private void askForFiles() {
        text(Words.of("The app contains no part of the game and downloads nothing. It needs the files of your own Rayman 3 HD for the Xbox 360: about 2 GB, which are copied and checked."), 16);
        SharedPreferences last = getSharedPreferences("import", MODE_PRIVATE);
        String source = last.getString("source", "");
        if (!source.isEmpty() && new File(folder(this), "content.done").isFile()) {   // interrupted: the same place again, without searching it
            button(Words.of("Continue the copy"), () -> bring(Uri.parse(source), last.getBoolean("folder", false)));
        }
        button(Words.of("Choose the game's package or a ZIP of its files"), () -> open(PACKAGE));
        button(Words.of("Choose a folder with the game's files"), () -> run(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), FOLDER));
        text("\n" + Words.of("With a cable you can also copy the content folder to %s", folder(this)), 14).setTextIsSelectable(true);
    }

    private void bring(Uri at, boolean tree) {
        message = "";
        try {
            Importer.begin(this, folder(this), at, tree);
        } catch (IOException | RuntimeException e) {
            message = Words.of("That did not work: %s", e.getMessage());
        }
        show();
    }

    private void watch(Importer i) {
        progress.setText(Words.of("Copying and checking the game files: %s %", i.percent()) + "\n" + i.file);
        bar.setProgress(i.percent());
        clock.postDelayed(i.running ? () -> watch(i) : this::show, 250);
    }

    private void open(int code) {
        run(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), code);
    }

    private void create(String type, String name, int code) {
        run(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(type).putExtra(Intent.EXTRA_TITLE, name), code);
    }

    private void run(Intent i, int code) {
        run(i, code, "Download");
    }

    /** folder: where the chooser opens; Android refuses Download itself as a folder to write in, Documents is allowed. */
    private void run(Intent i, int code, String folder) {
        i.putExtra(DocumentsContract.EXTRA_INITIAL_URI, DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", "primary:" + folder));
        try {
            startActivityForResult(i, code);
        } catch (android.content.ActivityNotFoundException e) {
            message = Words.of("This device has no app for choosing files.");
            show();
        }
    }

    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        Uri at = result == RESULT_OK && data != null ? data.getData() : null;
        if (at == null) {
            return;
        }
        message = "";
        try {
            if (code == PACKAGE || code == FOLDER) {
                try {
                    getContentResolver().takePersistableUriPermission(at, Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    getSharedPreferences("import", MODE_PRIVATE).edit().putString("source", at.toString()).putBoolean("folder", code == FOLDER).apply();
                } catch (SecurityException e) {   // a source that cannot be opened again later: the person chooses it again
                    getSharedPreferences("import", MODE_PRIVATE).edit().clear().apply();
                }
                Importer.begin(this, folder(this), at, code == FOLDER);
            } else if (code == ARCHIVE) {   // kept until the folder is chosen as well, also when Android ends this page meanwhile
                getContentResolver().takePersistableUriPermission(at, Intent.FLAG_GRANT_READ_URI_PERMISSION);
                getSharedPreferences("card", MODE_PRIVATE).edit().putString("archive", at.toString()).apply();
                run(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION), CARD, "Documents");
                return;
            } else if (code == CARD) {
                Work.card(this, Uri.parse(getSharedPreferences("card", MODE_PRIVATE).getString("archive", "")), at, getSharedPreferences("card", MODE_PRIVATE).getBoolean("update", false));
            } else if (gameRuns() && code != REPORT) {
                message = Words.of("The game is still open. Leave it first: Back, then Close the game.");
            } else if (code == SAVES_OUT) {
                try (OutputStream out = getContentResolver().openOutputStream(at, "wt")) {
                    Saves.write(getFilesDir(), out);
                }
                message = Words.of("The saved games were copied.");
            } else if (code == SAVES_IN) {
                try (InputStream in = getContentResolver().openInputStream(at)) {
                    int n = Saves.read(getFilesDir(), in);
                    message = Words.of("Saved games brought in: %s. The ones before are kept inside the app.", n);
                }
            } else if (code == GRAPHICS) {
                try (InputStream in = getContentResolver().openInputStream(at)) {
                    ShaderPack.bring(in, shaders(this));
                }
                failedMark(this).delete();
                new Settings(this).choose("renderer", "plume");
                message = Words.of("The graphics file is in place. The next start uses the native renderer; the settings can change that.");
            } else if (code == REPORT) {
                try (ZipOutputStream out = new ZipOutputStream(getContentResolver().openOutputStream(at, "wt"))) {
                    report(out);
                }
                message = Words.of("The report was saved. It holds the game's log and facts about this device, no saves and no game files.");
            }
        } catch (IOException | RuntimeException e) {
            message = Words.of("That did not work: %s", e.getMessage());
        }
        show();
    }

    /** A game that has just ended by a fault is still in Android's list for a moment. */
    private void stillWaits() {
        if (gameRuns()) {
            clock.postDelayed(this::stillWaits, 1500);
        } else {
            show();
        }
    }

    /** The game's log ends early with this line when no graphics driver of the device is enough. */
    private boolean noGraphics() {
        File log = new File(folder(this), "r3hd.log");
        try {
            return log.length() < 100000 && new String(Files.readAllBytes(log.toPath()), StandardCharsets.UTF_8).contains("Unable to create graphics provider");
        } catch (IOException e) {
            return false;
        }
    }

    private boolean gameRuns() {
        ActivityManager m = getSystemService(ActivityManager.class);
        for (ActivityManager.RunningAppProcessInfo p : m.getRunningAppProcesses()) {
            if (p.processName.endsWith(":game")) {
                return true;
            }
        }
        return false;
    }

    /** One sentence when the game's last end was not the person's wish. */
    private String lastEnd() {
        ActivityManager m = getSystemService(ActivityManager.class);
        for (ApplicationExitInfo e : m.getHistoricalProcessExitReasons(null, 0, 8)) {
            if (e.getProcessName().endsWith(":game")) {
                if (noGraphics()) {   // first: the runtime then ends itself with the signal of an ordinary close
                    return Words.of("The graphics driver of this device lacks something that the game needs. A system update can help.");
                }
                String when = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT).format(new Date(e.getTimestamp()));
                switch (e.getReason()) {
                case ApplicationExitInfo.REASON_SIGNALED:
                    if (e.getStatus() == OsConstants.SIGKILL) {   // ended from outside, or by the app's own Close
                        return null;
                    }
                    // the runtime handles a fault itself first, so Android sees only the signal
                case ApplicationExitInfo.REASON_CRASH:
                case ApplicationExitInfo.REASON_CRASH_NATIVE:
                    return Words.of("The game ended by a fault (%s). Its last saved game is kept.", when);
                case ApplicationExitInfo.REASON_ANR:
                    return Words.of("The game stopped answering (%s).", when);
                case ApplicationExitInfo.REASON_LOW_MEMORY:
                    return Words.of("Android closed the game because memory ran short (%s). Closing other apps can help.", when);
                default:
                    return null;
                }
            }
        }
        return null;
    }

    private void report(ZipOutputStream out) throws IOException {
        StringBuilder s = new StringBuilder();
        s.append("device ").append(Build.MANUFACTURER).append(' ').append(Build.MODEL).append(", ").append(Build.HARDWARE).append(", Android ")
            .append(Build.VERSION.RELEASE).append(" (").append(Build.VERSION.SDK_INT).append(")\n");
        ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
        ActivityManager m = getSystemService(ActivityManager.class);
        m.getMemoryInfo(memory);
        s.append("memory ").append(memory.totalMem >> 20).append(" MB, free ").append(memory.availMem >> 20).append(" MB, page size ")
            .append(Os.sysconf(OsConstants._SC_PAGESIZE)).append('\n');
        for (FeatureInfo f : getPackageManager().getSystemAvailableFeatures()) {
            if (f.name != null && f.name.startsWith("android.hardware.vulkan")) {
                s.append(f.name).append(' ').append(Integer.toHexString(f.version)).append('\n');
            }
        }
        Settings settings = new Settings(this);
        for (Settings.Item i : settings.items) {
            s.append(i.key).append(" = ").append(i.values.get(settings.index(i))).append('\n');
        }
        s.append("graphics file ").append(ShaderPack.ready(shaders(this)) ? "ready" : shaders(this).isFile() ? "not usable" : "none")
            .append(failedMark(this).isFile() ? ", mark of a failed start" : "").append('\n');
        for (String name : new String[] {"r3hd.log", "r3hd-before.log"}) {   // asked for is above; this is what the game did
            Renderer r = Renderer.last(new File(folder(this), name));
            s.append(name).append(": renderer used ").append(r.used).append(r.reason.isEmpty() ? "" : ", " + r.reason).append('\n');
        }
        File[] beside = folder(this) == null ? null : folder(this).listFiles(File::isFile);
        for (File f : beside == null ? new File[0] : beside) {
            s.append("file ").append(f.getName()).append(' ').append(f.length()).append('\n');
            if (f.getName().equals(Renderer.OWN) && f.length() < 10000) {
                s.append(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8)).append('\n');
            }
        }
        for (ApplicationExitInfo e : m.getHistoricalProcessExitReasons(null, 0, 8)) {
            s.append("end ").append(e.getProcessName()).append(" reason ").append(e.getReason()).append(" status ").append(e.getStatus()).append(' ')
                .append(e.getDescription()).append('\n');
        }
        out.putNextEntry(new ZipEntry("device.txt"));
        out.write(s.toString().getBytes(StandardCharsets.UTF_8));
        out.closeEntry();
        int traces = 0;
        for (ApplicationExitInfo e : m.getHistoricalProcessExitReasons(null, 0, 8)) {   // what the system wrote down about a fault: where the program was
            try (InputStream in = e.getTraceInputStream()) {
                if (in != null && traces < 3) {
                    out.putNextEntry(new ZipEntry("system-" + ++traces + (e.getReason() == ApplicationExitInfo.REASON_CRASH_NATIVE ? ".tombstone" : ".txt")));
                    byte[] b = new byte[1 << 16];
                    for (int k, all = 0; all < 4 << 20 && (k = in.read(b)) > 0; all += k) {
                        out.write(b, 0, k);
                    }
                    out.closeEntry();
                }
            } catch (IOException x) {
                out.closeEntry();   // the rest of the report is still worth having
            }
        }
        File[] logs = folder(this) == null ? null : folder(this).listFiles((d, name) -> name.startsWith("r3hd") && name.endsWith(".log"));
        for (File f : logs == null ? new File[0] : logs) {
            out.putNextEntry(new ZipEntry(f.getName()));
            try (InputStream in = new FileInputStream(f)) {
                byte[] b = new byte[1 << 16];
                for (int n; (n = in.read(b)) > 0; ) {
                    out.write(b, 0, n);
                }
            }
            out.closeEntry();
        }
    }
}
