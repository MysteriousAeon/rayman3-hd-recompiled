package r3hd.port;

import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Reads the Xbox 360 package the person downloaded from the Xbox store (STFS, read only). The same steps as tools/stfs_extract.py; every
 * block is checked against its SHA-1. Block layout after xenia-project's stfs_container_device.cc.
 */
final class GamePackage {
    interface Sink {
        void take(String path, InputStream in) throws Exception;
    }

    private static final int BLOCK = 0x1000, PER = 0xAA, PER2 = PER * PER;

    private static final class Entry {
        String name;
        boolean folder;
        int start, parent;
        long size;
    }

    private final FileChannel f;
    private final Map<Long, byte[]> tables = new HashMap<>();
    private final MessageDigest sha1;
    private final long base;
    private final int tableBlock, tableBlocks;

    GamePackage(FileChannel f) throws Exception {
        this.f = f;
        sha1 = MessageDigest.getInstance("SHA-1");
        ByteBuffer h = ByteBuffer.wrap(at(0, 0x971A));
        int header = h.getInt(0x340);
        if (h.getInt(0x360) != 0x5841123F || h.getInt(0x344) != 0x000D0000) {
            throw new Importer.Problem(Words.of("This package is not the game Rayman 3 HD."));
        }
        if (header < 0x971A || header > 0x20000 || h.getInt(0x3A9) != 0 || (h.get(0x379 + 2) & 1) == 0) {
            throw new Importer.Problem(Words.of("The package has a layout this app does not know."));
        }
        base = (header + BLOCK - 1) & ~(BLOCK - 1);
        tableBlocks = (h.get(0x37C) & 0xFF) | (h.get(0x37D) & 0xFF) << 8;
        tableBlock = three(h.array(), 0x37E);
    }

    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) {
            s.append(Character.forDigit(x >> 4 & 15, 16)).append(Character.forDigit(x & 15, 16));
        }
        return s.toString();
    }

    private static int three(byte[] b, int at) {   // little-endian
        return (b[at] & 0xFF) | (b[at + 1] & 0xFF) << 8 | (b[at + 2] & 0xFF) << 16;
    }

    private byte[] at(long where, int size) throws IOException {
        ByteBuffer b = ByteBuffer.allocate(size);
        while (b.hasRemaining()) {
            if (f.read(b, where + b.position()) < 0) {
                throw new Importer.Problem(Words.of("The package is not complete."));
            }
        }
        return b.array();
    }

    static long dataBlock(int n) {
        long level = PER, block = n;
        for (int i = 0; i < 3; i++) {
            block += (n + level) / level;
            if (n < level) {
                break;
            }
            level *= PER;
        }
        return block;
    }

    static long hashBlock(int n) {
        if (n < PER) {
            return 0;
        }
        return (long) (n / PER) * (PER + 1) + n / PER2 + 1 + (n >= PER2 ? 1 : 0);
    }

    /** The block's data; next[0] becomes the block after it. */
    private byte[] block(int n, int[] next) throws IOException {
        long where = base + (hashBlock(n) << 12);
        byte[] table = tables.get(where);
        if (table == null) {
            tables.put(where, table = at(where, BLOCK));
        }
        byte[] data = at(base + (dataBlock(n) << 12), BLOCK);
        int e = n % PER * 0x18;
        if (!Arrays.equals(sha1.digest(data), Arrays.copyOfRange(table, e, e + 20))) {
            throw new Importer.Problem(Words.of("The package is damaged (block %s).", n));
        }
        next[0] = (table[e + 21] & 0xFF) << 16 | (table[e + 22] & 0xFF) << 8 | table[e + 23] & 0xFF;
        return data;
    }

    private List<Entry> entries() throws IOException {
        List<Entry> out = new ArrayList<>();
        int[] next = {tableBlock};
        for (int t = 0; t < tableBlocks; t++) {
            byte[] d = block(next[0], next);
            ByteBuffer b = ByteBuffer.wrap(d);
            for (int i = 0; i < BLOCK && d[i] != 0; i += 0x40) {
                Entry e = new Entry();
                e.name = new String(d, i, d[i + 0x28] & 0x3F, StandardCharsets.ISO_8859_1);
                e.folder = (d[i + 0x28] & 0x80) != 0;
                e.start = three(d, i + 0x2F);
                e.parent = b.getShort(i + 0x32) & 0xFFFF;
                e.size = b.getInt(i + 0x34) & 0xFFFFFFFFL;
                out.add(e);
            }
        }
        return out;
    }

    void read(Sink sink) throws Exception {
        List<Entry> all = entries();
        for (Entry e : all) {
            if (e.folder) {
                continue;
            }
            StringBuilder path = new StringBuilder(e.name);
            int up = e.parent;
            for (int depth = 0; up != 0xFFFF; depth++) {
                if (up >= all.size() || depth > 16) {
                    throw new Importer.Problem(Words.of("The package's list of files is damaged."));
                }
                path.insert(0, all.get(up).name + "/");
                up = all.get(up).parent;
            }
            sink.take(path.toString(), new Blocks(e));
        }
    }

    private final class Blocks extends InputStream {
        private final int[] next;
        private long left;
        private byte[] data = new byte[0];
        private int pos, end;

        Blocks(Entry e) {
            next = new int[] {e.start};
            left = e.size;
        }

        private boolean fill() throws IOException {
            if (pos == end && left > 0) {
                data = block(next[0], next);
                pos = 0;
                end = (int) Math.min(left, BLOCK);
                left -= end;
            }
            return pos < end;
        }

        @Override public int read() throws IOException {
            return fill() ? data[pos++] & 0xFF : -1;
        }

        @Override public int read(byte[] b, int off, int len) throws IOException {
            if (len == 0) {
                return 0;
            }
            if (!fill()) {
                return -1;
            }
            int n = Math.min(len, end - pos);
            System.arraycopy(data, pos, b, off, n);
            pos += n;
            return n;
        }
    }
}
