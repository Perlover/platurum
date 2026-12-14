package org.electrum.launch;

import android.app.Activity;
import android.app.Application;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;

import java.util.ArrayList;
import java.util.Locale;

import org.kivy.android.PythonActivity;

/**
 * Platurum (BR-124, BR-121; track intent-replay, plan v2 D1, D2): the payment links delivered to the app, kept until
 * the user has been shown them, so that each delivered link is shown once on every way a process starts or is
 * restored.
 *
 * Android keeps the app's task across a close (CloseExit moves it to the back) and across the death of its process;
 * the activity it restores in a new process, or relaunches from the recents card, still carries the intent the task
 * was first started with. Python used to read that intent at every start, so a wallet first opened by a link showed
 * the old payment request again after every reopen. Here an activity's own intent is a delivery only when it is
 * created without saved state and not from the recents history (FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY: the card
 * relaunches the task's root intent after a reboot, an update or a force stop). Every later link comes by
 * onNewIntent; its listener is registered here, in onActivityCreated, so it hears the links that reach a restored
 * activity long before Python has started.
 *
 * Python takes the links (take: the oldest waiting link goes "in flight") and QML says when the one it holds has
 * been consumed by the payment flow (done: nothing is in flight any more). What is in flight or waiting goes into the
 * activity's saved state and into the "carried" extra of the app's own fresh starts (CloseExit.startFresh), and comes
 * back as waiting in the next process: a link taken but never shown is not lost when the process dies. Only links of
 * the schemes the manifest admits are kept (bitcoin, lightning, lnurlp, lnurlw, keyauth; the scheme in any case, as
 * Python compares it); a link longer than MAX_SAVED_CHARS is kept in memory only, never saved or carried (a parcel too
 * large for the binder would crash the stop).
 *
 * While the app is closing (CloseExit: after the daemon's stop), a link that arrives is handed to
 * CloseExit.restartWithLink without being filed: on Android 13+ the app starts afresh with it and this process
 * ends; only when nothing was started is it filed here (plan check v2, E20).
 *
 * The lists are written on the UI thread (lifecycle callbacks, the listener) and on Python's thread (take, done),
 * under one lock. Every callback catches everything: nothing here may break the activity. Registered by LaunchMotion.
 */
public final class IntentInbox implements Application.ActivityLifecycleCallbacks {
    private static final String TAG = "IntentInbox";
    // the activity's saved state: the links in flight and waiting, in that order
    static final String SAVED = "org.electrum.launch.IntentInbox.waiting";
    // an extra of the app's own fresh start (CloseExit.startFresh): the links it carries into the new task
    static final String CARRIED = "org.electrum.launch.IntentInbox.carried";
    // the schemes of the manifest's VIEW filter, as Python's uriReceived admits them (qeapp.py)
    static final String[] SCHEMES = {"bitcoin", "lightning", "lnurlp", "lnurlw", "keyauth"};
    // at most so many links kept (in flight and waiting); a new one drops the oldest waiting, or, when none waits, is
    // itself not kept (a warning line)
    static final int MAX_LINKS = 16;
    // a link longer than this (chars) is not saved or carried; nor is anything beyond MAX_SAVED_TOTAL in all
    static final int MAX_SAVED_CHARS = 4096;
    static final int MAX_SAVED_TOTAL = 32768;

    private static final Object LOCK = new Object();
    // under LOCK: links not yet taken by Python, oldest first; links taken and not yet consumed by QML; an activity
    // of this process was created (the saved links are read back at the first creation only)
    private static final ArrayList<String> waiting = new ArrayList<String>();
    private static final ArrayList<String> inFlight = new ArrayList<String>();
    private static boolean created;

    /** True for a link of the schemes the app shows (the scheme compared in lower case). */
    static boolean isLink(String data) {
        if (data == null)
            return false;
        int colon = data.indexOf(':');
        if (colon <= 0)
            return false;
        String scheme = data.substring(0, colon).toLowerCase(Locale.ROOT);
        for (String known : SCHEMES) {
            if (known.equals(scheme))
                return true;
        }
        return false;
    }

    /** Files a link as waiting; `how` names the delivery in the log line (the link itself is not logged here). */
    static void offer(String data, String how) {
        if (!isLink(data))
            return;
        int kept;
        boolean dropped = false;
        synchronized (LOCK) {
            if (waiting.size() + inFlight.size() >= MAX_LINKS) {
                if (waiting.isEmpty()) {
                    Log.w(TAG, "a link not kept (" + how + "), " + inFlight.size() + " in flight, none waiting");
                    return;
                }
                waiting.remove(0);
                dropped = true;
            }
            waiting.add(data);
            kept = waiting.size();
        }
        Log.i(TAG, "a link kept (" + how + "), " + kept + " waiting" + (dropped ? "; the oldest waiting dropped" : ""));
    }

    /** Python's thread: the oldest waiting link, now in flight; null when none waits. */
    public static String take() {
        synchronized (LOCK) {
            if (waiting.isEmpty())
                return null;
            String data = waiting.remove(0);
            inFlight.add(data);
            return data;
        }
    }

    /** Python's thread, when QML has consumed the link it holds: nothing is in flight any more. */
    public static void done() {
        synchronized (LOCK) {
            inFlight.clear();
        }
    }

    /** The links to save or carry: in flight, then waiting, each and all within the caps. */
    static ArrayList<String> kept() {
        ArrayList<String> all = new ArrayList<String>();
        synchronized (LOCK) {
            all.addAll(inFlight);
            all.addAll(waiting);
        }
        ArrayList<String> out = new ArrayList<String>();
        int total = 0;
        for (String data : all) {
            if (data.length() > MAX_SAVED_CHARS || total + data.length() > MAX_SAVED_TOTAL) {
                Log.w(TAG, "a link of " + data.length() + " chars is not saved");
                continue;
            }
            out.add(data);
            total += data.length();
        }
        return out;
    }

    /** The carried extra of a fresh start (CloseExit.startFresh). */
    static String[] carried() {
        ArrayList<String> out = kept();
        return out.toArray(new String[out.size()]);
    }

    /** UI thread, the listener of onNewIntent: while the app is closing, the link goes to CloseExit unfiled (E20);
     * filed when nothing was started. */
    static void delivered(Activity activity, Intent intent) {
        try {
            String data = intent == null ? null : intent.getDataString();
            if (!isLink(data))
                return;
            if (CloseExit.restartWithLink(activity, data))
                return;
            offer(data, "new intent");
        } catch (Throwable e) {
            Log.w(TAG, "a new intent not looked at: " + e);
        }
    }

    @Override
    public void onActivityCreated(final Activity activity, Bundle state) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            ((PythonActivity) activity).registerNewIntentListener(new PythonActivity.NewIntentListener() {
                @Override
                public void onNewIntent(Intent intent) {
                    delivered(activity, intent);
                }
            });
            boolean first;
            synchronized (LOCK) {
                first = !created;
                created = true;
            }
            if (state != null) {
                ArrayList<String> saved = first ? state.getStringArrayList(SAVED) : null;
                Log.i(TAG, "created with saved state: its own intent is not a delivery; saved links: "
                        + (saved == null ? 0 : saved.size()));
                if (saved != null) {
                    for (String data : saved)
                        offer(data, "saved");
                }
                return;
            }
            Intent intent = activity.getIntent();
            if (intent == null)
                return;
            if ((intent.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) {
                Log.i(TAG, "created from the recents history: its own intent is not a delivery");
                return;
            }
            String[] carried = intent.getStringArrayExtra(CARRIED);
            if (carried != null) {
                for (String data : carried)
                    offer(data, "carried");
            }
            offer(intent.getDataString(), "created");
        } catch (Throwable e) {
            Log.w(TAG, "activity creation not looked at: " + e);
        }
    }

    @Override
    public void onActivitySaveInstanceState(Activity activity, Bundle state) {
        try {
            if (!(activity instanceof PythonActivity))
                return;
            ArrayList<String> links = kept();
            if (!links.isEmpty())
                state.putStringArrayList(SAVED, links);
        } catch (Throwable e) {
            Log.w(TAG, "links not saved: " + e);
        }
    }

    @Override
    public void onActivityStarted(Activity activity) {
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
    public void onActivityDestroyed(Activity activity) {
    }
}
