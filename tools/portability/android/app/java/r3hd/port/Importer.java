package r3hd.port;

import android.content.ContentResolver;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.util.Log;
import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileWriter;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Copies the person's own game files into the app's folder: from the original package file, a ZIP or a folder. Only files that the
 * project's list names are written, each is checked against its SHA-256, and "content" appears only when all of them are right. What
 * was copied before an interruption is kept and not copied again. One import at a time; it goes on when the page is left.
 */
final class Importer {
    private static final class Want {
        final String path, sha;
        final long size;

        Want(String path, long size, String sha) {
            this.path = path;
            this.size = size;
            this.sha = sha;
        }
    }

    static final class Problem extends IOException {
        Problem(String text) {
            super(text);
        }
    }

    private static Importer now;
    private final Map<String, Want> list = new HashMap<>();   // lower-case path
    private final Set<String> done = new HashSet<>(), damaged = new TreeSet<>();
    private final File part, content, notes;
    private long total;
    volatile long copied;
    volatile String file = "", problem;
    volatile boolean running = true, finished, stop;

    static synchronized Importer current() {
        return now;
    }

    static synchronized void forget() {
        if (now != null && !now.running) {
            now = null;
        }
    }

    /** source: a document, or a folder when tree is true. */
    static synchronized void begin(Context context, File at, Uri source, boolean tree) throws IOException {
        if (now != null && now.running) {
            return;
        }
        Context app = context.getApplicationContext();
        Importer i = new Importer(app, at);
        now = i;
        new Thread(() -> i.work(app.getContentResolver(), source, tree), "import").start();
    }

    private Importer(Context app, File at) throws IOException {
        part = new File(at, "content.part");
        content = new File(at, "content");
        notes = new File(at, "content.done");
        try (BufferedReader in = new BufferedReader(new InputStreamReader(app.getAssets().open("content.tsv"), StandardCharsets.UTF_8))) {
            for (String line; (line = in.readLine()) != null; ) {
                String[] row = line.split("\t");
                Want w = new Want(row[0], Long.parseLong(row[1]), row[2]);
                list.put(row[0].toLowerCase(Locale.ROOT), w);
                total += w.size;
            }
        }
        if (notes.isFile() && part.isDirectory()) {
            try (BufferedReader in = new BufferedReader(new InputStreamReader(new FileInputStream(notes), StandardCharsets.UTF_8))) {
                for (String path; (path = in.readLine()) != null; ) {
                    Want w = list.get(path);
                    if (w != null && new File(part, w.path).length() == w.size && done.add(path)) {
                        copied += w.size;
                    }
                }
            }
        }
    }

    int percent() {
        return (int) (copied * 100 / Math.max(1, total));
    }

    private void work(ContentResolver r, Uri source, boolean tree) {
        try {
            if (!part.isDirectory() && !part.mkdirs()) {
                throw new Problem(Words.of("The app's folder cannot be written."));
            }
            long room = part.getUsableSpace(), need = total - copied + (64L << 20);
            if (room < need) {
                throw new Problem(Words.of("Not enough free storage: %s MB are needed, %s MB are free.", need >> 20, room >> 20));
            }
            if (tree) {
                folder(r, source, DocumentsContract.getTreeDocumentId(source), "", 0);
            } else {
                document(r, source);
            }
            if (done.size() < list.size()) {
                throw new Problem(missing());
            }
            if (!part.renameTo(content)) {
                throw new Problem(Words.of("The finished folder cannot be put in its place."));
            }
            notes.delete();
            finished = true;
        } catch (Exception e) {
            Log.w("r3hd", "import", e);
            problem = stop ? Words.of("Stopped. What was copied is kept; start again to go on.")
                : e instanceof Problem ? e.getMessage() : Words.of("The files cannot be read: %s", e.getMessage());
        }
        running = false;
    }

    private String missing() {
        StringBuilder s = new StringBuilder();
        s.append(Words.of("%s of %s game files are missing.", list.size() - done.size(), list.size()));
        if (!damaged.isEmpty()) {
            s.append(' ').append(Words.of("%s of them differ from the supported release: damaged, or changed by a mod.", damaged.size()));
        }
        s.append(' ').append(Words.of("For example:"));
        int n = 0;
        for (String p : new TreeSet<>(list.keySet())) {
            if (!done.contains(p) && n++ < 4) {
                s.append("\n    ").append(list.get(p).path);
            }
        }
        return s.append('\n').append(Words.of("The game must be Rayman 3 HD for the Xbox 360, version 0.0.0.1.")).toString();
    }

    private void document(ContentResolver r, Uri source) throws Exception {
        byte[] head = new byte[4];
        try (InputStream in = open(r, source)) {
            if (in.read(head) != 4) {
                throw new Problem(Words.of("The file is empty."));
            }
        }
        String magic = new String(head, StandardCharsets.ISO_8859_1);
        if (magic.equals("LIVE") || magic.equals("PIRS") || magic.equals("CON ")) {
            try (ParcelFileDescriptor f = r.openFileDescriptor(source, "r")) {
                new GamePackage(new FileInputStream(f.getFileDescriptor()).getChannel()).read((path, in) -> take(path, in));
            }
        } else if (magic.startsWith("PK")) {
            try (ZipInputStream zip = new ZipInputStream(open(r, source))) {
                for (ZipEntry e; (e = zip.getNextEntry()) != null; ) {
                    if (!e.isDirectory()) {
                        take(e.getName(), zip);
                    }
                }
            }
        } else {
            throw new Problem(Words.of("This is neither the game's original package nor a ZIP file."));
        }
    }

    private static InputStream open(ContentResolver r, Uri u) throws IOException {
        InputStream in = r.openInputStream(u);
        if (in == null) {
            throw new Problem(Words.of("The file cannot be opened."));
        }
        return in;
    }

    private void folder(ContentResolver r, Uri tree, String id, String path, int depth) throws Exception {
        if (depth > 12) {
            return;
        }
        String[] columns = {DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE};
        try (Cursor c = r.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, id), columns, null, null, null)) {
            while (c != null && c.moveToNext()) {
                String name = path + c.getString(1);
                if (DocumentsContract.Document.MIME_TYPE_DIR.equals(c.getString(2))) {
                    folder(r, tree, c.getString(0), name + "/", depth + 1);
                } else if (find(name) != null) {
                    try (InputStream in = open(r, DocumentsContract.buildDocumentUriUsingTree(tree, c.getString(0)))) {
                        take(name, in);
                    }
                }
            }
        }
    }

    /** The listed file this path ends with, whatever folders lie above the game's own. The names come from the list, never from outside. */
    private Want find(String path) {
        String p = path.replace('\\', '/').toLowerCase(Locale.ROOT);
        while (true) {
            Want w = list.get(p);
            int slash = p.indexOf('/');
            if (w != null || slash < 0) {
                return w;
            }
            p = p.substring(slash + 1);
        }
    }

    private void take(String path, InputStream in) throws Exception {
        if (stop) {
            throw new Problem("stopped");
        }
        Want w = find(path);
        String key = w == null ? null : w.path.toLowerCase(Locale.ROOT);
        if (w == null || done.contains(key)) {
            return;
        }
        file = w.path;
        File out = new File(part, w.path), folder = out.getParentFile();
        if (!folder.isDirectory() && !folder.mkdirs()) {
            throw new Problem(Words.of("A folder cannot be made: %s", folder));
        }
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        long before = copied, size = 0;
        byte[] buffer = new byte[1 << 17];
        try (OutputStream o = new FileOutputStream(out)) {
            for (int n; (n = in.read(buffer)) > 0 && size <= w.size; ) {
                if (stop) {
                    throw new Problem("stopped");
                }
                sha.update(buffer, 0, n);
                o.write(buffer, 0, n);
                size += n;
                copied = before + Math.min(size, w.size);
            }
        }
        if (size != w.size || !GamePackage.hex(sha.digest()).equals(w.sha)) {
            copied = before;
            damaged.add(key);
            out.delete();
            return;
        }
        damaged.remove(key);
        done.add(key);
        copied = before + w.size;
        try (BufferedWriter o = new BufferedWriter(new FileWriter(notes, true))) {
            o.write(key + "\n");
        }
    }
}
