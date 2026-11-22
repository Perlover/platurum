package org.electrum.launch;

import android.app.Activity;
import android.app.Application;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.res.Resources;
import android.database.Cursor;
import android.graphics.drawable.AnimatedVectorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.LayerDrawable;
import android.animation.ValueAnimator;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;

import java.util.Collections;
import java.util.Set;
import java.util.WeakHashMap;

import org.kivy.android.PythonActivity;

/**
 * Platurum (BR-94): sets the mark of Qt's launch splash in motion, so that the launch screen shows the waiting
 * indicator's band travelling along the knot while Python and Qt start.
 *
 * Qt shows its splash as an ImageView of @drawable/splash over its layout (QtActivityDelegate.setUpSplashScreen, in
 * the activity's onCreate) and the app hides it after its first frame (electrum/gui/qml/qeapp.py, LaunchSplash). This
 * class does not change that: at the first onStart of the activity it finds that ImageView by the id of the knot's
 * layer (platurum_launch_mark, contrib/android/p4a_hook.py), gives it a fresh @drawable/splash whose knot layer is the
 * animated mark (@drawable/platurum_launch_mark_anim, contrib/platurum/make_icons.py), starts the animation, and stops
 * it when Qt removes the view. Nothing else touches the view: no hide, no removal, no visibility, alpha or animation.
 *
 * At rest the animated mark is exactly the still mark, so a splash whose animation never starts looks as before. When
 * anything is missing or fails, the view keeps (or gets back) the drawable Qt gave it, and one log line says why.
 * When the system's animations are off, the mark is not set in motion (a started animation would then jump to its
 * last frame, which is not the still mark).
 *
 * A ContentProvider only so that Android creates it at the start of the main process, before any activity (declared
 * by contrib/android/p4a_hook.py, not exported); it serves no data.
 */
public final class LaunchMotion extends ContentProvider implements Application.ActivityLifecycleCallbacks {
    private static final String TAG = "LaunchMotion";
    // the activities already looked at: once per activity, whatever happens (a later onStart finds no splash)
    private final Set<Activity> seen = Collections.newSetFromMap(new WeakHashMap<Activity, Boolean>());

    @Override
    public boolean onCreate() {
        try {
            ((Application) getContext().getApplicationContext()).registerActivityLifecycleCallbacks(this);
        } catch (Throwable e) {
            Log.w(TAG, "launch motion not started: cannot watch the activities: " + e);
        }
        return true;
    }

    @Override
    public void onActivityStarted(Activity activity) {
        if (!(activity instanceof PythonActivity) || !seen.add(activity))
            return;
        try {
            String reason = start(activity);
            if (reason != null)
                Log.w(TAG, "launch motion not started: " + reason);
            else
                Log.i(TAG, "launch motion started");
        } catch (Throwable e) {
            Log.w(TAG, "launch motion not started: " + e);
        }
    }

    /** null when the mark moves; else why not (the view then shows what Qt gave it). */
    private static String start(Activity activity) {
        if (!ValueAnimator.areAnimatorsEnabled())
            return "the system's animations are off";
        Resources res = activity.getResources();
        String pkg = activity.getPackageName();
        int layerId = res.getIdentifier("platurum_launch_mark", "id", pkg);
        int splashId = res.getIdentifier("splash", "drawable", pkg);
        int markId = res.getIdentifier("platurum_launch_mark_anim", "drawable", pkg);
        if (layerId == 0 || splashId == 0 || markId == 0)
            return "a resource is missing";
        View decor = activity.getWindow().peekDecorView();
        final ImageView view = decor == null ? null : findSplash(decor, layerId);
        if (view == null)
            return "the splash view is not found";
        final Drawable original = view.getDrawable();
        Drawable fresh = activity.getDrawable(splashId);
        Drawable mark = activity.getDrawable(markId);
        if (!(fresh instanceof LayerDrawable) || !(mark instanceof AnimatedVectorDrawable))
            return "the splash or the mark is not of the expected kind";
        LayerDrawable splash = (LayerDrawable) fresh.mutate();
        final AnimatedVectorDrawable motion = (AnimatedVectorDrawable) mark;
        if (!splash.setDrawableByLayerId(layerId, motion))
            return "the splash has no layer for the mark";
        View.OnAttachStateChangeListener stopper = new View.OnAttachStateChangeListener() {
            @Override
            public void onViewAttachedToWindow(View v) {
            }

            // runs inside Qt's taking away of the splash: nothing may be thrown from here into Qt's hide, so every
            // call is guarded, the listener goes whatever the stop does, and one line is logged either way
            @Override
            public void onViewDetachedFromWindow(View v) {
                Throwable failure = null;
                try {
                    motion.stop();
                } catch (Throwable e) {
                    failure = e;
                }
                try {
                    v.removeOnAttachStateChangeListener(this);
                } catch (Throwable e) {
                    if (failure == null)
                        failure = e;
                }
                try {
                    if (failure == null)
                        Log.i(TAG, "launch motion stopped");
                    else
                        Log.w(TAG, "launch motion stopped, with an error: " + failure);
                } catch (Throwable e) {
                    // nothing is left to tell
                }
            }
        };
        try {
            view.setImageDrawable(splash);
            view.addOnAttachStateChangeListener(stopper);
            motion.start();
        } catch (Throwable e) {
            // whatever the stop and the removal of the listener do, the view gets back the drawable Qt gave it
            try {
                motion.stop();
            } catch (Throwable ignored) {
            }
            try {
                view.removeOnAttachStateChangeListener(stopper);
            } catch (Throwable ignored) {
            }
            view.setImageDrawable(original);
            return "the animation failed, the still mark is back: " + e;
        }
        return null;
    }

    /** The ImageView under `v` whose drawable is a LayerDrawable with the knot's layer: Qt's launch splash. */
    private static ImageView findSplash(View v, int layerId) {
        if (v instanceof ImageView) {
            Drawable d = ((ImageView) v).getDrawable();
            if (d instanceof LayerDrawable && ((LayerDrawable) d).findDrawableByLayerId(layerId) != null)
                return (ImageView) v;
        }
        if (v instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) v;
            for (int i = 0; i < group.getChildCount(); i++) {
                ImageView found = findSplash(group.getChildAt(i), layerId);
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
    public void onActivityStopped(Activity activity) {
    }

    @Override
    public void onActivitySaveInstanceState(Activity activity, Bundle state) {
    }

    @Override
    public void onActivityDestroyed(Activity activity) {
    }

    // a provider of no data
    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) {
        return null;
    }

    @Override
    public String getType(Uri uri) {
        return null;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] args) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] args) {
        return 0;
    }
}
