package r3hd.port;

import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/** The parts of the app that need no phone, on the computer's Java: java AppTest FOLDER [PACKAGE CONTENT.tsv] */
public final class AppTest {
    private static int failed, count;

    private static void check(String what, boolean good) {
        count++;
        failed += good ? 0 : 1;
        System.out.println((good ? "PASS " : "FAIL ") + what);
    }

    private static byte[] zip(String... rows) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        try (ZipOutputStream z = new ZipOutputStream(b)) {
            for (int i = 0; i < rows.length; i += 2) {
                z.putNextEntry(new ZipEntry(rows[i]));
                z.write(rows[i + 1].getBytes(StandardCharsets.UTF_8));
                z.closeEntry();
            }
        }
        return b.toByteArray();
    }

    private static String error(File home, byte[] data) {
        try {
            Saves.read(home, new ByteArrayInputStream(data));
            return "";
        } catch (IOException e) {
            return e.getMessage();
        }
    }

    /** A save in the form of the game's: a level and a score. */
    private static void save(File home, String slot, String head, String level, int score) throws IOException {
        byte[] b = new byte[510], h = new byte[328];
        System.arraycopy("AAAA".getBytes(StandardCharsets.UTF_8), 0, b, 0, 4);
        System.arraycopy(level.getBytes(StandardCharsets.UTF_8), 0, b, 152, level.length());
        b[14] = (byte) (score >> 8);
        b[15] = (byte) score;
        for (Object[] o : new Object[][] {{slot, b}, {head, h}}) {
            File f = new File(home, "user/" + o[0]);
            f.getParentFile().mkdirs();
            Files.write(f.toPath(), (byte[]) o[1]);
        }
    }

    private static void history(File home, String slot, String head) throws IOException {
        SaveHistory h = new SaveHistory(home);
        check("history: without saves nothing is kept", !h.look(true) && h.list().isEmpty());
        save(home, slot, head, "intro_15", 500);
        check("history: a change is kept when it stayed for one look, and once", !h.look(false) && h.look(false) && !h.look(false) && !h.look(true));
        check("history: what is there now is not offered; a new start knows the last copy", h.list().isEmpty() && !new SaveHistory(home).look(true));
        save(home, slot, head, "wood_11", 900);
        File body = new File(home, "user/" + slot), marks = new File(home, "user/achievements/5841123F.toml");
        h.look(true);
        marks.getParentFile().mkdirs();
        Files.write(marks.toPath(), new byte[] {1});
        check("history: the earlier state is offered with its place and score", h.list().size() == 1 && h.list().get(0).place().equals("The Fairy Council") && h.list().get(0).score == 500);
        Files.write(body.toPath(), new byte[100]);
        check("history: a damaged save is not kept, both good ones are offered", !h.look(true) && h.list().size() == 2);
        h.bring(h.list().get(1));
        check("history: a save is brought back, the others and the achievements stay", new String(Files.readAllBytes(body.toPath()), 152, 8, StandardCharsets.UTF_8).equals("intro_15")
              && h.list().size() == 1 && h.list().get(0).level.equals("wood_11") && marks.length() == 1);
        for (int i = 0; i < 40; i++) {
            save(home, slot, head, "sea_10", i);
            h.look(true);
        }
        check("history: the newest are kept, up to the limit", new File(home, "save_history").listFiles().length == SaveHistory.MOST && h.list().get(0).score == 38);
    }

    public static void main(String[] a) throws Exception {
        File home = new File(a[0]);
        String p = "B13EBABEBABEBABE/5841123F/", slot = p + "00000001/slot1/slot1", head = p + "Headers/00000001/slot1.header";
        check("a save with its header is taken, also under folders above", Saves.read(home, new ByteArrayInputStream(zip("user/" + slot, "one", "user/" + head, "h"))) == 1
              && Saves.count(home) == 1);
        check("a second import keeps the saves before it", Saves.read(home, new ByteArrayInputStream(zip(slot, "two", head, "h"))) == 1
              && home.listFiles((d, n) -> n.startsWith("saves-before-")).length == 1
              && new String(Files.readAllBytes(new File(home, "user/" + slot).toPath()), StandardCharsets.UTF_8).equals("two"));
        check("a save without its header is refused and changes nothing", error(home, zip(slot, "bad")).contains("not complete")
              && new String(Files.readAllBytes(new File(home, "user/" + slot).toPath()), StandardCharsets.UTF_8).equals("two") && !new File(home, "user.new").exists());
        check("a file without saves is refused", error(home, zip("readme.txt", "x")).contains("no saved games") && Saves.count(home) == 1);
        check("a name that leaves the folder is not taken", Saves.inside(p + "00000001/../..") == null && Saves.inside("../../x") == null
              && Saves.inside(slot).equals(slot) && Saves.inside("C:\\a\\" + slot.replace('/', '\\')).equals(slot));
        check("values take their places in order, also ones that look like a place", Words.of("%s of %s %", "%s", 9).equals("%s of 9 %"));
        history(new File(home, "history"), slot, head);
        long t = 1767268800000L;
        StartGuard one = new StartGuard(null, false, false, "k", t), two = new StartGuard(one.next, true, false, "k", t + 1), three = new StartGuard(two.next, true, false, "k", t + 2);
        check("two starts without a picture give basic graphics, one does not", !one.basic && !two.basic && three.basic);
        check("a good basic start changes nothing, new settings or a day end it", new StartGuard(three.next, true, true, "k", t + 3).basic
              && !new StartGuard(three.next, true, true, "other", t + 3).basic && !new StartGuard(three.next, true, true, "k", t + 90_000_000).basic);
        check("a picture between two failures starts the count again", !new StartGuard(new StartGuard(two.next, true, true, "k", t + 2).next, true, false, "k", t + 3).basic);
        check("a start that ended before the graphics were asked does not count", !new StartGuard(two.next, false, false, "k", t + 2).basic);
        check("a crash after the first picture is a failed start, two give basic graphics", !StartGuard.good(true, true, false)
              && new StartGuard(new StartGuard(one.next, true, StartGuard.good(true, true, false), "k", t + 1).next, true, StartGuard.good(true, true, false), "k", t + 2).basic);
        check("going away, closing and three minutes of play are no failure, no picture always is", StartGuard.good(true, false, false) && StartGuard.good(true, true, true)
              && !StartGuard.good(false, false, true) && !StartGuard.good(false, true, false));
        check("a broken note is no note", !new StartGuard("x y", true, false, "k", t).basic && !new StartGuard("9 0 zz k", true, true, "k", t).basic);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        File saved = new File(home, "user/" + slot);
        long day = 1767268800000L;   // 2026-01-01, 12:00 UTC
        check("a time can be set here", saved.setLastModified(day));
        check("what is copied out can be brought in", Saves.write(home, out) == 2 && error(home, out.toByteArray()).isEmpty());
        check("a save keeps its own date on the way", Math.abs(saved.lastModified() - day) <= 2000);
        if (a.length == 3) {
            Map<String, String> want = new HashMap<>();
            try (BufferedReader in = new BufferedReader(new InputStreamReader(new FileInputStream(a[2]), StandardCharsets.UTF_8))) {
                for (String line; (line = in.readLine()) != null; ) {
                    want.put(line.substring(0, line.indexOf('\t')), line.substring(line.indexOf('\t') + 1));
                }
            }
            int[] good = {0, 0};
            try (FileInputStream f = new FileInputStream(a[1])) {
                new GamePackage(f.getChannel()).read((path, in) -> {
                    MessageDigest sha = MessageDigest.getInstance("SHA-256");
                    byte[] b = new byte[1 << 17];
                    long size = 0;
                    for (int n; (n = in.read(b)) > 0; size += n) {
                        sha.update(b, 0, n);
                    }
                    good[(size + "\t" + GamePackage.hex(sha.digest())).equals(want.get(path)) ? 0 : 1]++;
                });
            }
            check("every file of the package has its listed size and SHA-256: " + good[0] + " right, " + good[1] + " wrong", good[0] == want.size() && good[1] == 0);
        }
        System.out.println("ANDROID_APP_TEST " + (failed == 0 ? "PASS " : "FAIL ") + (count - failed) + "/" + count);
        System.exit(failed == 0 ? 0 : 1);
    }
}
