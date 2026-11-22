package org.electrum.launch;

import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.app.Activity;
import android.graphics.drawable.AnimatedVectorDrawable;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.View;
import android.view.ViewTreeObserver;
import android.window.SplashScreen;
import android.window.SplashScreenView;

/**
 * Platurum (BR-104): on Android 12+ the band of the launch splash starts when the app's window is really shown, not
 * under the system's starting window. Started in onStart (LaunchMotion), the band ran hidden under the starting window,
 * and when the system took that window away the amber was already elsewhere on the knot: a jump ("it blinks").
 *
 * So LaunchMotion puts the mark into Qt's splash at rest (it then looks exactly like the starting window's icon) and
 * hands it here; this class takes the system's splash over (SplashScreen.setOnExitAnimationListener, set before the
 * first frame), fades it out and removes it, and only then starts the band. If no hand-over comes (a starting window
 * that is not a splash), the band starts a while after the first draw anyway.
 *
 * The system's splash covers the app until it is removed, so every way through here removes it: at the end of the
 * fade, at its cancel, in every catch, and once more after a bound; the listener is cleared at the first hand-over.
 * The band starts at most once, and never after Qt took its splash away (stop()). Loaded only on Android 12+: its
 * interface is of Android 12, so LaunchMotion holds it as a LaunchMotion.Hand and names this class only where it
 * makes one.
 */
final class StartHandOver implements SplashScreen.OnExitAnimationListener, LaunchMotion.Hand {
    private static final String TAG = "LaunchMotion";
    // the fade of the system's splash; the band starts when it is removed
    static final long FADE_MS = 200;
    // the second removal of the system's splash, should the end of the fade never come
    static final long REMOVE_BOUND_MS = 700;
    // no hand-over this long after the first draw: the band starts without it (measured on the emulator, API 34: the
    // hand-over came 194 to 259 ms after the first draw, plan v2 D5')
    static final long START_BOUND_MS = 600;

    private final Activity activity;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private AnimatedVectorDrawable motion;
    private boolean started;
    private boolean stoppedByQt;
    private boolean drawn;
    private long drawnAt;
    private final Runnable fallback = new Runnable() {
        @Override
        public void run() {
            startOnce("launch motion started without the system's splash");
        }
    };

    StartHandOver(Activity activity) {
        this.activity = activity;
    }

    /** In onActivityCreated, before the first frame: the system hands its splash to this object. */
    @Override
    public void listen() {
        activity.getSplashScreen().setOnExitAnimationListener(this);
    }

    /** The band is in Qt's splash, at rest: it starts at the hand-over, or START_BOUND_MS after the first draw. */
    @Override
    public void ready(AnimatedVectorDrawable mark, final View decor) {
        motion = mark;
        decor.getViewTreeObserver().addOnPreDrawListener(new ViewTreeObserver.OnPreDrawListener() {
            @Override
            public boolean onPreDraw() {
                final ViewTreeObserver.OnPreDrawListener self = this;
                try {
                    if (!drawn) {
                        drawn = true;
                        drawnAt = SystemClock.uptimeMillis();
                        handler.postDelayed(fallback, START_BOUND_MS);
                        // a listener may not be removed while the tree dispatches to it: later
                        decor.post(new Runnable() {
                            @Override
                            public void run() {
                                try {
                                    decor.getViewTreeObserver().removeOnPreDrawListener(self);
                                } catch (Throwable e) {
                                    Log.w(TAG, "launch first draw not unwatched: " + e);
                                }
                            }
                        });
                    }
                } catch (Throwable e) {
                    Log.w(TAG, "launch first draw not watched: " + e);
                }
                return true;
            }
        });
    }

    /** Qt took its splash away (LaunchMotion's detach listener): the band must not start any more. */
    @Override
    public void stop() {
        stoppedByQt = true;
        handler.removeCallbacks(fallback);
    }

    @Override
    public void onSplashScreenExit(final SplashScreenView view) {
        final boolean[] removed = {false};
        final Runnable remove = new Runnable() {
            @Override
            public void run() {
                if (removed[0])
                    return;
                removed[0] = true;
                try {
                    view.remove();
                } catch (Throwable e) {
                    Log.w(TAG, "launch hand-over failed: " + e);
                }
                startOnce("launch motion started");
            }
        };
        try {
            // the hand-over came: the band waits for the removal, not for the bound
            handler.removeCallbacks(fallback);
            Log.i(TAG, "launch hand-over, " + (drawn ? (SystemClock.uptimeMillis() - drawnAt) + " ms after the first draw"
                                                     : "before the first draw (or no first draw watched)"));
            activity.getSplashScreen().clearOnExitAnimationListener();
        } catch (Throwable e) {
            Log.w(TAG, "launch hand-over not cleared: " + e);
        }
        try {
            handler.postDelayed(remove, REMOVE_BOUND_MS);
            view.animate().alpha(0f).setDuration(FADE_MS).setListener(new AnimatorListenerAdapter() {
                @Override
                public void onAnimationEnd(Animator animation) {
                    remove.run();
                }

                @Override
                public void onAnimationCancel(Animator animation) {
                    remove.run();
                }
            });
        } catch (Throwable e) {
            Log.w(TAG, "launch hand-over without the fade: " + e);
            remove.run();
        }
    }

    private void startOnce(String line) {
        try {
            handler.removeCallbacks(fallback);
            if (motion == null || started || stoppedByQt)
                return;
            started = true;
            motion.start();
            Log.i(TAG, line);
        } catch (Throwable e) {
            Log.w(TAG, "launch motion not started: " + e);
        }
    }
}
