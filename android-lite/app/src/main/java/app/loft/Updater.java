package app.loft;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/**
 * Keeping Loft Lite up to date from Loft's releases on GitHub, without anyone having to remember.
 *
 * Every 6 hours in the background (UpdateJob), and when the app comes to the front if 6 hours have
 * passed (some phones seldom run background jobs), it asks for the newest release. If there's a
 * newer Loft Lite it downloads it (it's small) into the app's own files, checks it against the
 * release's SHA256SUMS.txt, and has Android read it: it's offered only if it's this app, the
 * release's version, and newer than this one (UpdateRules). Then one notification per version says
 * it's ready; tapping it opens Android's own installer, which always asks the person to confirm.
 * When notifications aren't allowed, the app asks Install or Later when it's opened instead.
 * Nothing about the library is sent.
 */
final class Updater {
    private static final String LATEST = "https://api.github.com/repos/Spinjitsudoom/Loft/releases/latest";
    private static final String RELEASES = "https://github.com/Spinjitsudoom/Loft/releases/latest";
    private static final int MAX_JSON = 2_000_000, MAX_APK = 50_000_000;
    private static final String CHANNEL = "updates";
    private static final int NOTIFICATION = 1;
    static final int ASK_TO_NOTIFY = 31;
    private static volatile boolean busy;

    private final Context context;
    private final SharedPreferences prefs;
    private final String current;
    private volatile Activity front;   // the app, while it's on screen: for the Install / Later box

    Updater(Context context) {
        this.context = context.getApplicationContext();
        this.prefs = this.context.getSharedPreferences("loft", Context.MODE_PRIVATE);
        this.current = versionName(this.context);
    }

    static String versionName(Context c) {
        try {
            return c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "?";
        }
    }

    /** The app came to the front (or, with null, left it). */
    void inFront(Activity activity) {
        front = activity;
    }

    /** When the app comes to the front: check if 6 hours have passed, and offer anything waiting. */
    void checkIfDue() {
        tellWaiting();
        if (busy || !UpdateRules.due(System.currentTimeMillis(), prefs.getLong("update_checked", 0))) return;
        new Thread(new Runnable() {
            public void run() {
                checkNow();
            }
        }, "loft-update").start();
    }

    /** Check now, on this thread (the background job's). */
    void checkNow() {
        if (busy) return;
        busy = true;
        prefs.edit().putLong("update_checked", System.currentTimeMillis()).apply();
        try {
            check();
        } catch (Exception ignored) {
            // offline, GitHub busy: next time
        } finally {
            busy = false;
        }
    }

    private void check() throws Exception {
        JSONObject release = new JSONObject(new String(get(LATEST, MAX_JSON), "UTF-8"));
        if (release.optBoolean("draft") || release.optBoolean("prerelease")) return;
        final String version = release.optString("tag_name").replaceFirst("^v", "");
        if (!UpdateRules.newer(version, current)) return;
        String name = "loft-lite-" + version + ".apk", apkUrl = null, sumsUrl = null;
        JSONArray assets = release.optJSONArray("assets");
        for (int i = 0; assets != null && i < assets.length(); i++) {
            JSONObject a = assets.getJSONObject(i);
            if (name.equals(a.optString("name"))) apkUrl = a.optString("browser_download_url");
            if ("SHA256SUMS.txt".equals(a.optString("name"))) sumsUrl = a.optString("browser_download_url");
        }
        if (apkUrl == null || sumsUrl == null || Build.VERSION.SDK_INT < 24) {
            tell(version, null);  // say it's out; the download page has it
            return;
        }
        File dir = new File(context.getCacheDir(), UpdateFiles.FOLDER);
        File file = new File(dir, name);
        if (!(version.equals(prefs.getString("update_ready", null)) && file.isFile())) {
            String expected = null;
            for (String line : new String(get(sumsUrl, MAX_JSON), "UTF-8").split("\n")) {
                String[] parts = line.trim().split("\\s+");
                if (parts.length == 2 && parts[1].replaceFirst("^\\*", "").equals(name)) expected = parts[0].toLowerCase();
            }
            if (expected == null) return;
            byte[] apk = get(apkUrl, MAX_APK);
            if (!expected.equals(sha256(apk))) return;  // damaged or not ours: never offered
            File[] old = dir.listFiles();
            if (old != null) for (File f : old) f.delete();
            dir.mkdirs();
            File part = new File(dir, name + ".part");
            OutputStream out = new FileOutputStream(part);
            try { out.write(apk); } finally { out.close(); }
            if (!offerable(part, version) || !part.renameTo(file)) {
                part.delete();
                return;
            }
            prefs.edit().putString("update_ready", version).apply();
        }
        tell(version, file);
    }

    /** Android reads the downloaded file: it must be this app, the release's version, and newer. */
    private boolean offerable(File apk, String version) {
        PackageManager pm = context.getPackageManager();
        PackageInfo got = pm.getPackageArchiveInfo(apk.getPath(), 0);
        if (got == null) return false;
        try {
            PackageInfo mine = pm.getPackageInfo(context.getPackageName(), 0);
            return UpdateRules.offerable(got.packageName, got.versionName, code(got),
                context.getPackageName(), version, code(mine));
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    @SuppressWarnings("deprecation")
    private static long code(PackageInfo p) {
        return Build.VERSION.SDK_INT >= 28 ? p.getLongVersionCode() : p.versionCode;
    }

    /** An update downloaded while the app was away, not yet told (notifications were off): offer it now. */
    private void tellWaiting() {
        String version = prefs.getString("update_ready", null);
        if (version == null || !UpdateRules.newer(version, current)) return;
        File file = new File(new File(context.getCacheDir(), UpdateFiles.FOLDER), "loft-lite-" + version + ".apk");
        if (file.isFile()) tell(version, file);
    }

    /** Once per version: a notification, or (when notifications aren't allowed) the Install / Later box. */
    private void tell(final String version, final File apk) {
        if (!UpdateRules.shouldTell(version, prefs.getString("update_told", null))) return;
        if (canNotify()) {
            notifyReady(version, apk);
            prefs.edit().putString("update_told", version).apply();
            return;
        }
        final Activity activity = front;
        if (activity == null) return;  // told when the app is next opened
        activity.runOnUiThread(new Runnable() {
            public void run() {
                if (activity.isFinishing()) return;
                if (Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("update_asked_notify", false)) {
                    prefs.edit().putBoolean("update_asked_notify", true).apply();
                    activity.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, ASK_TO_NOTIFY);
                    return;  // answered in permissionAnswered
                }
                prefs.edit().putString("update_told", version).apply();
                ask(activity, version, apk);
            }
        });
    }

    /** The person answered whether Loft may show notifications. */
    void permissionAnswered() {
        tellWaiting();
    }

    private boolean canNotify() {
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        return nm != null && (Build.VERSION.SDK_INT < 24 || nm.areNotificationsEnabled());
    }

    @SuppressWarnings("deprecation")
    private void notifyReady(String version, File apk) {
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        Notification.Builder b;
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(new NotificationChannel(CHANNEL, "Updates", NotificationManager.IMPORTANCE_DEFAULT));
            b = new Notification.Builder(context, CHANNEL);
        } else {
            b = new Notification.Builder(context);
        }
        Intent open = apk != null ? installIntent(apk) : new Intent(Intent.ACTION_VIEW, Uri.parse(RELEASES))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0);
        b.setSmallIcon(android.R.drawable.stat_sys_download_done)
         .setContentTitle(apk != null ? "Loft Lite " + version + " is ready. Tap to install." : "Loft Lite " + version + " is out")
         .setContentText(apk != null ? "Android will ask you to confirm." : "Tap to open the download page.")
         .setContentIntent(PendingIntent.getActivity(context, 0, open, flags))
         .setAutoCancel(true);
        nm.notify(NOTIFICATION, b.build());
    }

    private void ask(final Activity activity, String version, final File apk) {
        AlertDialog.Builder b = new AlertDialog.Builder(activity)
            .setTitle(apk != null ? "Loft " + version + " is ready to install" : "Loft " + version + " is out")
            .setNegativeButton("Later", null);
        if (apk != null) {
            b.setMessage("Android will ask you to confirm. Your downloaded books and settings stay as they are.")
             .setPositiveButton("Install", (d, w) -> start(installIntent(apk)));
        } else {
            b.setMessage("Get it from Loft's download page.")
             .setPositiveButton("Download", (d, w) -> start(new Intent(Intent.ACTION_VIEW, Uri.parse(RELEASES))
                 .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)));
        }
        b.show();
    }

    /** Hands the file to Android's installer (MIUI too, which refuses installs made by apps themselves). */
    private Intent installIntent(File apk) {
        return new Intent(Intent.ACTION_VIEW)
            .setDataAndType(UpdateFiles.uriFor(context, apk), "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
    }

    private void start(Intent intent) {
        try {
            context.startActivity(intent);
        } catch (ActivityNotFoundException e) {
            try {
                context.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(RELEASES)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            } catch (ActivityNotFoundException ignored) { }
        }
    }

    private byte[] get(String address, int limit) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(address).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        c.setRequestProperty("Accept", "application/vnd.github+json");
        c.setRequestProperty("User-Agent", "LoftAndroid/" + current);
        try {
            if (c.getResponseCode() != 200) throw new Exception("HTTP " + c.getResponseCode());
            InputStream in = c.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[65536];
            for (int n; (n = in.read(buf)) > 0; ) {
                out.write(buf, 0, n);
                if (out.size() > limit) throw new Exception("too big");
            }
            return out.toByteArray();
        } finally {
            c.disconnect();
        }
    }

    private static String sha256(byte[] data) throws Exception {
        StringBuilder hex = new StringBuilder();
        for (byte x : MessageDigest.getInstance("SHA-256").digest(data)) hex.append(String.format("%02x", x));
        return hex.toString();
    }
}
