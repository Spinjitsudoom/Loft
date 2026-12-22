// Loft Lite's update rules (android-lite/.../UpdateRules.java), checked without Android.
// Run by tests/test_android_rules.py: prints "ok", or throws at the first rule that's broken.
package app.loft;

public final class UpdateRulesTest {
    private static int n;

    private static void check(boolean ok) {
        n++;
        if (!ok) throw new AssertionError("check " + n + " failed");
    }

    public static void main(String[] args) {
        long every = UpdateRules.EVERY;
        check(every == 6L * 60 * 60 * 1000);
        check(UpdateRules.due(every, 0));
        check(!UpdateRules.due(every - 1, 0));
        check(UpdateRules.versionCode("0.2.1") == 201);
        check(UpdateRules.versionCode("1.10.3-test2") == 11003);
        check(UpdateRules.offerable("app.loft.lite", "0.2.1", 201, "app.loft.lite", "0.2.1", 10));
        check(!UpdateRules.offerable("com.other", "0.2.1", 201, "app.loft.lite", "0.2.1", 10));      // not ours
        check(!UpdateRules.offerable("app.loft.lite", "0.2.0", 201, "app.loft.lite", "0.2.1", 10));  // not the release
        check(!UpdateRules.offerable("app.loft.lite", "0.2.1", 10, "app.loft.lite", "0.2.1", 10));   // not newer
        check(!UpdateRules.offerable(null, null, 0, "app.loft.lite", "0.2.1", 10));                  // not an app at all
        check(UpdateRules.shouldTell("0.2.1", null));
        check(!UpdateRules.shouldTell("0.2.1", "0.2.1"));                                             // told once
        check(UpdateRules.shouldTell("0.2.2", "0.2.1"));
        check(UpdateRules.newer("0.2.1", "0.2.1-test1"));
        check(!UpdateRules.newer("0.2.1-test1", "0.2.1"));
        check(!UpdateRules.newer("v0.2.0", "0.2.0"));
        check(UpdateRules.newer("0.1.10", "0.1.9"));
        check(!UpdateRules.newer("nonsense", "0.1.9"));
        System.out.println("ok");
    }
}
