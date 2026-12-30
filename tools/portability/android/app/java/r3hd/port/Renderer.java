package r3hd.port;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Which renderer a start really used, in the game's own words (G6-P342). The app only knows what was asked for; the game decides, and may take
 * the compatible renderer. The lines are those of tools/native_renderer/src/app_bridge.cpp and renderer.cpp.
 */
final class Renderer {
    static final String NATIVE = "native", FAILED = "failed", COMPATIBLE = "compatible", UNKNOWN = "unknown";
    static final String OWN = "settings.txt", ASIDE = "settings_of_test_version.txt";
    private static final Pattern LINE = Pattern.compile("R3PLUME (renderer=(\\w+)|fallback=xenos reason=\"([^\"]*)\"|init_failed reason=\"([^\"]*)\"|render_check_failed reason=\"([^\"]*)\")");

    final String used, reason;

    private Renderer(String used, String reason) {
        this.used = used;
        this.reason = reason;
    }

    static Renderer of(String log) {
        String used = UNKNOWN, reason = "";
        for (Matcher m = LINE.matcher(log); m.find(); ) {
            if (m.group(2) != null) {
                used = m.group(2).equals("plume") ? NATIVE : COMPATIBLE;
            } else if (m.group(3) != null) {
                reason = m.group(3);
            } else {
                used = FAILED;
                reason = m.group(4) != null ? m.group(4) : m.group(5);
            }
        }
        return new Renderer(used, reason);
    }

    /** All of these lines stand near the beginning. */
    static Renderer last(File log) {
        byte[] b = new byte[1 << 20];
        int n = 0;
        try (InputStream in = new FileInputStream(log)) {
            for (int k; n < b.length && (k = in.read(b, n, b.length - n)) > 0; n += k) { }
        } catch (IOException e) {
            return new Renderer(UNKNOWN, "");
        }
        return of(new String(b, 0, n, StandardCharsets.UTF_8));
    }

    /** For the person: why it was not the native one. */
    String why() {
        switch (reason) {
        case "shader_pack_missing":
            return Words.of("there is no graphics file");
        case "shader_pack_damaged":
            return Words.of("the graphics file is damaged");
        case "shader_pack_version":
        case "shader_pack_recipe":
            return Words.of("the graphics file is of another version");
        default:
            return reason.startsWith("previous_failure") ? Words.of("the native renderer failed at an earlier start") : reason;
        }
    }

    String says() {
        switch (used) {
        case NATIVE:
            return Words.of("The last start used the native renderer.");
        case FAILED:
            return Words.of("At the last start the native renderer failed: %s", why());
        case COMPATIBLE:
            return reason.isEmpty() ? Words.of("The last start used the compatible renderer.") : Words.of("The last start used the compatible renderer instead of the native one: %s", why());
        default:
            return "";
        }
    }

    /** What the app alone decides: the choice on its settings page, and the graphics file that it has checked itself. */
    static boolean ours(String line) {
        return line.matches("(?i)(R3HD_RENDERER|R3HD_NATIVE_SHADERS|--r3hd_renderer)\\s*(=.*)?");
    }

    /**
     * The test rounds before 2.0.0 had their own settings.txt, which named a graphics file beside it. It stayed behind on updates and led the game to
     * that old file, whatever the app had made since. No instruction for people ever named R3HD_NATIVE_SHADERS on a phone.
     */
    static boolean ofTestVersion(File folder) {
        try {
            File own = new File(folder, OWN);
            return own.isFile() && own.length() < 1 << 20
                && Pattern.compile("(?m)^\\s*R3HD_NATIVE_SHADERS\\s*=.*/files/" + Pattern.quote(ShaderPack.NAME) + "\\s*$").matcher(new String(Files.readAllBytes(own.toPath()), StandardCharsets.UTF_8)).find();
        } catch (IOException e) {
            return false;
        }
    }

    /** Under another name it has no effect; nothing is deleted. False: it is still there. */
    static boolean aside(File folder, String name) {
        File to = new File(folder, name);
        for (int n = 2; to.exists(); n++) {
            to = new File(folder, name.replace(".txt", "_" + n + ".txt"));
        }
        return new File(folder, OWN).renameTo(to);
    }
}
