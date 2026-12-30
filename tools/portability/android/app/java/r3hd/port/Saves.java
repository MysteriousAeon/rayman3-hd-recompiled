package r3hd.port;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.attribute.FileTime;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import java.util.zip.ZipOutputStream;

/** Saved games as a ZIP, with the folder names of the PC version, so the files can travel in both directions. */
final class Saves {
    // <profile>/5841123F/00000001/<slot>/<slot>, its .header file and the achievements; nothing else is written or read
    private static final Pattern PATH = Pattern.compile(
        "(?:^|/)((?:[0-9A-Fa-f]{16}/5841123F/(?:00000001/[^/]{1,42}/[^/]{1,42}|Headers/00000001/[^/]{1,42}\\.header))|achievements/5841123F\\.toml)$");
    private static final long LARGEST = 4 << 20;

    private Saves() {}

    static File folder(File home) {
        return new File(home, "user");
    }

    /** The path inside the folder of saves that a ZIP entry stands for, or null. */
    static String inside(String name) {
        Matcher m = PATH.matcher(name.replace('\\', '/'));
        return m.find() && !m.group(1).contains("..") ? m.group(1) : null;
    }

    private static String path(File folder, File f) {
        return f.getPath().substring(folder.getPath().length() + 1).replace(File.separatorChar, '/');
    }

    private static boolean slot(String path) {
        return path.contains("/00000001/") && !path.endsWith(".header");
    }

    static List<File> list(File at) {
        List<File> out = new ArrayList<>();
        File[] files = at.listFiles();
        if (files != null) {
            for (File f : files) {
                if (f.isDirectory()) {
                    out.addAll(list(f));
                } else {
                    out.add(f);
                }
            }
        }
        return out;
    }

    static int count(File home) {
        int n = 0;
        for (File f : list(folder(home))) {
            n += slot(path(folder(home), f)) ? 1 : 0;
        }
        return n;
    }

    static int write(File home, OutputStream to) throws IOException {
        int n = 0;
        try (ZipOutputStream zip = new ZipOutputStream(to)) {
            for (File f : list(folder(home))) {
                String path = path(folder(home), f);
                if (inside(path) != null) {
                    ZipEntry e = new ZipEntry(path);
                    e.setLastModifiedTime(FileTime.fromMillis(f.lastModified()));   // the date the game shows beside the save
                    zip.putNextEntry(e);
                    try (InputStream in = new FileInputStream(f)) {
                        copy(in, zip, LARGEST);
                    }
                    zip.closeEntry();
                    n++;
                }
            }
        }
        return n;
    }

    /** Reads everything before anything changes; the saves that were there stay in a folder of their own. */
    static int read(File home, InputStream from) throws IOException {
        File fresh = new File(home, "user.new"), old = folder(home);
        remove(fresh);
        int slots = 0;
        try (ZipInputStream zip = new ZipInputStream(from)) {
            for (ZipEntry e; (e = zip.getNextEntry()) != null; ) {
                String path = e.isDirectory() ? null : inside(e.getName());
                if (path == null) {
                    continue;
                }
                File out = new File(fresh, path);
                if (!out.getParentFile().isDirectory() && !out.getParentFile().mkdirs()) {
                    throw new IOException(Words.of("A folder cannot be made."));
                }
                try (OutputStream o = new FileOutputStream(out)) {
                    copy(zip, o, LARGEST);
                }
                if (e.getTime() > 0) {
                    out.setLastModified(e.getTime());
                }
                slots += slot(path) ? 1 : 0;
            }
        }
        if (slots == 0) {
            remove(fresh);
            throw new IOException(Words.of("The file holds no saved games of Rayman 3 HD."));
        }
        for (File f : list(fresh)) {   // a slot needs both of its files
            String path = path(fresh, f);
            if (slot(path)
                    && !new File(fresh, path.substring(0, path.indexOf("/00000001/")) + "/Headers/00000001/" + f.getName() + ".header").isFile()) {
                remove(fresh);
                throw new IOException(Words.of("The saved game %s is not complete.", f.getName()));
            }
        }
        String name = "saves-before-" + new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(new Date());
        File kept = new File(home, name);
        for (int n = 2; kept.exists(); n++) {
            kept = new File(home, name + "-" + n);
        }
        if (old.isDirectory() && !old.renameTo(kept)) {
            throw new IOException(Words.of("The present saves cannot be set aside."));
        }
        if (!fresh.renameTo(old)) {
            kept.renameTo(old);
            throw new IOException(Words.of("The new saves cannot be put in their place."));
        }
        return slots;
    }

    private static void copy(InputStream in, OutputStream out, long most) throws IOException {
        byte[] b = new byte[1 << 16];
        long n = 0;
        for (int k; (k = in.read(b)) > 0; out.write(b, 0, k)) {
            if ((n += k) > most) {
                throw new IOException(Words.of("A file is far larger than a saved game."));
            }
        }
    }

    static void remove(File f) {
        File[] files = f.listFiles();
        if (files != null) {
            for (File x : files) {
                remove(x);
            }
        }
        f.delete();
    }
}
