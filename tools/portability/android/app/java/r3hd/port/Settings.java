package r3hd.port;

import android.content.Context;
import android.content.SharedPreferences;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** The settings of assets/settings.json, which build_app.py makes from the project's own registry, and what the person chose. */
final class Settings {
    static final class Item {
        String key, group, label, help, normal;
        final List<String> values = new ArrayList<>(), labels = new ArrayList<>();
        final List<JSONObject> effects = new ArrayList<>();
    }

    final List<Item> items = new ArrayList<>();
    private final SharedPreferences chosen;

    Settings(Context c) {
        chosen = c.getSharedPreferences("settings", Context.MODE_PRIVATE);
        try {
            JSONArray rows = new JSONArray(new String(Words.read(c.getAssets().open("settings.json")), StandardCharsets.UTF_8));
            for (int i = 0; i < rows.length(); i++) {
                JSONObject row = rows.getJSONObject(i);
                Item item = new Item();
                item.key = row.getString("key");
                item.group = Words.of(row.getString("group"));
                item.label = Words.of(row.getString("label"));
                item.help = row.optString("help").isEmpty() ? "" : Words.of(row.getString("help"));
                item.normal = row.getString("default");
                JSONArray options = row.getJSONArray("options");
                for (int k = 0; k < options.length(); k++) {
                    JSONObject o = options.getJSONObject(k);
                    item.values.add(o.getString("value"));
                    item.labels.add(Words.of(o.getString("label")));
                    item.effects.add(o);
                }
                items.add(item);
            }
        } catch (IOException | JSONException e) {
            throw new IllegalStateException("settings.json", e);   // a broken package; build_app.py checks it
        }
    }

    int index(Item item) {
        int i = item.values.indexOf(chosen.getString(item.key, item.normal));
        return i >= 0 ? i : item.values.indexOf(item.normal);
    }

    String value(String key) {
        for (Item item : items) {
            if (item.key.equals(key)) {
                return item.values.get(index(item));
            }
        }
        return "";
    }

    void choose(Item item, int index) {
        chosen.edit().putString(item.key, item.values.get(index)).commit();   // the game's process reads the file
    }

    void choose(String key, String value) {
        for (Item item : items) {
            if (item.key.equals(key) && item.values.contains(value)) {
                choose(item, item.values.indexOf(value));
            }
        }
    }

    void reset() {
        chosen.edit().clear().commit();
    }

    /** D-510: what replaces the graphics settings after two starts without a picture (basic.json, from the project's registry). */
    void basic(Context c, Map<String, String> environment, List<String> options) {
        try {
            JSONObject all = new JSONObject(new String(Words.read(c.getAssets().open("basic.json")), StandardCharsets.UTF_8));
            JSONObject env = all.getJSONObject("env");
            for (Iterator<String> k = env.keys(); k.hasNext(); ) {
                String name = k.next();
                environment.put(name, env.getString(name));
            }
            JSONArray args = all.getJSONArray("args");
            for (int i = 0; i < args.length(); i++) {
                options.add(args.getString(i));
            }
        } catch (IOException | JSONException e) {
            throw new IllegalStateException("basic.json", e);   // a broken package; build_app.py makes it
        }
    }

    /** Adds what the choices mean for the game: variables and options, later settings after earlier ones. */
    void apply(Map<String, String> environment, List<String> options) {
        for (Item item : items) {
            JSONObject effect = item.effects.get(index(item));
            JSONObject env = effect.optJSONObject("env");
            for (Iterator<String> k = env == null ? java.util.Collections.<String>emptyIterator() : env.keys(); k.hasNext(); ) {
                String name = k.next();
                environment.put(name, env.optString(name));
            }
            JSONArray args = effect.optJSONArray("args");
            for (int i = 0; args != null && i < args.length(); i++) {
                options.add(args.optString(i));
            }
        }
    }
}
