package org.electrum.ui;

import android.app.Activity;
import android.graphics.Rect;
import android.os.Build;
import android.util.Log;
import android.view.View;

import java.util.ArrayList;
import java.util.List;

/**
 * Platurum (BR-556): the areas of the screen kept from Android's system gestures (Back from the side edges with gesture
 * navigation), for the history scrubber's handle at the edge: a drag that starts there goes to the app. Called by
 * Python (QEAppController.setGestureExclusion, electrum/gui/qml/qeapp.py) from Qt's thread; the decor view is changed
 * on Android's UI thread. View.setSystemGestureExclusionRects is of Android 10 (API 29): below it nothing is done.
 */
public final class GestureExclusion {
    private static final String TAG = "platurum:gestures";

    private GestureExclusion() {
    }

    /** The areas kept, replacing the ones set before: x, y, width, height in px of the screen, four ints per area; an
     * empty array keeps none. Any thread; never throws. */
    public static void set(final Activity activity, int[] areas) {
        if (Build.VERSION.SDK_INT < 29 || activity == null)
            return;
        final int[] copy = areas == null ? new int[0] : areas.clone();
        try {
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        View decor = activity.getWindow().getDecorView();
                        int[] at = new int[2];
                        decor.getLocationOnScreen(at);
                        List<Rect> rects = new ArrayList<Rect>();
                        for (int i = 0; i + 3 < copy.length; i += 4) {
                            int left = copy[i] - at[0], top = copy[i + 1] - at[1];
                            rects.add(new Rect(left, top, left + copy[i + 2], top + copy[i + 3]));
                        }
                        decor.setSystemGestureExclusionRects(rects);
                    } catch (Throwable e) {
                        Log.w(TAG, "the gesture exclusion was not set: " + e);
                    }
                }
            });
        } catch (Throwable e) {
            Log.w(TAG, "the gesture exclusion was not posted: " + e);
        }
    }
}
