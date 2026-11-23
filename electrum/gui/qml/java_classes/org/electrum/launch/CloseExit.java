package org.electrum.launch;

import android.app.Activity;
import android.app.ActivityOptions;
import android.app.Application;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;
import android.view.View;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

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
 * Track exit-anim (BR-103, BR-118, plan v2): the moving mark of ExitMotion is stopped before the stop is counted
 * (onActivityStopped), and by quiet(), Python's last step before the process ends, after which no band starts any
 * more (ended). And once leave() was called (the daemon had stopped: the wallets are saved), a start of the app's
 * activity is a launch into the closing app, served by a fresh process (restartIfEnding). After the activity's stop
 * (it comes back through onStart) this process is only killed: the system restarts the stopped activity from its
 * saved state in a new process, and the user's own start keeps its starting window, the snapshot of our window with
 * the mark (plan v3 D3'). Before the stop (it comes back through onResume alone) the activity has no saved state and
 * would be dropped, so on Android 13+ a new start of the app is asked, with the system's splash showing the icon, then
 * this process is killed; below Android 13 such a start would show plain blue without the mark (measured on Android
 * 14 without the style the method sets), so nothing is done there, as before.
 *
 * Track intent-replay (BR-121, plan v2 D4 and its check E20): a payment link that reaches the closing app is carried
 * into a fresh process. For a stopped activity Android delivers the link (onNewIntent) only after onStart, and a
 * process killed in onStart takes the link with it. So on Android 13+ the start after the stop is only remembered
 * (stoppedStart); IntentInbox hands a link that arrives to restartWithLink, which starts the app afresh with it (and
 * with the links the inbox still holds, the "carried" extra) and kills this process; without a link the kill comes in
 * onActivityPreResumed, in the same restart, before the resume is reported, and the system restores the stopped
 * activity as before. Below Android 13 the start after the stop kills at once, as before, and a link arriving then is
 * lost, as before. Both fresh starts (the launcher's after a resume, a link's) go through startFresh.
 *
 * Called from Python's thread (jnius): the methods are public and static, never throw, and return what happened.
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
    // under LOCK: leave() was called (after the daemon's stop), and the fresh start was asked (at most one)
    private static boolean ending;
    private static boolean restarted;
    // under LOCK, Android 13+: a start of the activity after its stop while ending, waiting for the restart's link
    // (restartWithLink) or its pre-resume (the kill)
    private static boolean stoppedStart;
    // set once, on Python's thread, by quiet() before it posts to the UI thread (plan v2 check, E13): no band of
    // ExitMotion starts after it
    static volatile boolean ended;
    // SplashScreen.SPLASH_SCREEN_STYLE_ICON (Android 13): the system's splash of the fresh start shows the icon
    private static final int SPLASH_STYLE_ICON = 1;

    /** "left" when the task is being moved to the back; "not shown" when no activity of the app is started (the
     * app is not on the screen: nothing to leave); else "failed: ...". */
    public static String leave() {
        try {
            final Activity activity;
            synchronized (LOCK) {
                ending = true;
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

    /** Python's last step before the process ends (plan v2 D2b): no band starts any more (`ended`, written here
     * before the post, E13); on the UI thread a running band stops and the still mark is put, and when a band was
     * stopped on a shown window on Android 10+, the next frame is committed; at most boundMs. "quiet", "bound
     * <boundMs> ms" or "failed: ...". */
    public static String quiet(long boundMs) {
        try {
            ended = true;
            final CountDownLatch done = new CountDownLatch(1);
            new Handler(Looper.getMainLooper()).post(new Runnable() {
                @Override
                public void run() {
                    try {
                        View decor = ExitMotion.quietAll("the app ends");
                        if (decor != null && decor.isShown() && Build.VERSION.SDK_INT >= 29) {
                            decor.getViewTreeObserver().registerFrameCommitCallback(new Runnable() {
                                @Override
                                public void run() {
                                    done.countDown();
                                }
                            });
                            return;
                        }
                    } catch (Throwable e) {
                        Log.w(TAG, "the mark not quiet: " + e);
                    }
                    done.countDown();
                }
            });
            return done.await(boundMs, TimeUnit.MILLISECONDS) ? "quiet" : "bound " + boundMs + " ms";
        } catch (Throwable e) {
            return "failed: " + e;
        }
    }

    /** How many of the app's PythonActivity are started now, as counted since the process started (track invoice-hold,
     * review round 1 A2: the payment hold's own count starts from this one). */
    public static int startedActivities() {
        synchronized (LOCK) {
            return started;
        }
    }

    /** UI thread, a start (stoppedBefore) or a resume of the app's activity: after leave() (the data are saved), once,
     * the launch is served by a fresh process. After the stop: below Android 13 this process is killed at once, the
     * system restarts the stopped activity (plan v3 D3'); on 13+ the start is only remembered, and the kill comes with
     * the restart's link (restartWithLink) or at its pre-resume (intent-replay plan v2 D4 a). Before the stop, on
     * Android 13+: the app's start with the icon in the system's splash (startFresh), then this process is killed; if
     * that start fails, nothing more is done (as before). No teardown runs. */
    private static void restartIfEnding(Activity activity, boolean stoppedBefore) {
        // E17 (check of plan v3): a resume that does nothing below Android 13 must not use up the one restart
        synchronized (LOCK) {
            if (!ending || restarted)
                return;
            if (!stoppedBefore && Build.VERSION.SDK_INT < 33)
                return;
            if (stoppedBefore && Build.VERSION.SDK_INT >= 33) {
                stoppedStart = true;
                return;
            }
            restarted = true;
        }
        if (stoppedBefore) {
            Log.i(TAG, "a launch into the closing app (started): the process ends, the system restarts the app");
            Process.killProcess(Process.myPid());
            return;
        }
        if (Build.VERSION.SDK_INT >= 33) {
            Intent launch = new Intent(activity, activity.getClass());
            launch.setAction(Intent.ACTION_MAIN);
            launch.addCategory(Intent.CATEGORY_LAUNCHER);
            if (startFresh(activity, launch, "a launch into the closing app (resumed): a fresh start"))
                Process.killProcess(Process.myPid());
        }
    }

    /** UI thread, IntentInbox's listener of onNewIntent: while ending, on Android 13+, a link that reached the closing
     * app starts the app afresh with it (startFresh), then this process is killed; at most once (plan v2 D4 b). The
     * restart is taken only once the start was asked (check v1 E7). True when it was; false when nothing was done (not
     * ending, restarted already, below Android 13, or the start failed): the caller then files the link (check v2 E20). */
    static boolean restartWithLink(Activity activity, String data) {
        try {
            synchronized (LOCK) {
                if (!ending || restarted || Build.VERSION.SDK_INT < 33)
                    return false;
            }
            Intent launch = new Intent(Intent.ACTION_VIEW, Uri.parse(data));
            launch.setClass(activity, activity.getClass());
            if (!startFresh(activity, launch, "a link into the closing app: a fresh start with it"))
                return false;
            synchronized (LOCK) {
                restarted = true;
            }
            Process.killProcess(Process.myPid());
            return true;
        } catch (Throwable e) {
            Log.w(TAG, "a link into the closing app, not restarted: " + e);
            return false;
        }
    }

    /** UI thread: asks a start of the app in a new task (NEW_TASK|CLEAR_TASK: the old task and its saved state go)
     * with the links IntentInbox still holds (the "carried" extra; check v1 F18) and, on Android 13+, the icon in the
     * system's splash; no grant flags. True when startActivity returned. */
    private static boolean startFresh(Activity activity, Intent launch, String line) {
        try {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
            String[] carried = IntentInbox.carried();
            if (carried.length > 0)
                launch.putExtra(IntentInbox.CARRIED, carried);
            ActivityOptions options = ActivityOptions.makeBasic();
            if (Build.VERSION.SDK_INT >= 33) {
                options.setSplashScreenStyle(SPLASH_STYLE_ICON);
            }
            Log.i(TAG, line + (carried.length > 0 ? ", carrying " + carried.length + " link(s)" : ""));
            activity.startActivity(launch, options.toBundle());
            return true;
        } catch (Throwable e) {
            Log.w(TAG, "a launch into the closing app, not restarted: " + e);
            return false;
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
            restartIfEnding(activity, true);
        } catch (Throwable e) {
            Log.w(TAG, "activity start not counted: " + e);
        }
    }

    @Override
    public void onActivityStopped(Activity activity) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            // the band stops before the stop is counted: awaitGone cannot return while it runs
            ExitMotion.quietAll("the activity stopped");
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

    /** Dispatched before onResume (Android 10+). On 13+, a start after the stop that brought no link (a link has
     * ended the process in restartWithLink): this process is killed now, before the resume is reported, so the system
     * still holds the activity's saved state and restores it in a new process (plan v2 D4 a). */
    @Override
    public void onActivityPreResumed(Activity activity) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            synchronized (LOCK) {
                if (!stoppedStart || !ending || restarted)
                    return;
                restarted = true;
            }
            Log.i(TAG, "a launch into the closing app (started): the process ends before the resume, the system "
                    + "restarts the app");
            Process.killProcess(Process.myPid());
        } catch (Throwable e) {
            Log.w(TAG, "activity pre-resume not looked at: " + e);
        }
    }

    @Override
    public void onActivityResumed(Activity activity) {
        try {
            if (activity instanceof PythonActivity)
                restartIfEnding(activity, false);
        } catch (Throwable e) {
            Log.w(TAG, "activity resume not looked at: " + e);
        }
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
