package org.electrum.launch;

import android.app.Activity;
import android.app.Application;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;

import org.kivy.android.PythonActivity;

/**
 * Platurum (BR-106, BR-110): the app's window leaves the screen before the process ends.
 *
 * When the app closes ("Close Platurum?" -> Yes, and every other quit of Qt), Python stops the daemon (the wallets
 * are saved) and then ends the process. A process that dies while its window is on the screen makes the system show
 * black frames before the launcher. So Python, once the daemon has stopped, calls leave(): the app's task moves to
 * the back, the system animates the window away to the launcher (as Back on the root of any app does since Android
 * 12), and awaitGone() waits until the activity has stopped; only then does Python end the process, unseen.
 *
 * Called from Python's thread (jnius): both methods are public and static, never throw, and return what happened.
 * The counts are written on the UI thread (activity callbacks) and read on Python's thread, under one lock. Only
 * classes every Android since 8 has are used. Registered by LaunchMotion (a ContentProvider, made before any
 * activity).
 */
public final class CloseExit implements Application.ActivityLifecycleCallbacks {
    private static final String TAG = "CloseExit";
    private static final Object LOCK = new Object();
    // under LOCK: the started PythonActivity (null when none), how many are started, how many stops so far, and the
    // stops counted when leave() moved the task back (-1: no leave)
    private static Activity shown;
    private static int started;
    private static long stops;
    private static long stopsAtLeave = -1;

    /** "left" when the task is being moved to the back; "not shown" when no activity of the app is started (the
     * app is not on the screen: nothing to leave); else "failed: ...". */
    public static String leave() {
        try {
            final Activity activity;
            synchronized (LOCK) {
                if (started <= 0 || shown == null)
                    return "not shown";
                activity = shown;
                stopsAtLeave = stops;  // before the move: a stop that comes at once is still counted
            }
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        activity.moveTaskToBack(true);
                    } catch (Throwable e) {
                        Log.w(TAG, "the window could not leave the screen: " + e);
                    }
                }
            });
            return "left";
        } catch (Throwable e) {
            return "failed: " + e;
        }
    }

    /** After leave() returned "left": waits until the activity has stopped once since then, at most boundMs.
     * "stopped after <n> ms", "bound <boundMs> ms", "no leave", or "failed: ...". */
    public static String awaitGone(long boundMs) {
        try {
            long begin = SystemClock.uptimeMillis();
            long deadline = begin + boundMs;
            synchronized (LOCK) {
                if (stopsAtLeave < 0)
                    return "no leave";
                while (stops <= stopsAtLeave) {
                    long rest = deadline - SystemClock.uptimeMillis();
                    if (rest <= 0)
                        return "bound " + boundMs + " ms";
                    LOCK.wait(rest);
                }
            }
            return "stopped after " + (SystemClock.uptimeMillis() - begin) + " ms";
        } catch (Throwable e) {
            return "failed: " + e;
        }
    }

    @Override
    public void onActivityStarted(Activity activity) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            synchronized (LOCK) {
                started++;
                shown = activity;
            }
        } catch (Throwable e) {
            Log.w(TAG, "activity start not counted: " + e);
        }
    }

    @Override
    public void onActivityStopped(Activity activity) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            synchronized (LOCK) {
                if (started > 0)
                    started--;
                if (started == 0)
                    shown = null;
                stops++;
                LOCK.notifyAll();
            }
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
