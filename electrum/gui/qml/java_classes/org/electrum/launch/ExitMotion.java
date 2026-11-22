package org.electrum.launch;

import android.app.Activity;
import android.app.Application;
import android.content.res.ColorStateList;
import android.content.res.Resources;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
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
 * Platurum (BR-103): when the app closes, the still mark of the window's background is not shown.
 *
 * When the app is closed (Back on the wizard's first page, or Yes in "Close Platurum?"), Qt hides its window and
 * removes its surface, and until the process ends the activity's window background shows: @drawable/splash, the brand
 * blue with the still mark — for a quarter of a second, or for seconds while the app stops. The mark cannot move
 * there: anything still drawing when the process ends races its teardown and can crash it (plan v3 of track
 * exit-motion: an animation on the RenderThread hit Qt's eglTerminate, one drawn by the CPU hit exit()'s destroyed
 * mutexes). So the mark goes: in the very frame drawn without Qt's surface, the window background becomes the plain
 * brand blue, read from the first layer of @drawable/splash. Nothing animates, nothing draws after that frame.
 *
 * Watched per activity with a pre-draw listener of the window: armed once Qt's launch splash is gone and Qt's surface
 * (QtSurface / QtTextureView) is shown while the activity is started; it fires at the first pre-draw where that surface
 * is not shown or detached while armed and started. Going to the background is not a close: the activity is stopped
 * before Qt takes its surface away (onStop), which disarms the watch. Should Qt show a surface again after the swap, the
 * original background is put back. Anything missing or failing leaves today's background and logs one line.
 */
final class ExitMotion implements Application.ActivityLifecycleCallbacks {
    private static final String TAG = "ExitMotion";
    private final Map<Activity, Watch> watches = new WeakHashMap<Activity, Watch>();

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
        private Drawable blue;
        private Drawable original;

        Watch(Activity activity, View decor) {
            this.activity = activity;
            this.decor = decor;
        }

        @Override
        public boolean onPreDraw() {
            try {
                check();
            } catch (Throwable e) {
                fail("exit mark not hidden: " + e);
            }
            return true;
        }

        private void check() {
            if (failed)
                return;
            if (hidden) {
                View again = findQtSurface(decor);
                if (again != null && again.isShown()) {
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
                if (blue == null)
                    blue = plainBlue();
                if (blue == null) {
                    fail("exit mark not hidden: no brand blue in the splash");
                    return;
                }
                surface = qt;
                armed = true;
                return;
            }
            if (!surface.isAttachedToWindow() || !surface.isShown()) {
                original = decor.getBackground();
                activity.getWindow().setBackgroundDrawable(blue);
                hidden = true;
                armed = false;
                Log.i(TAG, "exit mark hidden");
            }
        }

        private boolean launchSplashShown() {
            if (layerId == -1)
                layerId = activity.getResources().getIdentifier("platurum_launch_mark", "id", activity.getPackageName());
            return layerId != 0 && LaunchMotion.findSplash(decor, layerId) != null;
        }

        /** The brand blue of @drawable/splash (its first layer, a solid shape), as an opaque colour; null if not so. */
        private Drawable plainBlue() {
            Resources res = activity.getResources();
            int splashId = res.getIdentifier("splash", "drawable", activity.getPackageName());
            if (splashId == 0)
                return null;
            Drawable splash = activity.getDrawable(splashId);
            if (!(splash instanceof LayerDrawable) || ((LayerDrawable) splash).getNumberOfLayers() < 1)
                return null;
            Drawable ground = ((LayerDrawable) splash).getDrawable(0);
            if (!(ground instanceof GradientDrawable))
                return null;
            ColorStateList colour = ((GradientDrawable) ground).getColor();
            if (colour == null)
                return null;
            return new ColorDrawable(colour.getDefaultColor());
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
