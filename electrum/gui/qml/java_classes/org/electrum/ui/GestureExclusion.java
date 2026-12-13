package org.electrum.ui;

import android.app.Activity;
import android.graphics.Rect;
import android.os.Build;
import android.util.Log;
import android.view.View;

import java.util.ArrayList;
import java.util.List;

/**
 * Platurum (BR-556): the areas of the window kept from Android's system gestures (Back from the side edges with gesture
 * navigation), for the history scrubber's handle at the edge: a drag that starts there goes to the app. Called by
 * Python (QEAppController.setGestureExclusion, electrum/gui/qml/qeapp.py) from Qt's thread; the view is changed on
 * Android's UI thread. View.setSystemGestureExclusionRects is of Android 10 (API 29): below it nothing is done.
 * BR-561: the areas are set on the content view (android.R.id.content), in its own px: Qt's window is drawn there from
 * its top left corner, so Qt's scene coordinates (times the ratio) are that view's. Not on the decor view in screen px:
 * measured on Android 14 (API 34), the content view lies below the status bar while Qt reports its window at the
 * screen's origin, and the areas came out the status bar's height above the handle (the emulator, track
 * scrubber-gesture). The content view holds wherever Qt's window sits at the top left corner of its layout.
 */
public final class GestureExclusion {
    private static final String TAG = "platurum:gestures";

    private GestureExclusion() {
    }

    /** The areas kept, replacing the ones set before: x, y, width, height in px of the window's content view (Qt's
     * window), four ints per area; an empty array keeps none. Any thread; never throws. */
    public static void set(final Activity activity, int[] areas) {
        if (Build.VERSION.SDK_INT < 29 || activity == null)
            return;
        final int[] copy = areas == null ? new int[0] : areas.clone();
        try {
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        View content = activity.findViewById(android.R.id.content);
                        if (content == null) {
                            Log.w(TAG, "the gesture exclusion was not set: no content view");
                            return;
                        }
                        List<Rect> rects = new ArrayList<Rect>();
                        for (int i = 0; i + 3 < copy.length; i += 4)
                            rects.add(new Rect(copy[i], copy[i + 1], copy[i] + copy[i + 2], copy[i + 1] + copy[i + 3]));
                        content.setSystemGestureExclusionRects(rects);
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
