package r3hd.port;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.zip.CRC32;

/**
 * Makes the graphics file of the native renderer on the phone (G6-P340), from the game that the app has already checked: the same steps, the same
 * compiler and the same bytes as tools/native_renderer/make_shader_pack.py on a computer. Nothing is downloaded or sent. The compiler is a program
 * of its own (libdxc.so in the app's folder of libraries, the only place from which Android starts one), so that a fault in it ends only itself.
 */
final class ShaderMaker {
    static final class Stopped extends IOException {
        Stopped() {
            super("stopped");
        }
    }

    private static final String[] ENTRY = {"R3VSMain", "R3PSMain", "PSMain"};
    private final File libraries, headers, work;
    private final AtomicInteger done = new AtomicInteger();
    private volatile int count = 95;
    volatile boolean stop;
    int threads = Math.max(1, Math.min(4, Runtime.getRuntime().availableProcessors()));

    /** libraries: with libdxc.so and libdxcompiler.so; headers: the folder above shaders/; work: a folder of its own that is emptied. */
    ShaderMaker(File libraries, File headers, File work) {
        this.libraries = libraries;
        this.headers = headers;
        this.work = work;
    }

    int percent() {
        return Math.min(99, done.get() * 100 / Math.max(1, count));
    }

    static void clear(File f) {
        File[] all = f.listFiles();
        for (File x : all == null ? new File[0] : all) {
            clear(x);
        }
        f.delete();
    }

    private static byte[] bytes(String hex) {
        byte[] b = new byte[hex.length() / 2];
        for (int i = 0; i < b.length; i++) {
            b[i] = (byte) Integer.parseInt(hex.substring(2 * i, 2 * i + 2), 16);
        }
        return b;
    }

    private static byte[] key(File psm) throws Exception {
        MessageDigest h = MessageDigest.getInstance("SHA-256");
        h.update(bytes(ShaderPack.RECIPE));
        File[] all = psm.listFiles(File::isFile);
        Arrays.sort(all, (a, b) -> a.getName().toLowerCase(Locale.ROOT).compareTo(b.getName().toLowerCase(Locale.ROOT)));
        for (File f : all) {
            byte[] data = Files.readAllBytes(f.toPath());
            h.update((f.getName().toLowerCase(Locale.ROOT) + ":" + data.length + ":").getBytes(StandardCharsets.UTF_8));
            h.update(data);
        }
        return Arrays.copyOf(h.digest(), 16);
    }

    /** exact() of the original: every sum and product of a vertex shader is marked NoContraction. */
    static byte[] exact(byte[] spirv) {
        ByteBuffer w = ByteBuffer.wrap(spirv).order(ByteOrder.LITTLE_ENDIAN);
        Set<Integer> marked = new HashSet<>();
        ByteArrayOutputStream marks = new ByteArrayOutputStream();
        int[] results = new int[spirv.length / 4];
        int n = 0, types = -1;
        for (int i = 20; i < spirv.length; ) {
            int length = w.getInt(i) >>> 16, op = w.getInt(i) & 0xFFFF;
            if (op == 71 && w.getInt(i + 8) == 42) {
                marked.add(w.getInt(i + 4));
            } else if (op >= 19 && op <= 39 && types < 0) {
                types = i;
            } else if (op == 129 || op == 131 || op == 133 || op == 142 || op == 145 || op == 148) {
                results[n++] = w.getInt(i + 8);
            }
            i += 4 * Math.max(1, length);
        }
        for (int i = 0; i < n; i++) {
            if (!marked.contains(results[i])) {
                byte[] mark = ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN).putInt(3 << 16 | 71).putInt(results[i]).putInt(42).array();
                marks.write(mark, 0, 12);
            }
        }
        return ByteBuffer.allocate(spirv.length + marks.size()).put(spirv, 0, types).put(marks.toByteArray()).put(spirv, types, spirv.length - types).array();
    }

    private byte[] compile(int i, ShaderPort.Entry e) throws Exception {
        File out = new File(work, i + ".spv"), said = new File(work, i + ".txt");
        String[] stage = e.kind == 0 ? new String[] {"-T", "vs_6_0", "-fvk-invert-y"} : new String[] {"-T", "ps_6_0"};
        List<String> command = new java.util.ArrayList<>(Arrays.asList(new File(libraries, "libdxc.so").getPath(), "-spirv", "-fspv-target-env=vulkan1.0",
            "-fvk-use-dx-layout", "-Wno-ignored-attributes", "-I" + headers.getPath()));
        command.addAll(Arrays.asList(stage));
        command.addAll(Arrays.asList("-E", ENTRY[e.kind], "-Fo", out.getPath(), e.file.getPath()));
        ProcessBuilder b = new ProcessBuilder(command).redirectErrorStream(true).redirectOutput(said);
        b.environment().put("LD_LIBRARY_PATH", libraries.getPath());
        Process p = b.start();
        try {
            for (int waited = 0; !p.waitFor(200, TimeUnit.MILLISECONDS); waited++) {
                if (stop) {
                    throw new Stopped();
                }
                if (waited > 600) {
                    throw new IOException("DXC: " + e.name + ": no answer for two minutes");
                }
            }
        } finally {
            p.destroyForcibly();
        }
        if (p.exitValue() != 0 || !out.isFile()) {
            String s = new String(Files.readAllBytes(said.toPath()), StandardCharsets.UTF_8).trim();
            throw new IOException("DXC: " + e.name + ": " + p.exitValue() + " " + s.substring(0, Math.min(500, s.length())));
        }
        byte[] code = Files.readAllBytes(out.toPath());
        return e.kind == 0 ? exact(code) : code;
    }

    private static void pad(ByteArrayOutputStream to, byte[] b) {
        to.write(b, 0, b.length);
        to.write(new byte[3], 0, -b.length & 3);
    }

    /** The complete file; expect: its SHA-256 on every computer. */
    byte[] make(File psm, String expect) throws Exception {
        clear(work);
        try {
            if (!work.mkdirs() || !new File(psm, "vertexShaderCache_xenon.bin").isFile()) {
                throw new IOException(psm + " or " + work);
            }
            List<ShaderPort.Entry> all = ShaderPort.convert(psm, work);
            count = all.size();
            byte[][] codes = new byte[count][];
            Exception[] wrong = {null};
            AtomicInteger next = new AtomicInteger();
            Thread[] team = new Thread[threads];
            for (int t = 0; t < threads; t++) {
                team[t] = new Thread(() -> {
                    for (int i; (i = next.getAndIncrement()) < codes.length; done.incrementAndGet()) {
                        synchronized (wrong) {
                            if (wrong[0] != null) {
                                return;
                            }
                        }
                        try {
                            if (stop) {
                                throw new Stopped();
                            }
                            codes[i] = all.get(i).file == null ? new byte[0] : compile(i, all.get(i));
                        } catch (Exception e) {
                            synchronized (wrong) {
                                wrong[0] = wrong[0] == null ? e : wrong[0];
                            }
                        }
                    }
                }, "shaders");
                team[t].start();
            }
            for (Thread t : team) {
                t.join();
            }
            if (wrong[0] != null) {
                throw wrong[0];
            }
            ByteArrayOutputStream body = new ByteArrayOutputStream(2 << 20);
            for (int i = 0; i < count; i++) {
                ShaderPort.Entry e = all.get(i);
                byte[] name = (e.name + "\0").getBytes(StandardCharsets.ISO_8859_1);
                pad(body, ByteBuffer.allocate(20).order(ByteOrder.LITTLE_ENDIAN).putInt(e.kind).putInt(e.extra).putInt(name.length).putInt(e.ucode.length).putInt(codes[i].length).array());
                pad(body, name);
                pad(body, e.ucode);
                pad(body, codes[i]);
            }
            CRC32 sum = new CRC32();
            sum.update(body.toByteArray());
            byte[] pack = ByteBuffer.allocate(64 + body.size()).order(ByteOrder.LITTLE_ENDIAN).put("R3SP".getBytes(StandardCharsets.US_ASCII)).putInt(2).putInt(count)
                .putInt(64 + body.size()).put(key(psm)).put(bytes(ShaderPack.RECIPE)).putInt((int) sum.getValue()).put(new byte[12]).put(body.toByteArray()).array();
            String sha = GamePackage.hex(MessageDigest.getInstance("SHA-256").digest(pack));
            if (!sha.equals(expect)) {
                throw new IOException("the result differs from the tested one: " + sha.substring(0, 16));
            }
            return pack;
        } finally {
            clear(work);
        }
    }

    /** Makes it and puts it in place; an earlier file stays until then. */
    void make(File psm, String expect, File target) throws Exception {
        try (InputStream in = new ByteArrayInputStream(make(psm, expect))) {
            ShaderPack.bring(in, target);
        }
    }
}
