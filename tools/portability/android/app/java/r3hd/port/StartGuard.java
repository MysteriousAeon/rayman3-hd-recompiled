package r3hd.port;

/**
 * Basic graphics after two starts in a row that failed (D-510; D-545, as on the Switch): no picture, or a picture and then an end within three
 * minutes while the app was in front. Going away or closing the app is no failure. A small text goes from start to start:
 * failures, whether the last start was a basic one, the time of the last failure, and which graphics settings they belong to.
 */
final class StartGuard {
    static final String ASKED = "Vulkan instance API version", PICTURE = "M15 present guest_output";   // lines of the runtime's log
    private static final int ENOUGH = 2;
    private static final long DAY = 24L * 3600 * 1000;

    final boolean basic;
    final String next;

    static final long PLAYED = 180_000;

    /** picture: what the last start's log says. front: it was in front to the end. played: it ran for three minutes. */
    static boolean good(boolean picture, boolean front, boolean played) {
        return picture && (played || !front);
    }

    /** before: the text of the last start, or null. asked: what the last start's log says. settings: a word for the graphics settings. */
    StartGuard(String before, boolean asked, boolean good, String settings, long now) {
        int failures = 0;
        boolean wasBasic = false;
        long last = 0;
        String[] p = before == null ? new String[0] : before.split(" ", 4);
        if (p.length == 4 && p[3].equals(settings)) {
            try {
                failures = Integer.parseInt(p[0]);
                wasBasic = p[1].equals("1");
                last = Long.parseLong(p[2]);
            } catch (NumberFormatException e) {
                failures = 0;
            }
            if (!wasBasic) {   // a basic start says nothing about the person's own settings
                if (good) {
                    failures = 0;
                } else if (asked) {
                    failures++;
                    last = now;
                }
            }
            if (now - last > DAY || last > now) {   // an updated system may do better
                failures = 0;
            }
        }
        basic = failures >= ENOUGH;
        next = failures + " " + (basic ? 1 : 0) + " " + last + " " + settings;
    }
}
