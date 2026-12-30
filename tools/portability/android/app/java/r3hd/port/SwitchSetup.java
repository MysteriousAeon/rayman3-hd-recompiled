package r3hd.port;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/**
 * The console's folder on a memory card, made on the phone (G6-P340). It takes the program from the same archive as the setup for the computer
 * (Rayman3HDRecompiled-...-switch-setup.zip, tools/portability/pack_setup.py) and follows the same rules as prepare() in
 * tools/portability/setup_device.py: every file is checked, the game's folder appears only when it is complete, changed settings and all saves
 * stay, an incomplete game is set aside. The game comes from the app's own checked copy. Both setups can take turns on one card.
 * G6-P343: the place is a folder on the phone as a rule. What goes to the console later by copying cannot look at the card, so an update for that
 * is a small folder of its own (update()): the program and the graphics file, no game, no saves and never a settings.txt.
 * G6-P344: the console's menu shows only the picture inside a program and none beside it, so the owner's copy of the program gets the game's own
 * one here (with_picture() in tools/jpeg_baseline.py). Its code does not change, and no package holds that picture.
 */
final class SwitchSetup {
    static final class Result {
        String home, settingsKept = "", aside = "", noNative = "";
        boolean newGame, nativeOn;
    }

    private static final long CLUSTER = 128 << 10;   // the usual block of a large card
    private static final String RECORD = "setup_record.json", MARK = "plume_failed.flag";
    private final ZipFile zip;
    private final Map<String, Object> part;
    private final Map<String, Object[]> files = new TreeMap<>();   // name: size, SHA-256
    private final String above;   // of the program's files in the archive
    private final String recipe;
    private final String folder, content;
    private long done, all = 1;
    volatile boolean stop;
    volatile int percent;
    volatile String file = "";

    SwitchSetup(ZipFile zip) throws IOException {
        this.zip = zip;
        String found = null;
        for (Enumeration<? extends ZipEntry> e = zip.entries(); e.hasMoreElements(); ) {
            String name = e.nextElement().getName();
            if (name.equals("app/program/setup.json") || name.endsWith("/app/program/setup.json")) {
                found = name;
            }
        }
        if (found == null) {
            throw new Importer.Problem(Words.of("This is not the setup archive for the Nintendo Switch."));
        }
        above = found.substring(0, found.length() - "setup.json".length());
        part = Json.map(Json.read(text(found)));
        folder = String.valueOf(part.get("folder"));
        content = String.valueOf(part.get("content"));
        if (!folder.equals("switch/r3hd") || !safe(content) || content.contains("/")) {
            throw new Importer.Problem(Words.of("This is not the setup archive for the Nintendo Switch."));
        }
        for (Map.Entry<String, Object> f : Json.map(part.get("files")).entrySet()) {
            List<?> row = (List<?>) f.getValue();
            if (!safe(f.getKey())) {
                throw damaged(f.getKey());
            }
            files.put(f.getKey(), new Object[] {((Double) row.get(0)).longValue(), (String) row.get(1)});
        }
        String table = above.substring(0, above.length() - "program/".length()) + "config/native_renderer/shader_pack.json";
        recipe = part.get("graphics") == null || zip.getEntry(table) == null ? "" : String.valueOf(Json.map(Json.read(text(table))).get("recipe"));
    }

    private static Importer.Problem damaged(String what) {
        return new Importer.Problem(Words.of("The setup archive is damaged or incomplete. Get it again. (%s)", what));
    }

    /** A name of the archive stays below the folder. */
    static boolean safe(String path) {
        for (String p : path.split("/", -1)) {
            if (p.isEmpty() || p.equals(".") || p.equals("..") || p.matches(".*[\\\\:*?\"<>|\\x00-\\x1f].*") || p.endsWith(".") || p.endsWith(" ")) {
                return false;
            }
        }
        return true;
    }

    private InputStream entry(String name) throws IOException {
        ZipEntry e = zip.getEntry(name);
        if (e == null) {
            throw damaged(name);
        }
        return zip.getInputStream(e);
    }

    private String text(String name) throws IOException {
        return new String(Words.read(entry(name)), StandardCharsets.UTF_8);
    }

    /** Where the program goes below the chosen folder: that may be the card, its switch folder or the program's folder itself. */
    static String below(String chosen) {
        String p = "/" + chosen.toLowerCase(java.util.Locale.ROOT).replaceAll("/+$", "");
        return p.endsWith("/switch/r3hd") ? "" : p.endsWith("/switch") ? "r3hd/" : "switch/r3hd/";
    }

    String version() {
        return String.valueOf(part.get("version"));
    }

    private void step(long bytes) throws IOException {
        if (stop) {
            throw new ShaderMaker.Stopped();
        }
        done += bytes;
        percent = (int) Math.min(99, done * 100 / Math.max(1, all));
    }

    private String sha(InputStream from, OutputStream to, boolean counts) throws Exception {
        MessageDigest h = MessageDigest.getInstance("SHA-256");
        byte[] b = new byte[1 << 18];
        try (InputStream in = from) {
            for (int n; (n = in.read(b)) > 0; ) {
                h.update(b, 0, n);
                if (to != null) {
                    to.write(b, 0, n);
                }
                step(counts ? n : 0);
            }
        }
        return GamePackage.hex(h.digest());
    }

    private boolean same(Place at, String path, long size, String sha, boolean counts) throws Exception {
        return at.size(path) == size && sha(at.read(path), null, counts).equals(sha);
    }

    private static IOException unlike(String path) {
        return new Importer.Problem(Words.of("A file is not the same after writing: %s. The storage may be damaged.", path));
    }

    /** Complete or not at all: under another name first, then compared, then in its place. */
    private void put(Place at, String path, InputStream from, String sha) throws Exception {
        String next = path + ".new";
        try (InputStream in = from; OutputStream out = at.write(next)) {
            sha(in, out, false);
        }
        if (!sha(at.read(next), null, false).equals(sha)) {
            at.delete(next);
            throw unlike(path);
        }
        if (at.size(path) != Place.NONE) {
            at.delete(path);
        }
        at.rename(next, path.substring(path.lastIndexOf('/') + 1));
    }

    /** A file as it goes to the console: the program with the game's picture for the menu, every other one as it is packed. */
    private InputStream made(String name, String own, byte[] picture) throws IOException {
        InputStream in = entry(above + own);
        if (picture == null || !name.equals(part.get("picture"))) {
            return in;
        }
        byte[] head = Words.read(new Part(in, 0x80));
        long size = (long) files.get(own)[0], at = head.length < 0x80 ? size : number(head, 0x18, 4);
        if (head.length < 0x80 || head[0x10] != 'N' || head[0x11] != 'R' || head[0x12] != 'O' || head[0x13] != '0' || at < 0x80 || at + 56 > size || size - at > 8 << 20) {
            in.close();
            return entry(above + own);
        }
        InputStream code = new java.io.SequenceInputStream(new java.io.ByteArrayInputStream(head), new Part(in, at - 0x80));
        return new java.io.SequenceInputStream(code, new Menu(in, picture));
    }

    private static long number(byte[] b, int at, int bytes) {
        long n = 0;
        for (int i = bytes - 1; i >= 0; i--) {
            n = n << 8 | b[at + i] & 0xff;
        }
        return n;
    }

    /** The next bytes of a stream. */
    private static final class Part extends InputStream {
        private final InputStream in;
        private long left;

        Part(InputStream in, long left) {
            this.in = in;
            this.left = left;
        }

        @Override public int read() throws IOException {
            int b = left > 0 ? in.read() : -1;
            left--;
            return b;
        }

        @Override public int read(byte[] b, int at, int n) throws IOException {
            if (n == 0) {
                return 0;
            }
            int got = left > 0 ? in.read(b, at, (int) Math.min(n, left)) : -1;
            left -= Math.max(0, got);
            return got;
        }
    }

    /** The menu's part behind the code: picture, name and version, files. It is read when the code before it has been. */
    private static final class Menu extends InputStream {
        private final InputStream in;
        private final byte[] picture;
        private InputStream out;

        Menu(InputStream in, byte[] picture) {
            this.in = in;
            this.picture = picture;
        }

        private InputStream out() throws IOException {
            if (out == null) {
                byte[] b = Words.read(in);
                out = new java.io.ByteArrayInputStream(b);
                if (b.length >= 56 && b[0] == 'A' && b[1] == 'S' && b[2] == 'E' && b[3] == 'T') {
                    java.io.ByteArrayOutputStream all = new java.io.ByteArrayOutputStream();
                    java.nio.ByteBuffer head = java.nio.ByteBuffer.allocate(56).order(java.nio.ByteOrder.LITTLE_ENDIAN);
                    head.put(b, 0, 8);
                    for (int k = 0; k < 3; k++) {
                        long from = number(b, 8 + 16 * k, 8), n = number(b, 16 + 16 * k, 8);
                        if (from < 0 || n < 0 || from > b.length || n > b.length - from) {
                            return out;
                        }
                        byte[] p = k == 0 ? picture : java.util.Arrays.copyOfRange(b, (int) from, (int) (from + n));
                        head.putLong(p.length == 0 ? 0 : 56 + all.size()).putLong(p.length);
                        all.write(p);
                    }
                    out = new java.io.SequenceInputStream(new java.io.ByteArrayInputStream(head.array()), new java.io.ByteArrayInputStream(all.toByteArray()));
                }
            }
            return out;
        }

        @Override public int read() throws IOException {
            return out().read();
        }

        @Override public int read(byte[] b, int at, int n) throws IOException {
            return out().read(b, at, n);
        }

        @Override public void close() throws IOException {
            in.close();
        }
    }

    private static String digest(byte[] b) throws Exception {
        return GamePackage.hex(MessageDigest.getInstance("SHA-256").digest(b));
    }

    private static String textOf(Place at, String path) throws IOException {
        return at.size(path) < 0 ? "" : new String(Words.read(at.read(path)), StandardCharsets.UTF_8);
    }

    /** The files of the last setup; empty when there was none. */
    private static Map<String, Object> record(Place at, String home) {
        try {
            return Json.map(Json.map(Json.read(textOf(at, home + RECORD))).get("files"));
        } catch (IOException | RuntimeException e) {
            return new LinkedHashMap<>();
        }
    }

    /** The last lines count, as in the program: the native renderer, and with it the graphics file that this setup makes. */
    private static boolean nativeOn(String settings, String pack) {
        String last = "", from = "";
        for (String row : settings.split("\\R")) {
            if (row.trim().startsWith("R3HD_RENDERER=")) {
                last = row.trim().substring(14).trim();
            } else if (row.trim().startsWith("R3HD_NATIVE_SHADERS=")) {
                from = row.trim().substring(20).trim();
            }
        }
        return last.equals("plume") && (from.isEmpty() || from.toLowerCase(java.util.Locale.ROOT).endsWith("/" + pack));
    }

    static final String UPDATE = "Rayman 3 HD Switch update/";

    private void checkArchive() throws Exception {   // first of all: nothing of a damaged archive reaches the card
        for (Map.Entry<String, Object[]> f : files.entrySet()) {
            file = f.getKey();
            if (!sha(entry(above + f.getKey()), null, false).equals(f.getValue()[1])) {
                throw damaged(f.getKey());
            }
        }
    }

    /** Only what a new version replaces, for copying over the folder on the console's card. It cannot touch settings, saves or the game there. */
    Result update(Place at, String chosen, File pack, byte[] picture) throws Exception {
        Result out = new Result();
        String home = UPDATE + "switch/r3hd/";
        out.home = (chosen.isEmpty() ? "" : chosen + "/") + UPDATE + "switch";
        checkArchive();
        long need = 1 << 20;
        for (Object[] f : files.values()) {
            need += (long) f[0];
        }
        long free = at.free();
        need += pack == null ? 0 : pack.length();
        if (free != Place.NONE && free < need) {
            throw new Importer.Problem(Words.of("Not enough free space there: %s MB are needed, %s MB are free.", need >> 20, free >> 20));
        }
        all = need;
        Map<String, Object> graphics = part.get("graphics") == null ? null : Json.map(part.get("graphics"));
        Map<String, Object> other = new LinkedHashMap<>();
        if (graphics != null) {
            String where = home + graphics.get("file");
            if (recipe.equals(ShaderPack.RECIPE) && pack != null && ShaderPack.ready(pack)) {
                byte[] b = java.nio.file.Files.readAllBytes(pack.toPath());
                file = String.valueOf(graphics.get("file"));
                put(at, where, new java.io.ByteArrayInputStream(b), digest(b));
                step(b.length);
                other = Json.map(graphics.get("settings"));
            } else {
                out.noNative = recipe.equals(ShaderPack.RECIPE) ? Words.of("there is no graphics file") : Words.of("the archive and this app are of different versions");
                if (at.size(where) != Place.NONE) {   // of an earlier update
                    at.delete(where);
                }
            }
        }
        List<?> yours = part.get("yours") instanceof List ? (List<?>) part.get("yours") : new ArrayList<>();
        for (String name : files.keySet()) {
            file = name;
            String own = other.containsKey(name) ? String.valueOf(other.get(name)) : name;
            if (!files.containsKey(own)) {
                throw damaged(own);
            }
            int dot = name.lastIndexOf('.');
            put(at, home + (yours.contains(name) ? name.substring(0, dot) + "_new" + name.substring(dot) : name), made(name, own, picture), sha(made(name, own, picture), null, false));
            step((long) files.get(own)[0]);
        }
        percent = 100;
        return out;
    }

    /** chosen: the path of the place as far as it is known; list: the game's files (name: size, SHA-256); game: the app's checked copy; pack, picture: null when there is none. */
    Result prepare(Place at, String chosen, Map<String, Object[]> list, File game, File pack, byte[] picture) throws Exception {
        Result out = new Result();
        String home = below(chosen), target = home + content, staged = home + "content_new";
        out.home = home.isEmpty() ? chosen : home.substring(0, home.length() - 1);
        checkArchive();
        long size = 0, room = ((Double) part.get("free_mb")).longValue() << 20, program = 0;
        for (Object[] f : list.values()) {
            size += (long) f[0];
        }
        for (Object[] f : files.values()) {
            program += (long) f[0];
        }
        boolean present = !at.names(target).isEmpty();
        all = size;
        boolean complete = present;
        for (Map.Entry<String, Object[]> f : list.entrySet()) {
            if (!complete) {
                break;
            }
            file = f.getKey();
            complete = same(at, target + "/" + f.getKey(), (long) f.getValue()[0], (String) f.getValue()[1], true);
        }
        long need = program + room;
        for (Map.Entry<String, Object[]> f : list.entrySet()) {
            if (!complete && at.size(staged + "/" + f.getKey()) != (long) f.getValue()[0]) {
                need += ((long) f.getValue()[0] + CLUSTER - 1) / CLUSTER * CLUSTER;
            }
        }
        long free = at.free();
        if (free != Place.NONE && free < need) {
            throw new Importer.Problem(Words.of("Not enough free space there: %s MB are needed, %s MB are free.", need >> 20, free >> 20));
        }
        if (!complete) {
            done = 0;
            all = size * 2;
            for (Map.Entry<String, Object[]> f : list.entrySet()) {   // what an interrupted run has copied is compared and kept
                String path = staged + "/" + f.getKey(), sha = (String) f.getValue()[1];
                long n = (long) f.getValue()[0], before = done;
                file = f.getKey();
                if (!same(at, path, n, sha, true)) {
                    done = before;
                    try (OutputStream o = at.write(path)) {
                        if (!sha(new FileInputStream(new File(game, f.getKey())), o, true).equals(sha)) {
                            throw new Importer.Problem(Words.of("The app's own copy of the game is damaged: %s", f.getKey()));
                        }
                    }
                    if (!same(at, path, n, sha, true)) {
                        throw unlike(path);
                    }
                }
                done = before + 2 * n;
            }
            if (present) {
                int k = 0;
                while (at.size(home + "content_old" + (k == 0 ? "" : k)) != Place.NONE) {
                    k++;
                }
                out.aside = "content_old" + (k == 0 ? "" : k);
                at.rename(target, out.aside);
            } else if (at.size(target) == Place.FOLDER) {
                at.delete(target);
            }
            at.rename(staged, content);
            out.newGame = true;
        }
        percent = 99;
        Map<String, Object> graphics = part.get("graphics") == null ? null : Json.map(part.get("graphics"));
        Map<String, Object> other = new LinkedHashMap<>();
        if (graphics != null) {
            String where = home + graphics.get("file");
            if (!recipe.equals(ShaderPack.RECIPE)) {
                out.noNative = Words.of("the archive and this app are of different versions");
            } else if (pack == null || !ShaderPack.ready(pack)) {
                out.noNative = Words.of("there is no graphics file");
            } else {
                file = String.valueOf(graphics.get("file"));
                byte[] b = java.nio.file.Files.readAllBytes(pack.toPath());
                put(at, where, new java.io.ByteArrayInputStream(b), digest(b));
                other = Json.map(graphics.get("settings"));
            }
            String mark = where.substring(0, where.lastIndexOf('/') + 1) + MARK;
            if (at.size(mark) != Place.NONE) {
                at.delete(mark);
            }
        }
        Map<String, Object> before = record(at, home);
        Map<String, String> now = new LinkedHashMap<>();
        Object old = part.get("former") == null ? null : Json.map(part.get("former")).get("settings.txt");
        List<?> former = old instanceof List ? (List<?>) old : new ArrayList<>();   // settings.txt of test versions and candidates: nobody's own
        List<?> yours = part.get("yours") instanceof List ? (List<?>) part.get("yours") : new ArrayList<>();
        for (String name : files.keySet()) {
            file = name;
            String own = other.containsKey(name) ? String.valueOf(other.get(name)) : name;
            if (!files.containsKey(own)) {
                throw damaged(own);
            }
            String sha = (String) files.get(own)[1], path = home + name;
            if (yours.contains(name) && at.size(path) >= 0) {
                String was = sha(at.read(path), null, false);
                if (!was.equals(sha) && !was.equals(before.get(name)) && !former.contains(was)) {   // changed by its owner, or from before any setup
                    int dot = name.lastIndexOf('.');
                    put(at, home + name.substring(0, dot) + "_new" + name.substring(dot), entry(above + own), sha);
                    out.settingsKept = name;
                    now.put(name, String.valueOf(before.getOrDefault(name, "")));
                    continue;
                }
            }
            sha = sha(made(name, own, picture), null, false);
            put(at, path, made(name, own, picture), sha);
            now.put(name, sha);
        }
        // as the console will decide it: the settings on the card, and the graphics file that is really there
        out.nativeOn = graphics != null && recipe.equals(ShaderPack.RECIPE) && at.size(home + graphics.get("file")) > 0
            && ShaderPack.problem(Words.read(at.read(home + graphics.get("file")))).isEmpty() && nativeOn(textOf(at, home + "settings.txt"), folder + "/" + graphics.get("file"));
        StringBuilder r = new StringBuilder("{\n \"schema\": 1,\n \"name\": " + Json.quote(String.valueOf(part.get("name"))) + ",\n \"version\": " + Json.quote(version()) + ",\n \"files\": {");
        String comma = "\n";
        for (Map.Entry<String, String> f : now.entrySet()) {
            r.append(comma).append("  ").append(Json.quote(f.getKey())).append(": ").append(Json.quote(f.getValue()));
            comma = ",\n";
        }
        byte[] b = r.append("\n }\n}\n").toString().getBytes(StandardCharsets.UTF_8);
        put(at, home + RECORD, new java.io.ByteArrayInputStream(b), digest(b));
        percent = 100;
        return out;
    }
}
