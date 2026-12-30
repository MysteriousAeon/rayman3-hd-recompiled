package r3hd.port;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Date;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Earlier saves (D-497, as tools/r3hd_saves.py on the PC). The game writes over one file per player name at every level, and Android may end an app
 * at any moment. A copy of all saves is kept after each change; one save can be brought back. Only whole saves are copied, so a damaged one cannot
 * push the good ones out.
 */
final class SaveHistory {
    static final int MOST = 30;
    private static final int SAVE = 510, HEADER = 328;
    private static final String[][] PLACES = {{"intro", "The Fairy Council"}, {"wood", "Clearleaf Forest"}, {"swamp", "The Bog of Murk"},
        {"moor", "The Land of the Livid Dead"}, {"knaar", "The Desert of the Knaaren"}, {"flash", "The Longest Shortcut"},
        {"sea", "The Summit Beyond the Clouds"}, {"mount", "The Summit Beyond the Clouds"}, {"fact", "Hoodlum Headquarters"},
        {"tower", "The Tower of the Leptys"}, {"lept", "The Tower of the Leptys"}};

    /** One state of one save: where it is kept, whose it is, and what it holds. */
    static final class State {
        final File zip;
        final String path, name, level;
        final int score;
        final long time;
        private final byte[] save, header;

        State(File zip, String path, byte[] save, byte[] header, long time) {
            this.zip = zip;
            this.path = path;
            this.save = save;
            this.header = header;
            this.time = time;
            name = path.substring(path.lastIndexOf('/') + 1);
            level = level(save);
            score = number(save, 12);
        }

        String place() {
            for (String[] p : PLACES) {
                if (level.toLowerCase(Locale.ROOT).startsWith(p[0] + "_")) {
                    return p[1];
                }
            }
            return level;
        }
    }

    private final File home, at;
    private String last, seen;

    SaveHistory(File home) {
        this.home = home;
        at = new File(home, "save_history");
    }

    private static int number(byte[] b, int at) {
        return (b[at] & 255) << 24 | (b[at + 1] & 255) << 16 | (b[at + 2] & 255) << 8 | b[at + 3] & 255;
    }

    private static String level(byte[] save) {
        int end = 152;
        while (end < 184 && save[end] != 0) {
            end++;
        }
        return new String(save, 152, end - 152, StandardCharsets.ISO_8859_1);
    }

    /** The form of every save of this game; it proves no more than that. */
    static boolean whole(byte[] save, byte[] header) {
        return save != null && header != null && save.length == SAVE && header.length == HEADER && save[0] == 'A' && save[1] == 'A' && save[2] == 'A' && save[3] == 'A'
            && level(save).matches("[A-Za-z0-9_]+");
    }

    private static String header(String slot) {
        return slot.substring(0, slot.indexOf("/00000001/")) + "/Headers/00000001/" + slot.substring(slot.lastIndexOf('/') + 1) + ".header";
    }

    private static boolean slot(String path) {
        return path.contains("/00000001/") && !path.endsWith(".header");
    }

    /** {slot: {save, header, time}} of files by path. */
    private static List<State> states(File zip, Map<String, byte[]> files, Map<String, Long> times) {
        List<State> out = new ArrayList<>();
        for (String path : files.keySet()) {
            byte[] header = slot(path) ? files.get(header(path)) : null;
            if (header != null && whole(files.get(path), header)) {
                out.add(new State(zip, path, files.get(path), header, times.get(path)));
            }
        }
        return out;
    }

    private static List<State> read(File zip) throws IOException {
        Map<String, byte[]> files = new LinkedHashMap<>();
        Map<String, Long> times = new LinkedHashMap<>();
        try (ZipInputStream in = new ZipInputStream(new ByteArrayInputStream(Files.readAllBytes(zip.toPath())))) {
            for (ZipEntry e; (e = in.getNextEntry()) != null; ) {
                String path = Saves.inside(e.getName());
                if (path != null) {
                    ByteArrayOutputStream b = new ByteArrayOutputStream();
                    byte[] part = new byte[4096];
                    for (int k; (k = in.read(part)) > 0; ) {
                        b.write(part, 0, k);
                    }
                    files.put(path, b.toByteArray());
                    times.put(path, e.getTime());
                }
            }
        }
        return states(zip, files, times);
    }

    /** The saves as they are now, or null when one of them is not whole at this moment. */
    private List<State> present() throws IOException {
        Map<String, byte[]> files = new LinkedHashMap<>();
        Map<String, Long> times = new LinkedHashMap<>();
        int slots = 0;
        File user = Saves.folder(home);
        for (File f : Saves.list(user)) {
            String path = Saves.inside(f.getPath().substring(user.getPath().length() + 1));
            if (path != null) {
                files.put(path, Files.readAllBytes(f.toPath()));
                times.put(path, f.lastModified());
                slots += slot(path) ? 1 : 0;
            }
        }
        List<State> out = states(null, files, times);
        return out.size() == slots ? out : null;
    }

    private static String mark(List<State> states) {
        List<String> rows = new ArrayList<>();
        for (State s : states) {
            rows.add(s.path + " " + Arrays.hashCode(s.save) + " " + Arrays.hashCode(s.header));
        }
        Collections.sort(rows);
        return rows.toString();
    }

    private List<File> kept() {
        File[] files = at.listFiles((d, n) -> n.endsWith(".zip"));
        List<File> out = files == null ? new ArrayList<>() : new ArrayList<>(Arrays.asList(files));
        Collections.sort(out, (a, b) -> b.getName().compareTo(a.getName()));   // the newest first; the name is the time
        return out;
    }

    /** Copies the saves when they changed and then stayed the same for one look (or at once). True: a copy was made. */
    synchronized boolean look(boolean atOnce) throws IOException {
        List<State> now = present();
        if (now == null || now.isEmpty()) {
            return false;
        }
        String mark = mark(now);
        if (last == null) {
            List<File> kept = kept();
            last = kept.isEmpty() ? "" : mark(read(kept.get(0)));
        }
        if (mark.equals(last)) {
            return false;
        }
        if (!atOnce && !mark.equals(seen)) {
            seen = mark;
            return false;
        }
        if (!at.isDirectory() && !at.mkdirs()) {
            throw new IOException("save_history");
        }
        String name = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(new Date());
        File part = new File(at, "part");
        try (FileOutputStream out = new FileOutputStream(part)) {
            Saves.write(home, out);
        }
        List<File> before = kept();   // the names decide the order, so a number of the same second is never used again
        String newest = before.isEmpty() ? "" : before.get(0).getName();
        int n = newest.startsWith(name + "-") ? Integer.parseInt(newest.substring(name.length() + 1, name.length() + 4)) + 1 : 0;
        Files.move(part.toPath(), new File(at, name + String.format(Locale.ROOT, "-%03d.zip", n)).toPath(), StandardCopyOption.ATOMIC_MOVE);
        last = mark;
        List<File> all = kept();
        for (File old : all.subList(Math.min(MOST, all.size()), all.size())) {
            old.delete();
        }
        return true;
    }

    /** Every different earlier state of every save, newest first, without what is there now. */
    List<State> list() {
        Set<String> seen = new HashSet<>();
        List<State> out = new ArrayList<>();
        try {
            List<State> now = present();
            for (State s : now == null ? new ArrayList<State>() : now) {
                seen.add(mark(Collections.singletonList(s)));
            }
        } catch (IOException e) {
            seen.clear();   // then everything that is kept is offered
        }
        for (File zip : kept()) {
            try {
                for (State s : read(zip)) {
                    if (seen.add(mark(Collections.singletonList(s)))) {
                        out.add(s);
                    }
                }
            } catch (IOException | IllegalArgumentException e) {
                continue;   // one damaged copy does not hide the others
            }
        }
        return out;
    }

    /** Puts one save back. The state before is copied first, so this can be taken back; other saves and the achievements stay. */
    void bring(State s) throws IOException {
        look(true);
        File user = Saves.folder(home);
        String[] paths = {s.path, header(s.path)};
        byte[][] data = {s.save, s.header};
        File[] parts = new File[2];
        for (int i = 0; i < 2; i++) {
            File to = new File(user, paths[i]);
            if (!to.getParentFile().isDirectory() && !to.getParentFile().mkdirs()) {
                throw new IOException(Words.of("A folder cannot be made."));
            }
            parts[i] = new File(home, "bring" + i);
            Files.write(parts[i].toPath(), data[i]);
        }
        for (int i = 0; i < 2; i++) {
            File to = new File(user, paths[i]);
            Files.move(parts[i].toPath(), to.toPath(), StandardCopyOption.REPLACE_EXISTING);
            to.setLastModified(s.time);
        }
        last = null;
    }
}
