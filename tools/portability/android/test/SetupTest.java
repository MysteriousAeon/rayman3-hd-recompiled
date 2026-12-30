package r3hd.port;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.zip.ZipFile;

/**
 * The parts of G6-P340 that need no phone, on the computer's Java; tools/g6p340_android_setup_regression.py runs it and judges the result.
 *   SetupTest texts PSM OUT                                the converted texts and the list of the pack
 *   SetupTest shaders COMPILER_FOLDER HEADERS PSM SHA OUT  the whole graphics file
 *   SetupTest update ... (as card; only what a new version replaces)
 *   SetupTest card ARCHIVE FOLDER CHOSEN LIST GAME PACK|- STOP_AT|- [PICTURE.jpg]
 *   SetupTest start LOG...                                 what the start of each log really used, and what the app says about it
 *   SetupTest own FOLDER...                                is settings.txt there one of a test version, and is it set aside
 */
public final class SetupTest {
    /** A folder of the computer in the place of the card; it counts what is written, and can end in the middle like a card that is taken out. */
    private static final class Folder implements Place {
        private final File top;
        int written;
        String end = "-";
        Runnable at = () -> { };

        Folder(File top) {
            this.top = top;
        }

        private File f(String path) {
            return new File(top, path);
        }

        @Override public long size(String path) {
            File x = f(path);
            return x.isDirectory() ? FOLDER : x.isFile() ? x.length() : NONE;
        }

        @Override public List<String> names(String folder) {
            String[] all = f(folder).list();
            return all == null ? new ArrayList<>() : List.of(all);
        }

        @Override public InputStream read(String path) throws IOException {
            return new FileInputStream(f(path));
        }

        @Override public OutputStream write(String path) throws IOException {
            f(path).getParentFile().mkdirs();
            written++;
            if (path.contains(end)) {
                at.run();
            }
            return new FileOutputStream(f(path));
        }

        @Override public void rename(String path, String name) throws IOException {
            File to = new File(f(path).getParentFile(), name);
            if (to.exists() || !f(path).renameTo(to)) {
                throw new IOException("rename " + path + " " + name);
            }
        }

        @Override public void delete(String path) throws IOException {
            ShaderMaker.clear(f(path));
            if (f(path).exists()) {
                throw new IOException("delete " + path);
            }
        }

        @Override public long free() {
            return top.getUsableSpace();
        }
    }

    public static void main(String[] a) throws Exception {
        if (a[0].equals("texts")) {
            for (ShaderPort.Entry e : ShaderPort.convert(new File(a[1]), new File(a[2]))) {
                System.out.println(e.kind + " " + e.name + " " + GamePackage.hex(java.security.MessageDigest.getInstance("SHA-256").digest(e.ucode)) + " "
                    + (e.file == null ? "-" : e.file.getName()) + " " + e.extra);
            }
        } else if (a[0].equals("shaders")) {
            File target = new File(a[5]), work = new File(target.getParentFile(), "work");
            ShaderMaker m = new ShaderMaker(new File(a[1]), new File(a[2]), work);
            try {
                m.make(new File(a[3]), a[4], target);
                System.out.println("MADE " + ShaderPack.ready(target) + " " + work.exists());
            } catch (IOException e) {
                System.out.println("NOT " + work.exists() + " " + e.getMessage().split("\n")[0]);
            }
        } else if (a[0].equals("start")) {
            for (int i = 1; i < a.length; i++) {
                Renderer r = Renderer.last(new File(a[i]));
                System.out.println(r.used + "|" + r.reason + "|" + r.says());
            }
        } else if (a[0].equals("own")) {
            for (int i = 1; i < a.length; i++) {
                File at = new File(a[i]);
                boolean test = Renderer.ofTestVersion(at);
                System.out.println(test + " " + (test && Renderer.aside(at, Renderer.ASIDE)));
            }
        } else {
            Map<String, Object[]> list = new LinkedHashMap<>();
            for (String line : Files.readAllLines(new File(a[4]).toPath(), StandardCharsets.UTF_8)) {
                String[] r = line.split("\t");
                list.put(r[0], new Object[] {Long.parseLong(r[1]), r[2]});
            }
            Folder place = new Folder(new File(a[2]));
            try (ZipFile z = new ZipFile(a[1])) {
                SwitchSetup s = new SwitchSetup(z);
                place.end = a[7].equals("-") ? "\0" : a[7];
                place.at = () -> s.stop = true;
                File pack = a[6].equals("-") ? null : new File(a[6]);
                byte[] picture = a.length > 8 ? Files.readAllBytes(new File(a[8]).toPath()) : null;
                SwitchSetup.Result r = a[0].equals("update") ? s.update(place, a[3], pack, picture) : s.prepare(place, a[3], list, new File(a[5]), pack, picture);
                System.out.println("DONE home=" + r.home + " new=" + r.newGame + " native=" + r.nativeOn + " kept=" + r.settingsKept + " aside=" + r.aside + " no=" + r.noNative
                    + " written=" + place.written + " percent=" + s.percent);
            } catch (IOException e) {
                System.out.println("REFUSED " + e.getClass().getSimpleName() + " written=" + place.written + " " + e.getMessage());
            }
        }
    }
}
