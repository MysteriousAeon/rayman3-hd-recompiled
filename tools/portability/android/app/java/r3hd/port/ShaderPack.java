package r3hd.port;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.zip.CRC32;

/**
 * The graphics file of the native renderer (G6-P338): made on a computer from the person's own game (tools/portability/graphics_file.py), brought in
 * here. The head is described in tools/native_renderer/make_shader_pack.py. problem() refuses all that ReadShaderPack of src/shader_pack.h refuses, so
 * that the app never calls a file ready which the game then does not take (tools/g6p338_shader_pack_regression.py compares the two).
 */
final class ShaderPack {
    static final String NAME = "native_renderer_shaders.bin";
    static final String RECIPE = "22f55997b0a1b58e40419faadfbe15a4";   // make_shader_pack.py --recipe
    private static final int VERSION = 2, HEAD = 64, MOST = 64 << 20;

    private ShaderPack() {}

    /** Empty: complete and of this version. Otherwise damaged or version. */
    static String problem(byte[] b) {
        ByteBuffer n = ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN);
        if (b.length < 8 || !new String(b, 0, 4, StandardCharsets.ISO_8859_1).equals("R3SP")) {
            return "damaged";
        }
        if (n.getInt(4) != VERSION) {
            return "version";
        }
        if (b.length < HEAD || b.length % 4 != 0 || n.getInt(12) != b.length) {
            return "damaged";
        }
        CRC32 sum = new CRC32();
        sum.update(b, HEAD, b.length - HEAD);
        if ((int) sum.getValue() != n.getInt(48) || !entries(b, n)) {
            return "damaged";
        }
        StringBuilder recipe = new StringBuilder();
        for (int i = 32; i < 48; i++) {
            recipe.append(String.format("%02x", b[i]));
        }
        return recipe.toString().equals(RECIPE) ? "" : "version";
    }

    /** Every shader inside, and that the ones are there which the renderer cannot do without. */
    private static boolean entries(byte[] b, ByteBuffer n) {
        int at = HEAD;
        boolean vertex = false, pixel = false, shadow = false, red = false;
        for (long left = n.getInt(8) & 0xFFFFFFFFL; left > 0; left--) {
            if (b.length - at < 20) {
                return false;
            }
            int row = at, name = at + 20, kind = n.getInt(at), code = 0;
            at += 20;
            for (int k = 8; k < 20; k += 4) {   // name, microcode, code
                long size = (n.getInt(row + k) & 0xFFFFFFFFL) + 3 & ~3L;
                if (size > b.length - at) {
                    return false;
                }
                code = at;
                at += (int) size;
            }
            int letters = n.getInt(row + 8), codes = n.getInt(row + 16);
            if (kind < 0 || kind > 2 || letters == 0 || b[name + letters - 1] != 0 || codes != 0 && (codes % 4 != 0 || n.getInt(code) != 0x07230203)) {
                return false;
            }
            vertex |= kind == 0;
            pixel |= kind == 1;
            if (kind == 2 && codes != 0) {
                String s = new String(b, name, letters, StandardCharsets.ISO_8859_1);
                shadow |= s.startsWith("r3_shadow_apply\0");
                red |= s.startsWith("r3_red\0");
            }
        }
        return at == b.length && vertex && pixel && shadow && red;
    }

    /** Takes the file when it is right; otherwise what was there before stays. */
    static void bring(InputStream in, File target) throws IOException {
        ByteArrayOutputStream all = new ByteArrayOutputStream(2 << 20);
        byte[] block = new byte[1 << 16];
        for (int n; (n = in.read(block)) > 0; ) {
            all.write(block, 0, n);
            if (all.size() > MOST) {
                throw new IOException(Words.of("This is not a graphics file."));
            }
        }
        byte[] b = all.toByteArray();
        switch (problem(b)) {
        case "":
            break;
        case "version":
            throw new IOException(Words.of("This graphics file belongs to another version of the app. Make it again with the setup of this version."));
        default:
            throw new IOException(Words.of("This is not a graphics file."));
        }
        File next = new File(target.getPath() + ".new");
        try (FileOutputStream out = new FileOutputStream(next)) {
            out.write(b);
            out.getFD().sync();
        } catch (IOException e) {
            next.delete();
            throw e;
        }
        if (!next.renameTo(target)) {
            next.delete();
            throw new IOException(Words.of("The graphics file cannot be written."));
        }
    }

    static boolean ready(File target) {
        try {
            return target.isFile() && target.length() <= MOST && problem(Files.readAllBytes(target.toPath())).isEmpty();
        } catch (IOException e) {
            return false;
        }
    }
}
