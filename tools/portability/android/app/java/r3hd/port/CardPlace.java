package r3hd.port;

import android.content.ContentResolver;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.system.ErrnoException;
import android.system.Os;
import android.system.StructStatVfs;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** A folder from Android's own chooser (Storage Access Framework): the app sees this folder and nothing else of the card, and needs no permission for storage. */
final class CardPlace implements Place {
    private static final class Node {
        final String id, name;
        final boolean folder;
        long size;
        Map<String, Node> inside;   // by lower-case name, as cards have it; null: not read yet

        Node(String id, String name, boolean folder, long size) {
            this.id = id;
            this.name = name;
            this.folder = folder;
            this.size = size;
        }
    }

    private final ContentResolver r;
    private final Uri tree;
    private final Node top;

    CardPlace(Context c, Uri tree) {
        r = c.getContentResolver();
        this.tree = tree;
        top = new Node(DocumentsContract.getTreeDocumentId(tree), "", true, FOLDER);
    }

    /** The folder's path on its card, "" for the card itself. Only Android's own storage says it; elsewhere the last name is all there is. */
    static String chosen(Uri tree) {
        String id = DocumentsContract.getTreeDocumentId(tree);
        return id.substring(id.indexOf(':') + 1);
    }

    /** Storage inside the phone; anything else may be a card or a drive that is taken out. */
    static boolean onPhone(Uri tree) {
        return "com.android.externalstorage.documents".equals(tree.getAuthority()) && DocumentsContract.getTreeDocumentId(tree).startsWith("primary:");
    }

    private Uri uri(Node n) {
        return DocumentsContract.buildDocumentUriUsingTree(tree, n.id);
    }

    private static String low(String s) {
        return s.toLowerCase(Locale.ROOT);
    }

    private Map<String, Node> inside(Node n) throws IOException {
        if (n.inside == null) {
            Map<String, Node> all = new LinkedHashMap<>();
            String[] columns = {Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE, Document.COLUMN_SIZE};
            try (Cursor c = r.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, n.id), columns, null, null, null)) {
                if (c == null) {
                    throw new IOException(n.name);
                }
                while (c.moveToNext()) {
                    boolean folder = Document.MIME_TYPE_DIR.equals(c.getString(2));
                    all.put(low(c.getString(1)), new Node(c.getString(0), c.getString(1), folder, folder ? FOLDER : c.getLong(3)));
                }
            } catch (RuntimeException e) {   // the card was taken out, or the permission is gone
                throw new IOException(e.getMessage());
            }
            n.inside = all;
        }
        return n.inside;
    }

    private Node find(String path) throws IOException {
        Node n = top;
        for (String p : path.split("/")) {
            if (!p.isEmpty()) {
                n = n == null || !n.folder ? null : inside(n).get(low(p));
            }
        }
        return n;
    }

    private Node make(Node in, String name, boolean folder) throws IOException {
        Uri u;
        try {
            u = DocumentsContract.createDocument(r, uri(in), folder ? Document.MIME_TYPE_DIR : "application/octet-stream", name);
        } catch (RuntimeException e) {
            throw new IOException(e.getMessage());
        }
        if (u == null) {
            throw new IOException(name);
        }
        Node n = new Node(DocumentsContract.getDocumentId(u), name, folder, folder ? FOLDER : 0);
        if (folder) {
            n.inside = new LinkedHashMap<>();
        }
        try (Cursor c = r.query(u, new String[] {Document.COLUMN_DISPLAY_NAME}, null, null, null)) {
            if (c == null || !c.moveToFirst() || !c.getString(0).equals(name)) {   // some places add an ending or a number
                DocumentsContract.deleteDocument(r, u);
                throw new Importer.Problem(Words.of("This folder does not keep the names of files as they are. Choose another folder."));
            }
        }
        inside(in).put(low(name), n);
        return n;
    }

    private static String above(String path) {
        return path.contains("/") ? path.substring(0, path.lastIndexOf('/')) : "";
    }

    private static String last(String path) {
        return path.substring(path.lastIndexOf('/') + 1);
    }

    private Node folder(String path) throws IOException {
        Node n = top;
        for (String p : path.split("/")) {
            if (!p.isEmpty()) {
                Node next = inside(n).get(low(p));
                n = next == null ? make(n, p, true) : next;
                if (!n.folder) {
                    throw new IOException(path);
                }
            }
        }
        return n;
    }

    @Override public long size(String path) throws IOException {
        Node n = find(path);
        return n == null ? NONE : n.size;
    }

    @Override public List<String> names(String path) throws IOException {
        List<String> out = new ArrayList<>();
        Node n = find(path);
        if (n != null && n.folder) {
            for (Node x : inside(n).values()) {
                out.add(x.name);
            }
        }
        return out;
    }

    @Override public InputStream read(String path) throws IOException {
        Node n = find(path);
        InputStream in = n == null ? null : r.openInputStream(uri(n));
        if (in == null) {
            throw new IOException(path);
        }
        return in;
    }

    @Override public OutputStream write(String path) throws IOException {
        Node in = folder(above(path)), was = inside(in).get(low(last(path)));
        Node n = was == null ? make(in, last(path), false) : was;
        ParcelFileDescriptor f = r.openFileDescriptor(uri(n), "rwt");
        if (n.folder || f == null) {
            throw new IOException(path);
        }
        return new FileOutputStream(f.getFileDescriptor()) {
            private long all;
            private boolean closed;

            @Override public void write(int b) throws IOException {
                super.write(b);
                all++;
            }

            @Override public void write(byte[] b, int off, int len) throws IOException {
                super.write(b, off, len);
                all += len;
            }

            @Override public void close() throws IOException {
                if (!closed) {
                    closed = true;
                    n.size = all;
                    try {
                        getFD().sync();
                    } finally {
                        super.close();
                        f.close();
                    }
                }
            }
        };
    }

    @Override public void rename(String path, String name) throws IOException {
        Node in = find(above(path)), n = find(path);
        if (in == null || n == null || inside(in).containsKey(low(name))) {
            throw new IOException(path);
        }
        try {
            if (DocumentsContract.renameDocument(r, uri(n), name) == null) {
                throw new IOException(path);
            }
        } catch (RuntimeException e) {
            throw new IOException(e.getMessage());
        }
        in.inside = null;   // the names of everything below have changed as well
        if (!find((above(path).isEmpty() ? "" : above(path) + "/") + name).name.equals(name)) {
            throw new IOException(name);
        }
    }

    @Override public void delete(String path) throws IOException {
        Node in = find(above(path)), n = find(path);
        try {
            if (n != null && !DocumentsContract.deleteDocument(r, uri(n))) {
                throw new IOException(path);
            }
        } catch (RuntimeException e) {
            throw new IOException(e.getMessage());
        }
        if (n != null) {
            inside(in).remove(low(last(path)));
        }
    }

    @Override public long free() throws IOException {
        // a folder cannot be asked everywhere, a file can: the smallest question is a file of our own
        String probe = "r3hd_free.tmp";
        try {
            write(probe).close();
            try (ParcelFileDescriptor f = r.openFileDescriptor(uri(find(probe)), "r")) {
                StructStatVfs v = Os.fstatvfs(f.getFileDescriptor());
                return v.f_bavail * v.f_frsize;
            } catch (ErrnoException e) {
                return NONE;
            }
        } finally {
            if (size(probe) != NONE) {
                delete(probe);
            }
        }
    }
}
