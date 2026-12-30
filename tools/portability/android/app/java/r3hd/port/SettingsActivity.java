package r3hd.port;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** One row for each setting. They count from the next start of the game. */
public final class SettingsActivity extends Activity {
    private Settings settings;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        show(0);
    }

    private void show(int scrolled) {
        Words.begin(this);
        settings = new Settings(this);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        page.setPadding(pad, pad, pad, pad);
        page.setFitsSystemWindows(true);
        TextView head = new TextView(this);
        head.setText(Words.of("Settings"));
        head.setTextSize(24);
        page.addView(head);
        line(page, Words.of("They count from the next start of the game."), pad / 2);
        ScrollView all = new ScrollView(this);
        String group = "";
        for (Settings.Item item : settings.items) {
            if (!item.group.equals(group)) {
                group = item.group;
                line(page, group, pad).setTypeface(null, android.graphics.Typeface.BOLD);
            }
            Button b = new Button(this);
            b.setAllCaps(false);
            b.setGravity(android.view.Gravity.START | android.view.Gravity.CENTER_VERTICAL);
            b.setText(item.label + ":  " + item.labels.get(settings.index(item)));
            b.setOnClickListener(v -> new AlertDialog.Builder(this).setCustomTitle(explain(item, pad))
                .setSingleChoiceItems(item.labels.toArray(new String[0]), settings.index(item), (dialog, which) -> {
                    settings.choose(item, which);
                    dialog.dismiss();
                    if (item.key.equals("app_language")) {
                        show(all.getScrollY());
                        return;
                    }
                    b.setText(item.label + ":  " + item.labels.get(which));
                }).show());
            page.addView(b);
        }
        Button reset = new Button(this);
        reset.setAllCaps(false);
        reset.setText(Words.of("Set everything back"));
        reset.setOnClickListener(v -> {
            settings.reset();
            getSharedPreferences("touch", MODE_PRIVATE).edit().clear().commit();
            show(0);
        });
        page.addView(reset);
        all.addView(page);
        setContentView(all);
        all.post(() -> all.scrollTo(0, scrolled));
    }

    private TextView line(LinearLayout page, String s, int above) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(16);
        t.setPadding(0, above, 0, above / 3);
        page.addView(t);
        return t;
    }

    /** The setting's name with its explanation, above the choices. */
    private LinearLayout explain(Settings.Item item, int pad) {
        LinearLayout both = new LinearLayout(this);
        both.setOrientation(LinearLayout.VERTICAL);
        both.setPadding(pad, pad * 2 / 3, pad, 0);
        line(both, item.label, 0).setTextSize(20);
        if (!item.help.isEmpty()) {
            line(both, item.help, pad / 3).setTextSize(14);
        }
        return both;
    }
}
