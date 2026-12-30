package r3hd.port;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The conversion of the title's shaders on the phone (G6-P340): the same rules, in the same order, as tools/native_renderer/port_game_shaders.py,
 * which explains them. That file is the original: a change there needs the same change here and gives a new recipe. tools/g6p340_android_setup_regression.py
 * compares the texts of both; and a pack that differs by one byte from the tested one is refused (ShaderMaker). What it writes is made from the
 * game's data, stays in the app's own folder and is deleted afterwards.
 */
final class ShaderPort {
    static final class Entry {
        final int kind, extra;   // 0 vertex, 1 pixel, 2 full-screen pass; extra: skipped by the renderer, or the pixel shader's samplers
        final String name;
        final byte[] ucode;
        final File file;   // the converted text; null: the renderer has its own shader or needs none

        Entry(int kind, String name, byte[] ucode, File file, int extra) {
            this.kind = kind;
            this.name = name;
            this.ucode = ucode;
            this.file = file;
            this.extra = extra;
        }
    }

    /** A shader that the renderer does not take from the title. */
    private static final class Unusual extends Exception {
        Unusual(String why) {
            super(why);
        }
    }

    private static final class Const {
        final String type, name, array;
        final int at;

        Const(String type, String name, String array, int at) {
            this.type = type;
            this.name = name;
            this.array = array;
            this.at = at;
        }
    }

    private static final Set<String> SKIP = new HashSet<>(Arrays.asList("copy.vsh", "mlaa_blend.vsh", "mlaa_edge.vsh"));
    private static final Map<String, Integer> SLOTS = Map.of("POSITION", 0, "NORMAL", 1, "BLENDINDICES", 12, "BLENDWEIGHT", 13, "TANGENT", 14, "BINORMAL", 15);
    private static final int LINES = Pattern.MULTILINE | Pattern.UNIX_LINES;
    private static final Pattern CONSTANT = Pattern.compile("^[ \\t]*(\\w+)\\s+(\\w+)\\s*(\\[\\s*\\d+\\s*\\])?\\s*:\\s*register\\s*\\(\\s*c(\\d+)\\s*\\)\\s*;[^\\n]*\\n", LINES);

    private ShaderPort() {}

    private static String latin(byte[] b) {
        return new String(b, StandardCharsets.ISO_8859_1);
    }

    private static String sub(String pattern, int flags, String text, Function<Matcher, String> with) {
        Matcher m = Pattern.compile(pattern, flags).matcher(text);
        StringBuffer out = new StringBuffer();
        while (m.find()) {
            m.appendReplacement(out, Matcher.quoteReplacement(with.apply(m)));
        }
        return m.appendTail(out).toString();
    }

    private static boolean has(String pattern, String text) {
        return Pattern.compile(pattern).matcher(text).find();
    }

    /** The list of shaders with their microcode. */
    private static List<Object[]> list(File f) throws IOException {
        byte[] b = Files.readAllBytes(f.toPath());
        ByteBuffer n = ByteBuffer.wrap(b);
        List<Object[]> out = new ArrayList<>();
        for (int o = 0x14; o + 4 <= b.length; ) {
            int len = n.getInt(o);
            if (len <= 0 || len > 200) {
                break;
            }
            String name = latin(Arrays.copyOfRange(b, o + 4, o + 4 + len));
            o += 4 + len;
            int size = n.getInt(o + 4);
            o += 8;
            int at = o + n.getInt(o + 4), many = n.getInt(o + 8);
            if (size < 0 || many < 0 || at < o || at + many > o + size || o + size > b.length) {
                throw new IOException("the list of shaders is damaged");
            }
            out.add(new Object[] {name, Arrays.copyOfRange(b, at, at + many)});
            o += size;
        }
        return out;
    }

    private static String ident(String file) {
        int dot = file.lastIndexOf('.');
        return (dot > 0 ? file.substring(0, dot) : file).toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]+", "_").replaceAll("^_+|_+$", "");
    }

    private static int slot(String sem) throws Unusual {
        Matcher m = Pattern.compile("([A-Z]+?)(\\d*)").matcher(sem.toUpperCase(Locale.ROOT));
        if (m.matches()) {
            int index = m.group(2).isEmpty() ? 0 : Integer.parseInt(m.group(2));
            if (m.group(1).equals("COLOR")) {
                return 2 + index;
            }
            if (m.group(1).equals("TEXCOORD")) {
                return 4 + index;
            }
            if (SLOTS.containsKey(m.group(1)) && index == 0) {
                return SLOTS.get(m.group(1));
            }
        }
        throw new Unusual("input semantic " + sem);
    }

    /** "" for four components, otherwise .x, .xy, .xyz. */
    private static String part(String type) throws Unusual {
        Matcher m = Pattern.compile("(?:float|int|uint|half)(\\d?)").matcher(type);
        if (!m.matches()) {
            throw new Unusual("type " + type);
        }
        int n = m.group(1).isEmpty() ? 1 : Integer.parseInt(m.group(1));
        return n == 4 ? "" : "." + "xyzw".substring(0, Math.min(4, n));
    }

    private static List<String[]> fields(String src, String name) throws Unusual {
        Matcher m = Pattern.compile("struct\\s+" + name + "\\s*\\{(.*?)\\}\\s*;", Pattern.DOTALL).matcher(src);
        if (!m.find()) {
            throw new Unusual("no structure " + name);
        }
        List<String[]> out = new ArrayList<>();
        for (Matcher f = Pattern.compile("(\\w+)\\s+(\\w+)\\s*:\\s*(\\w+)\\s*;").matcher(m.group(1)); f.find(); ) {
            out.add(new String[] {f.group(1), f.group(2), f.group(3)});
        }
        return out;
    }

    private static String cut(File path, String entry) throws IOException, Unusual {
        String src = latin(Files.readAllBytes(path.toPath())).replace("\r", "");
        src = Pattern.compile("/\\*.*?\\*/", Pattern.DOTALL).matcher(src).replaceAll("");
        src = src.replaceAll("//[^\\n]*", "");
        Matcher m = Pattern.compile("\\b" + entry + "\\s*\\(").matcher(src);
        if (!m.find()) {
            throw new Unusual("no " + entry);
        }
        int j = src.indexOf('{', m.end());
        if (j < 0) {
            throw new IOException(path.getName() + ": no body");
        }
        for (int depth = 0; j < src.length(); j++) {
            depth += src.charAt(j) == '{' ? 1 : src.charAt(j) == '}' ? -1 : 0;
            if (depth == 0) {
                break;
            }
        }
        return src.substring(0, Math.min(src.length(), j + 1));
    }

    private static String constants(String src, List<Const> out) {
        Matcher m = CONSTANT.matcher(src);
        StringBuffer rest = new StringBuffer();
        while (m.find()) {
            out.add(new Const(m.group(1), m.group(2), m.group(3) == null ? "" : m.group(3), Integer.parseInt(m.group(4))));
            m.appendReplacement(rest, "");
        }
        out.sort((a, b) -> Integer.compare(a.at, b.at));
        return m.appendTail(rest).toString();
    }

    private static void block(List<String> l, String name, String register, List<Const> consts, boolean header) {
        l.add("cbuffer " + name + " : register(" + register + ", space1) {");
        for (Const c : consts) {
            l.add("    " + c.type + " " + c.name + c.array + " : packoffset(c" + c.at + ");");
        }
        if (header) {
            l.add("    R3_HEADER");
        } else if (consts.isEmpty()) {
            l.add("    float4 r3Unused : packoffset(c0);");
        }
        l.add("};");
    }

    private static String body(String src) {
        return src.replaceAll("\\n\\s*\\n+", "\n").trim();
    }

    private static List<String> head(File path, String entry) {
        return new ArrayList<>(Arrays.asList("// Generated by tools/native_renderer/port_game_shaders.py from psm/" + path.getName() + ", do not edit.",
            "// The body of " + entry + " is the title's: private data, never share this file.", "#include \"shaders/r3_common.hlsli\"", ""));
    }

    private static String vertex(File path) throws IOException, Unusual {
        List<Const> consts = new ArrayList<>();
        String src = constants(cut(path, "vsmain"), consts);
        if (has("register\\s*\\(", src)) {
            throw new Unusual("register() outside of the constants");
        }
        List<String[]> in = fields(src, "VS_Input"), out = fields(src, "VS_Output");
        List<String> l = head(path, "vsmain");
        block(l, "R3Draw", "b0", consts, true);
        src = src.replaceAll("\\bmul\\s*\\(\\s*([^,()]+(?:\\([^()]*\\))?)\\s*,\\s*matMVP\\s*\\)", "R3MulMVP($1, matMVP)");
        l.addAll(Arrays.asList("", "#include \"shaders/r3_fetch.hlsli\"", "", body(src), "", "R3V2P R3VSMain(uint r3vid : SV_VertexID) {", "    VS_Input i;"));
        for (String[] f : in) {
            l.add("    i." + f[1] + " = (" + f[0] + ")R3Fetch(r3vid, " + slot(f[2]) + ", float4(0, 0, 0, 1));");
            if (f[2].toUpperCase(Locale.ROOT).startsWith("BLENDINDICES")) {
                l.add("    i." + f[1] + " = clamp(i." + f[1] + ", 0, 31);");
            }
        }
        l.addAll(Arrays.asList("    VS_Output o = vsmain(i);", "    R3V2P r = (R3V2P)0;"));
        for (String[] f : out) {
            String s = f[2].toUpperCase(Locale.ROOT);
            if (s.equals("POSITION") || s.equals("POSITION0")) {
                l.add("    r.pos = o." + f[1] + ";");
            } else if (s.equals("COLOR") || s.equals("COLOR0")) {
                l.add("    r.t5 = o." + f[1] + ";");
            } else if (s.matches("TEXCOORD\\d+")) {
                l.add("    r.t" + Integer.parseInt(s.substring(8)) + part(f[0]) + " = o." + f[1] + ";");
            } else {
                throw new Unusual("output " + f[2]);
            }
        }
        l.addAll(Arrays.asList("    return r;", "}", ""));
        return String.join("\n", l);
    }

    private static String pixel(File path, int[] mask) throws IOException, Unusual {
        String src = cut(path, "psmain");
        Matcher m = Pattern.compile("float4\\s+psmain\\s*\\(\\s*(\\w+)\\s+(\\w+)\\s*\\)\\s*:\\s*COLOR0?\\b").matcher(src);
        if (!m.find()) {
            throw new Unusual("unusual signature of psmain");
        }
        String type = m.group(1);
        List<Const> consts = new ArrayList<>();
        src = constants(src, consts);
        List<Object[]> samplers = new ArrayList<>();
        src = sub("^[ \\t]*sampler2D\\s+(\\w+)\\s*:\\s*register\\s*\\(\\s*s(\\d+)\\s*\\)\\s*;[^\\n]*\\n", LINES, src, x -> {
            int reg = Integer.parseInt(x.group(2));
            samplers.add(new Object[] {x.group(1), reg});
            return "Texture2D<float4> " + x.group(1) + "_r3t : register(t" + reg + ");\nSamplerState " + x.group(1) + "_r3s : register(s" + (reg + 4) + ");\n";
        });
        if (has("\\bsampler\\w*\\b(?!\\w*_r3)", src.replace("SamplerState", ""))) {
            throw new Unusual("other sampler type");
        }
        int bits = 0;
        for (Object[] s : samplers) {
            if ((int) s[1] > 3) {
                throw new Unusual("sampler > s3");
            }
            bits |= 1 << (int) s[1];
            src = src.replaceAll("\\btex2D\\s*\\(\\s*" + s[0] + "\\s*,", "R3Tex(r3Misc.w, " + s[1] + ", " + s[0] + "_r3t, " + s[0] + "_r3s,");
        }
        if (has("\\btex2D\\w*\\s*\\(|\\btexCUBE", src)) {
            throw new Unusual("unsupported sampling");
        }
        if (has("register\\s*\\(\\s*[cb]", src)) {
            throw new Unusual("register() outside of the constants");
        }
        src = Pattern.compile("^(float\\d?\\s+\\w+\\s*=)", LINES).matcher(src).replaceAll("static const $1");
        List<String[]> in = fields(src, type);
        List<String> l = head(path, "psmain");
        block(l, "R3Draw", "b0", new ArrayList<>(), true);
        block(l, "R3PixelConsts", "b1", consts, false);
        l.addAll(Arrays.asList("", body(src), "", "float4 R3PSMain(R3V2P r) : SV_Target {", "    " + type + " i = (" + type + ")0;"));
        for (String[] f : in) {
            String s = f[2].toUpperCase(Locale.ROOT);
            if (s.equals("POSITION") || s.equals("POSITION0")) {
                l.add("    i." + f[1] + " = r.pos;");
            } else if (s.matches("TEXCOORD\\d+")) {
                l.add("    i." + f[1] + " = r.t" + Integer.parseInt(s.substring(8)) + part(f[0]) + ";");
            } else {
                throw new Unusual("pixel shader input " + f[2]);
            }
        }
        l.addAll(Arrays.asList("    float4 c = psmain(i);", "    clip(c.a - r3Misc.x);  // alpha test", "    return c;", "}", ""));
        mask[0] = bits;
        return String.join("\n", l);
    }

    // FIXES of the original: {shader, old, new}
    private static final String[][] FIXES = {
        {"r3vs_1t_d_lighting", "float4x4 matUV : packoffset(c10);", "float4 matUV[4] : packoffset(c10);"},
        {"r3vs_1t_d_lighting", "output.uv.xy = input.uv;", "output.uv.xy = input.uv + ((uint(r3Misc.y) & 4u) ? matUV[0].xy : float2(0, 0));"},
        {"r3ps_tvt_tvt", "\tfloat3 uv : TEXCOORD0;", "\tfloat3 uv : TEXCOORD0;\n\tfloat2 r3Uv2 : TEXCOORD1;"},
        {"r3ps_tvt_tvt", "srcTexture1_r3t, srcTexture1_r3s, input.uv)", "srcTexture1_r3t, srcTexture1_r3s, (uint(r3Misc.y) & 8u) ? input.r3Uv2 : input.uv.xy)"},
        {"r3ps_tvt_tvt", "    i.uv = r.t0.xyz;", "    i.uv = r.t0.xyz;\n    i.r3Uv2 = r.t1.xy;"},
        {"r3ps_c_noov_soft", "R3Tex(r3Misc.w, 1, depthTex_r3t, depthTex_r3s, newUV)", "R3SceneDepth(depthTex_r3t)"},
        {"r3ps_c_noov_soft", "dot(depthColor.arg, float3( 65536.0/16777215.0, 256.0/16777215.0, 1.0/16777215.0) * 255.f)", "depthColor.r"},
        {"r3ps_c_noov_soft", "    i.uv = r.t0.xyz;", "    r3Pixel = r.pos.xy;\n    i.uv = r.t0.xyz;"},
        {"r3vs_2t_2d", "    r.pos = o.pos;", "    r.pos = o.pos;\n    if (r3Misc.z > 0.0) r.pos.y = r.pos.y * r3Misc.z + r3Misc.y;"},
    };

    private static String corrected(String symbol, String text) throws IOException {
        for (String[] f : FIXES) {
            if (f[0].equals(symbol)) {
                int at = text.indexOf(f[1]);
                if (at < 0 || text.indexOf(f[1], at + 1) >= 0) {
                    throw new IOException("correction " + symbol);
                }
                text = text.replace(f[1], f[2]);
            }
        }
        return text;
    }

    private static final String MADE = "// Generated by tools/native_renderer/port_game_shaders.py from psm/%s, do not edit.\n"
        + "// The body of psmain is the title's: private data, never share this file.\n";
    private static final String SHADOW_HEAD = MADE + "Texture2D<float> r3SceneDepth : register(t0);\n"
        + "Texture2D<float> r3ShadowMap : register(t1);\n"
        + "Texture2D<float4> r3Noise : register(t2);\n"
        + "cbuffer R3ShadowView : register(b0, space1) {\n"
        + "    float4 r3View;       // xy = top left corner of the picture in the scene target, zw = 1 / size\n"
        + "    float4 r3NoiseSize;  // xy = size of the noise texture (0 = none)\n"
        + "};\n"
        + "static float r3Depth;  // depth of this pixel\n"
        + "float4 R3One() { return float4(1, 1, 1, 1); }  // the result is multiplied with the scene by blending\n"
        + "float4 R3NoStencil() { return float4(0, 0, 0, 0); }  // characters are left out by the stencil test instead\n"
        + "float4 R3ShadowTap(float2 uv) { return r3ShadowMap.Load(int3(int2(saturate(uv) * 1023.0f + 0.5f), 0)).xxxx; }\n"
        + "float4 R3NoiseTap(float2 uv) {\n"
        + "    if (r3NoiseSize.x <= 0) return float4(0.5f, 1.0f, 0, 0);\n"
        + "    return r3Noise.Load(int3(int2(uv * r3NoiseSize.xy) % int2(r3NoiseSize.xy), 0)) + 1e-5f;  // never exactly gray: normalize(0)\n"
        + "}\n";
    private static final String SHADOW_MAIN = "\nfloat4 PSMain(float4 pos : SV_Position) : SV_Target {\n"
        + "    float2 uv = (pos.xy - r3View.xy) * r3View.zw;  // 0..1 inside the picture\n"
        + "    r3Depth = r3SceneDepth.Load(int3(pos.xy, 0));\n"
        + "    if (any(uv < 0) || any(uv > 1) || r3Depth >= 1.0f) discard;  // outside, or sky\n"
        + "    float4 color;\n"
        + "    float depth;\n"
        + "    psmain(uv, float2(uv.x * 2 - 1, 1 - uv.y * 2), color, depth);\n"
        + "    if (all(color.rgb == 1.0f)) discard;  // no shadow: leave the picture alone instead of multiplying it by 1\n"
        + "    return color;\n"
        + "}\n";
    private static final String RED_HEAD = MADE + "Texture2D<float4> r3Scene : register(t0);\nstatic int3 r3At;\n";
    private static final String RED_MAIN = "\nfloat4 PSMain(float4 pos : SV_Position) : SV_Target {\n    r3At = int3(pos.xy, 0);\n    return psmain(float2(0, 0));\n}\n";

    private static String pass(File path, String head, String main, String block, String register, String... rules) throws IOException, Unusual {
        List<Const> consts = new ArrayList<>();
        String text = constants(cut(path, "psmain"), consts);
        for (int i = 0; i < rules.length; i += 2) {
            if (!has(rules[i], text)) {
                throw new Unusual("no match for " + rules[i]);
            }
            text = text.replaceAll(rules[i], rules[i + 1]);
        }
        text = Pattern.compile("^[ \\t]*sampler2D[^;]*;[^\\n]*\\n", LINES).matcher(text).replaceAll("");
        List<String> l = new ArrayList<>();
        block(l, block, register, consts, false);
        return head.replace("%s", path.getName()) + String.join("\n", l) + "\n\n" + body(text) + "\n" + main;
    }

    private static File find(File psm, String name) {
        File[] all = psm.listFiles((d, n) -> n.equalsIgnoreCase(name));
        return all == null || all.length == 0 ? null : all[0];
    }

    private static File write(File out, String folder, String name, String text) throws IOException {
        File f = new File(new File(out, folder), name + ".hlsl");
        f.getParentFile().mkdirs();
        Files.write(f.toPath(), text.getBytes(StandardCharsets.ISO_8859_1));
        return f;
    }

    /** All shaders of the title in the order of the pack. */
    static List<Entry> convert(File psm, File out) throws IOException {
        List<Entry> result = new ArrayList<>();
        Set<String> used = new HashSet<>();
        for (int kind = 0; kind < 2; kind++) {
            String letters = kind == 0 ? "vs" : "ps";
            for (Object[] row : list(new File(psm, kind == 0 ? "vertexShaderCache_xenon.bin" : "pixelShaderCache_xenon.bin"))) {
                String name = (String) row[0], base = letters + "_" + ident(name);
                while (!used.add(base)) {
                    base += "_";
                }
                File path = find(psm, name), file = null;
                boolean skip = kind == 0 && SKIP.contains(name.toLowerCase(Locale.ROOT));
                int[] mask = {0};
                if (path != null && !skip) {
                    try {
                        String symbol = "r3" + base, text = kind == 0 ? vertex(path) : pixel(path, mask);
                        file = write(out, "game_" + letters, symbol, corrected(symbol, text));
                    } catch (Unusual e) {
                        file = null;   // as in the original: the renderer then draws it with a shader of its own, or never needs it
                    }
                }
                result.add(new Entry(kind, name, (byte[]) row[1], file, kind == 0 ? skip ? 1 : 0 : mask[0]));
            }
        }
        try {
            File shadow = find(psm, "shadowmap.psh"), red = find(psm, "redcorrection.psh");
            if (shadow == null || red == null) {
                throw new IOException("shadowmap.psh or redcorrection.psh is missing");
            }
            result.add(new Entry(2, "r3_shadow_apply", new byte[0], write(out, "passes", "r3_shadow_apply", pass(shadow, SHADOW_HEAD, SHADOW_MAIN, "R3PixelConsts", "b1",
                "tex2D\\s*\\(\\s*SceneMap\\s*,[^)]*\\)", "R3One()", "tex2D\\s*\\(\\s*DepthMap\\s*,[^)]*\\)", "R3NoStencil()",
                "oDepth\\s*=\\s*dot\\s*\\(\\s*depthColor[^;]*;", "oDepth = r3Depth;", "tex2D\\s*\\(\\s*ShadowMap\\s*,", "R3ShadowTap(",
                "tex2D\\s*\\(\\s*NoiseMap\\s*,", "R3NoiseTap(")), 0));
            result.add(new Entry(2, "r3_red", new byte[0], write(out, "passes", "r3_red",
                pass(red, RED_HEAD, RED_MAIN, "R3Red", "b0", "tex2D\\s*\\(\\s*srcTexture\\s*,[^)]*\\)", "r3Scene.Load(r3At)")), 0));
        } catch (Unusual e) {
            throw new IOException(e.getMessage());
        }
        return result;
    }
}
