package org.electrum.launch;

import android.app.Activity;
import android.app.Application;
import android.content.Context;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

/**
 * Platurum (BR-141, track away-peers, plans v2-v4): how long the app has been away, for Python's AwayPeers
 * (electrum/gui/qml/qeawaypeers.py), which pauses the Lightning peers once the app has been away a little while.
 *
 * Away = no activity of the app is started, of ANY class: before a Lightning payment the system's biometric prompt runs
 * over our own BiometricActivity while PythonActivity is stopped (measured, plan v1 step 0), and that is not away.
 * Registered by LaunchMotion when the process starts, before any activity, so the count is exact.
 *
 * Not away either: «asleep on top» — the last stop came with the screen off (the app was in front when the screen went
 * off; the process is not cached then, it is not frozen, payments arrive: plan v2 E2). The mark holds only while the
 * screen stays off: once it is on again with no activity of ours started (a lock screen over the app, another app
 * unlocked into), the app is away from that moment (plan v3 D2'', check v2 H1).
 */
public final class AwayClock implements Application.ActivityLifecycleCallbacks {
    private static final String TAG = "platurum:awayclock";
    private static final Object LOCK = new Object();
    private static int started = 0;
    private static int leaves = 0;  // how many times the app has left the screen
    private static boolean everStarted = false;
    private static boolean asleepOnTop = false;
    private static long awaySince = 0;
    private static volatile PowerManager power = null;

    public AwayClock(Context context) {
        try {
            power = (PowerManager) context.getApplicationContext().getSystemService(Context.POWER_SERVICE);
        } catch (Throwable e) {
            Log.w(TAG, "the screen's state will not be known: " + e);
        }
    }

    /** whether the screen is on; true when it cannot be known (then a stop is a leave, as without the mark) */
    private static boolean screenOn() {
        PowerManager pm = power;
        return pm == null || pm.isInteractive();
    }

    /** How long the app has been away, in ms: 0 while an activity of the app is started or the app is asleep on top,
     * -1 before the first start or when anything fails (Python then pauses nothing). Any thread. */
    public static long awayMillis() {
        try {
            synchronized (LOCK) {
                if (!everStarted)
                    return -1;
                if (started > 0)
                    return 0;
                if (asleepOnTop) {
                    if (!screenOn())
                        return 0;
                    asleepOnTop = false;
                    awaySince = SystemClock.elapsedRealtime();
                    Log.i(TAG, "the screen is on with no activity of the app started: away from now");
                }
                return Math.max(1, SystemClock.elapsedRealtime() - awaySince);
            }
        } catch (Throwable e) {
            Log.w(TAG, "away time not known: " + e);
            return -1;
        }
    }

    /** Platurum (BR-778): how many times the app has left the screen in this process (the screen going off included, an
     * activity made anew for a rotation not), for QEBiometrics: whether it did while the biometric prompt was up. Any
     * thread. */
    public static int leaves() {
        synchronized (LOCK) {
            return leaves;
        }
    }

    @Override
    public void onActivityStarted(Activity activity) {
        try {
            synchronized (LOCK) {
                started++;
                everStarted = true;
                asleepOnTop = false;
            }
        } catch (Throwable e) {
            Log.w(TAG, "activity start not counted: " + e);
        }
    }

    @Override
    public void onActivityStopped(Activity activity) {
        try {
            boolean last = false;
            boolean asleep = false;
            synchronized (LOCK) {
                if (started > 0)
                    started--;
                if (started == 0) {
                    last = true;
                    if (!activity.isChangingConfigurations())  // made anew for a rotation: nobody has left
                        leaves++;
                    awaySince = SystemClock.elapsedRealtime();
                    asleepOnTop = !screenOn();
                    asleep = asleepOnTop;
                }
            }
            if (last)
                Log.i(TAG, asleep ? "no activity started, the screen is off: asleep on top" : "no activity started: away");
        } catch (Throwable e) {
            Log.w(TAG, "activity stop not counted: " + e);
        }
    }

    @Override
    public void onActivityCreated(Activity activity, Bundle state) {
    }

    @Override
    public void onActivityResumed(Activity activity) {
    }

    @Override
    public void onActivityPaused(Activity activity) {
    }

    @Override
    public void onActivitySaveInstanceState(Activity activity, Bundle state) {
    }

    @Override
    public void onActivityDestroyed(Activity activity) {
    }
}
