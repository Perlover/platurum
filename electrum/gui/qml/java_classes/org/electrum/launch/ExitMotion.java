package org.electrum.launch;

import android.app.Activity;
import android.animation.ValueAnimator;
import android.app.Application;
import android.content.res.Resources;
import android.graphics.drawable.AnimatedVectorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.LayerDrawable;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewTreeObserver;

import java.util.Map;
import java.util.WeakHashMap;

import org.kivy.android.PythonActivity;

/**
 * Platurum (BR-103): when the app closes, the mark on the window moves as it does at the launch.
 *
 * When the app is closed (Back on the wizard's first page, or Yes in "Close Platurum?"), Qt hides its window and
 * removes its surface, and until the window leaves the screen the activity's window background shows. The owner
 * asked for the moving mark there (22.11): so in the very frame drawn without Qt's surface, the window background
 * becomes a fresh @drawable/splash (the drawable the activity's theme gives the window, contrib/android/p4a_hook.py)
 * whose layer of the mark is the launch's band (@drawable/platurum_launch_mark_anim, as LaunchMotion puts it into
 * Qt's splash), started at once. It runs while the system moves the window away (CloseExit).
 *
 * Anything still drawing when the process ends races its teardown and can crash it (plan v3 of track exit-motion: an
 * animation on the RenderThread hit Qt's eglTerminate, one drawn by the CPU hit exit()'s destroyed mutexes). So the
 * band is stopped, and the still mark put, before the process ends (track exit-anim, plan v2 D2): when the activity
 * stops (onActivityStopped here, and CloseExit before it counts the stop that Python waits for), and by Python's
 * last step (CloseExit.quiet), after which no band starts any more (CloseExit.ended). With the system's animations
 * off, after the end, or when the band cannot be made, the still mark is put instead, as before.
 *
 * Watched per activity with a pre-draw listener of the window: armed once Qt's launch splash is gone and Qt's surface
 * (QtSurface / QtTextureView) is shown while the activity is started; it fires at the first pre-draw where that surface
 * is not shown or detached while armed and started. Going to the background is not a close: the activity is stopped
 * before Qt takes its surface away (onStop), which disarms the watch. Should Qt show a surface again after the swap, the
 * original background is put back (the band stopped first). Anything missing or failing leaves today's background
 * and logs one line.
 */
final class ExitMotion implements Application.ActivityLifecycleCallbacks {
    private static final String TAG = "ExitMotion";
    // static: CloseExit reaches them (quietAll); touched on the UI thread only
    private static final Map<Activity, Watch> watches = new WeakHashMap<Activity, Watch>();

    /** UI thread: stops every running band and puts the still mark (Watch.quiet); the decor of a window whose band
     * was stopped, or null. Never throws. */
    static View quietAll(String why) {
        View quieted = null;
        try {
            for (Watch watch : watches.values()) {
                try {
                    View decor = watch.quiet(why);
                    if (decor != null)
                        quieted = decor;
                } catch (Throwable e) {
                    Log.w(TAG, "exit mark not quiet: " + e);
                }
            }
        } catch (Throwable e) {
            Log.w(TAG, "exit mark not quiet: " + e);
        }
        return quieted;
    }

    @Override
    public void onActivityStarted(Activity activity) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            Watch watch = watches.get(activity);
            if (watch == null) {
                View decor = activity.getWindow().peekDecorView();
                if (decor == null)
                    return;
                watch = new Watch(activity, decor);
                decor.getViewTreeObserver().addOnPreDrawListener(watch);
                watches.put(activity, watch);
            }
            watch.started = true;
        } catch (Throwable e) {
            Log.w(TAG, "exit mark not watched: " + e);
        }
    }

    @Override
    public void onActivityStopped(Activity activity) {
        try {
            Watch watch = watches.get(activity);
            if (watch != null) {
                watch.quiet("the activity stopped");
                watch.started = false;
                watch.armed = false;
            }
        } catch (Throwable e) {
            Log.w(TAG, "exit mark not disarmed: " + e);
        }
    }

    private static final class Watch implements ViewTreeObserver.OnPreDrawListener {
        private final Activity activity;
        private final View decor;
        boolean started;
        boolean armed;
        private boolean hidden;
        private boolean failed;
        private int layerId = -1;
        private View surface;
        private Drawable still;
        private Drawable original;
        // the running band of the moving mark, or null
        private AnimatedVectorDrawable band;

        Watch(Activity activity, View decor) {
            this.activity = activity;
            this.decor = decor;
        }

        @Override
        public boolean onPreDraw() {
            try {
                check();
            } catch (Throwable e) {
                fail("exit mark not shown: " + e);
            }
            return true;
        }

        private void check() {
            if (failed)
                return;
            if (hidden) {
                View again = findQtSurface(decor);
                if (again != null && again.isShown()) {
                    stopBand();
                    activity.getWindow().setBackgroundDrawable(original);
                    hidden = false;
                    Log.i(TAG, "exit mark restored: the app drew again");
                }
                return;
            }
            if (!started)
                return;
            if (!armed) {
                View qt = findQtSurface(decor);
                if (qt == null || !qt.isShown() || launchSplashShown())
                    return;
                if (still == null)
                    still = stillMark();
                if (still == null) {
                    fail("exit mark not shown: no still mark in the splash");
                    return;
                }
                surface = qt;
                armed = true;
                return;
            }
            if (!surface.isAttachedToWindow() || !surface.isShown()) {
                original = decor.getBackground();
                Drawable moving = null;
                String why;
                if (CloseExit.ended)
                    why = "the app ends";
                else if (!ValueAnimator.areAnimatorsEnabled())
                    why = "the system's animations are off";
                else {
                    try {
                        moving = movingMark();
                        why = moving == null ? "no band for the mark" : null;
                    } catch (Throwable e) {
                        band = null;
                        why = "the band failed: " + e;
                    }
                }
                if (moving != null) {
                    activity.getWindow().setBackgroundDrawable(moving);
                    band.start();
                    Log.i(TAG, "exit mark moving");
                } else {
                    activity.getWindow().setBackgroundDrawable(still);
                    Log.i(TAG, "exit mark still: " + why);
                }
                hidden = true;
                armed = false;
            }
        }

        /** Stops the running band and puts the still mark; nothing when no band runs (no latch: a Home press stops it
         * and a later close moves again). The decor when a band was stopped, else null. */
        View quiet(String why) {
            if (band == null)
                return null;
            stopBand();
            activity.getWindow().setBackgroundDrawable(still);
            Log.i(TAG, "exit mark quiet: " + why);
            return decor;
        }

        private void stopBand() {
            AnimatedVectorDrawable running = band;
            band = null;
            if (running != null)
                running.stop();
        }

        /** A fresh, mutated @drawable/splash whose layer of the mark is the launch's band (kept in `band`, not yet
         * started); null when a resource is missing or of another kind. */
        private Drawable movingMark() {
            Resources res = activity.getResources();
            String pkg = activity.getPackageName();
            int splashId = res.getIdentifier("splash", "drawable", pkg);
            int layerId = res.getIdentifier("platurum_launch_mark", "id", pkg);
            int markId = res.getIdentifier("platurum_launch_mark_anim", "drawable", pkg);
            if (splashId == 0 || layerId == 0 || markId == 0)
                return null;
            Drawable fresh = activity.getDrawable(splashId);
            Drawable mark = activity.getDrawable(markId);
            if (!(fresh instanceof LayerDrawable) || !(mark instanceof AnimatedVectorDrawable))
                return null;
            LayerDrawable splash = (LayerDrawable) fresh.mutate();
            if (!splash.setDrawableByLayerId(layerId, mark))
                return null;
            band = (AnimatedVectorDrawable) mark;
            return splash;
        }

        private boolean launchSplashShown() {
            if (layerId == -1)
                layerId = activity.getResources().getIdentifier("platurum_launch_mark", "id", activity.getPackageName());
            return layerId != 0 && LaunchMotion.findSplash(decor, layerId) != null;
        }

        /** A fresh @drawable/splash, the brand blue with the still mark; null if it has no layer of the mark. */
        private Drawable stillMark() {
            Resources res = activity.getResources();
            int splashId = res.getIdentifier("splash", "drawable", activity.getPackageName());
            int markId = res.getIdentifier("platurum_launch_mark", "id", activity.getPackageName());
            if (splashId == 0 || markId == 0)
                return null;
            Drawable splash = activity.getDrawable(splashId);
            if (!(splash instanceof LayerDrawable) || ((LayerDrawable) splash).findDrawableByLayerId(markId) == null)
                return null;
            return splash;
        }

        private void fail(String line) {
            failed = true;
            try {
                Log.w(TAG, line);
            } catch (Throwable e) {
                // nothing is left to tell
            }
        }
    }

    /** Qt's window surface under `v` (QtSurface or QtTextureView, package-private classes of Qt), or null. */
    static View findQtSurface(View v) {
        String name = v.getClass().getName();
        if (name.equals("org.qtproject.qt.android.QtSurface") || name.equals("org.qtproject.qt.android.QtTextureView"))
            return v;
        if (v instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) v;
            for (int i = 0; i < group.getChildCount(); i++) {
                View found = findQtSurface(group.getChildAt(i));
                if (found != null)
                    return found;
            }
        }
        return null;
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
