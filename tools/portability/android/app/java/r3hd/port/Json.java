package r3hd.port;

import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Reads JSON to maps, lists, strings, numbers (Double) and booleans. Android's own classes do not run in the tests on a computer. */
final class Json {
    private final String s;
    private int i;

    private Json(String s) {
        this.s = s;
    }

    static Object read(String text) throws IOException {
        Json j = new Json(text);
        try {
            Object o = j.value(0);
            j.space();
            if (j.i != text.length()) {
                throw new IOException("JSON: more text at " + j.i);
            }
            return o;
        } catch (IndexOutOfBoundsException | NumberFormatException e) {
            throw new IOException("JSON: not complete at " + j.i);
        }
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> map(Object o) throws IOException {
        if (o instanceof Map) {
            return (Map<String, Object>) o;
        }
        throw new IOException("JSON: no object");
    }

    static String quote(String text) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : text.toCharArray()) {
            b.append(c == '"' || c == '\\' ? "\\" + c : c < 32 ? String.format("\\u%04x", (int) c) : String.valueOf(c));
        }
        return b.append('"').toString();
    }

    private void space() {
        while (i < s.length() && " \t\r\n".indexOf(s.charAt(i)) >= 0) {
            i++;
        }
    }

    private void expect(char c) throws IOException {
        space();
        if (s.charAt(i++) != c) {
            throw new IOException("JSON: no " + c + " at " + (i - 1));
        }
    }

    private Object value(int depth) throws IOException {
        space();
        char c = s.charAt(i);
        if (depth > 32) {
            throw new IOException("JSON: too deep");
        }
        if (c == '{') {
            Map<String, Object> m = new LinkedHashMap<>();
            i++;
            for (space(); s.charAt(i) != '}'; ) {
                if (!m.isEmpty()) {
                    expect(',');
                }
                space();
                String k = string();
                expect(':');
                m.put(k, value(depth + 1));
                space();
            }
            i++;
            return m;
        }
        if (c == '[') {
            List<Object> l = new ArrayList<>();
            i++;
            for (space(); s.charAt(i) != ']'; ) {
                if (!l.isEmpty()) {
                    expect(',');
                }
                l.add(value(depth + 1));
                space();
            }
            i++;
            return l;
        }
        if (c == '"') {
            return string();
        }
        int from = i;
        while (i < s.length() && ",]} \t\r\n".indexOf(s.charAt(i)) < 0) {
            i++;
        }
        String w = s.substring(from, i);
        return w.equals("true") ? Boolean.TRUE : w.equals("false") ? Boolean.FALSE : w.equals("null") ? null : (Object) Double.valueOf(w);
    }

    private String string() throws IOException {
        expect('"');
        StringBuilder b = new StringBuilder();
        for (char c; (c = s.charAt(i++)) != '"'; ) {
            if (c != '\\') {
                b.append(c);
                continue;
            }
            c = s.charAt(i++);
            if (c == 'u') {
                b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                i += 4;
            } else {
                int at = "nrtbf".indexOf(c);
                b.append(at < 0 ? c : "\n\r\t\b\f".charAt(at));
            }
        }
        return b.toString();
    }
}
