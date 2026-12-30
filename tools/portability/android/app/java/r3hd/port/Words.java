package r3hd.port;

import android.content.Context;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;
import org.json.JSONException;
import org.json.JSONObject;

/** The app's texts in the person's language: English is written in the code, assets/tr.json has the Turkish (build_app.py checks that none is missing). */
final class Words {
    private static volatile Map<String, String> table = new HashMap<>();

    private Words() {}

    /** Before the first text, and again after the language was chosen. */
    static void begin(Context c) {
        String chosen = c.getSharedPreferences("settings", Context.MODE_PRIVATE).getString("app_language", "auto");
        String language = chosen.equals("auto") ? c.getResources().getConfiguration().getLocales().get(0).getLanguage() : chosen;
        table = language.equals("tr") ? Turkish.table(c) : new HashMap<>();
    }

    /** Apart, so that the rest also runs on a computer without Android's JSON classes. */
    private static final class Turkish {
        static Map<String, String> table(Context c) {
            Map<String, String> next = new HashMap<>();
            try {
                JSONObject all = new JSONObject(new String(read(c.getAssets().open("tr.json")), StandardCharsets.UTF_8));
                for (Iterator<String> k = all.keys(); k.hasNext(); ) {
                    String english = k.next();
                    next.put(english, all.getString(english));
                }
            } catch (IOException | JSONException e) {
                throw new IllegalStateException("tr.json", e);   // a broken package
            }
            return next;
        }
    }

    /** The text with each %s replaced in order. */
    static String of(String english, Object... parts) {
        String s = table.getOrDefault(english, english);
        int from = 0;
        for (Object part : parts) {
            int at = s.indexOf("%s", from);
            s = s.substring(0, at) + part + s.substring(at + 2);
            from = at + String.valueOf(part).length();
        }
        return s;
    }

    static byte[] read(InputStream from) throws IOException {
        try (InputStream in = from) {
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] b = new byte[8192];
            for (int n; (n = in.read(b)) > 0; ) {
                all.write(b, 0, n);
            }
            return all.toByteArray();
        }
    }
}
