package r3hd.port;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.ShortcutInfo;
import android.content.pm.ShortcutManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Shader;
import android.graphics.drawable.Icon;
import java.io.ByteArrayOutputStream;
import java.io.File;

/**
 * The game's own picture (G6-P342), as on Windows: read on this device from the person's game, never a part of the app. Android takes the icon in the
 * list of apps only from the package, so that one stays the project's; the home screen and the console's menu can have the real one.
 */
final class GameIcon {
    private static final String ID = "play";

    private GameIcon() {}

    /** The picture of the package that Windows' Play icon is made of too; null when it is not there. */
    static Bitmap picture(File game) {
        return BitmapFactory.decodeFile(new File(game, "Thumbnail.png").getPath());
    }

    /** 256 x 256, what the console's homebrew menu shows for a program. */
    static byte[] jpeg(File game) {
        Bitmap b = picture(game);
        if (b == null) {
            return null;
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        return Bitmap.createScaledBitmap(b, 256, 256, true).compress(Bitmap.CompressFormat.JPEG, 95, out) ? out.toByteArray() : null;
    }

    /** Can it be put on the home screen, and is it not there yet? */
    static boolean offered(Activity a) {
        ShortcutManager m = a.getSystemService(ShortcutManager.class);
        return m != null && m.isRequestPinShortcutSupported() && m.getPinnedShortcuts().stream().noneMatch(s -> s.getId().equals(ID))
            && new File(StartActivity.folder(a), "content/Thumbnail.png").isFile();
    }

    /** Android asks the person itself. The launcher cuts its own shape out of the middle two thirds; the border around continues the picture's edge. */
    static void pin(Activity a) {
        Bitmap b = picture(new File(StartActivity.folder(a), "content")), all = Bitmap.createBitmap(432, 432, Bitmap.Config.ARGB_8888);
        if (b == null) {
            return;
        }
        BitmapShader s = new BitmapShader(b, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP);
        Matrix m = new Matrix();
        m.setScale(300f / b.getWidth(), 300f / b.getHeight());
        m.postTranslate(66, 66);
        s.setLocalMatrix(m);
        Paint p = new Paint(Paint.FILTER_BITMAP_FLAG);
        p.setShader(s);
        new Canvas(all).drawPaint(p);
        a.getSystemService(ShortcutManager.class).requestPinShortcut(new ShortcutInfo.Builder(a, ID).setShortLabel("Rayman 3 HD").setLongLabel("Rayman 3 HD Recompiled")
            .setIcon(Icon.createWithAdaptiveBitmap(all)).setIntent(new Intent(Intent.ACTION_MAIN).setClass(a, StartActivity.class)).build(), null);
    }
}
