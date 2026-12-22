package app.loft;

/**
 * The rules for updating Loft Lite, kept apart from Android so they can be tested on their own
 * (tests/test_android_rules.py): how often to look, how versions compare, and which downloaded
 * file may be offered.
 */
final class UpdateRules {
    /** How often to look for a new release: in the background, and when the app comes to the front. */
    static final long EVERY = 6L * 60 * 60 * 1000;

    private UpdateRules() { }

    static boolean due(long now, long lastChecked) {
        return now - lastChecked >= EVERY;
    }

    /** {major, minor, patch, rank}: a test build ("0.2.1-test1") comes before its release. */
    static int[] parse(String v) {
        if (v == null) return null;
        java.util.regex.Matcher m = java.util.regex.Pattern
            .compile("^v?(\\d{1,4})\\.(\\d{1,4})\\.(\\d{1,6})(?:[-.]?(?:test|rc|dev)(\\d{1,4}))?$")
            .matcher(v.trim());
        if (!m.matches()) return null;
        int rank = m.group(4) == null ? Integer.MAX_VALUE : Integer.parseInt(m.group(4));
        return new int[]{Integer.parseInt(m.group(1)), Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3)), rank};
    }

    static boolean newer(String candidate, String than) {
        int[] a = parse(candidate), b = parse(than);
        if (a == null || b == null) return false;
        for (int i = 0; i < 4; i++) if (a[i] != b[i]) return a[i] > b[i];
        return false;
    }

    /** The Android version code for a version name: major*10000 + minor*100 + patch. */
    static int versionCode(String name) {
        int[] v = parse(name);
        return v == null ? 0 : v[0] * 10000 + v[1] * 100 + v[2];
    }

    /** Whether a downloaded file may be offered: it's this app, it's the release, and it's newer. */
    static boolean offerable(String apkPackage, String apkVersionName, long apkVersionCode,
                             String ownPackage, String releaseVersion, long installedVersionCode) {
        return apkPackage != null && apkPackage.equals(ownPackage)
            && apkVersionName != null && apkVersionName.equals(releaseVersion)
            && apkVersionCode > installedVersionCode;
    }

    /** Whether to tell the person about this version: once per version. */
    static boolean shouldTell(String version, String lastTold) {
        return version != null && !version.equals(lastTold);
    }
}
