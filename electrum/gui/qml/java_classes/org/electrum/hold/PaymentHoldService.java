package org.electrum.hold;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.Application;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.drawable.Icon;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;

import org.electrum.launch.CloseExit;
import org.kivy.android.PythonActivity;

/**
 * Platurum (BR-134, track invoice-hold, plan v3 + edits E1-E5; BR-157/BR-159, track hold-on-create, plan v2 + edits
 * E1-E3 of its check; BR-150/BR-166/BR-168, track hold-outgoing, plan v2 + edits of its check v2): keeps the app
 * reachable for its Lightning peer while a payment to it is awaited, or a Lightning payment the user sent is in flight,
 * and the user is in another app.
 *
 * Android freezes a cached app about ten seconds after the user switched to another app, and its Lightning peer
 * drops it about a minute later (measured on the emulator, step 0 of the track): a payment to the request then fails,
 * or hangs until the user comes back; a frozen process cannot complete a payment the user sent either (BR-150). A
 * process with a foreground service is not cached, so it is not frozen.
 *
 * Python (electrum/gui/qml/qepaymenthold.py) starts the hold while the app is in front (Android 12+ does not let an
 * app in the background start a foreground service): a Lightning request just created, a wallet loaded with one, the
 * request page shown, a Lightning payment confirmed by the user (an invoice, a reverse swap), a wallet loaded with a
 * payment in flight, a return to the app. Python decides every end of the hold: the requests' windows ended, paid,
 * expired, deleted, the page closed, the payment settled or its bounds after leaving spent, the user's Close (it
 * dismisses the payments awaited, not a payment in flight), the battery setting «Restricted», the app closing. This
 * class only:
 *  - runs the foreground service with its notification, updates it, and stops it when asked: "Waiting for N payments"
 *    with Android's countdown to the end of the window and a Close action, shown at once; "Sending a payment" alone
 *    with neither — a hold started for a payment alone is left to Android 12+'s deferral of up to 10 s, so a payment
 *    that settles within it shows no notification at all (track hold-outgoing); "Finishing the payment" while the
 *    last paid request settles;
 *  - on the user's Close, flags it for Python (takeClosed) and keeps a backstop: Python ends the hold after its wait
 *    for a payment in flight, so the service is not stopped here while a hold runs (check of plan v1, P1); a post of
 *    Python after the Close (a payment of ours in flight keeps the hold) disarms that backstop, the hard cap stays;
 *  - reads the battery setting «Restricted» for Python (isBackgroundRestricted);
 *  - counts the app's started PythonActivity (as CloseExit counts it, from whose count it starts), so that Python can
 *    read how long the app has been away (awayMillis);
 *  - while the app is away, holds a partial wake lock, and stops itself HARD_CAP_AFTER_LEAVING_S after leaving
 *    whatever Python does (the backstop: the hold always ends).
 *
 * Starts and stops carry a generation: stop() records the generation of its call (stoppedGen), and a start delivered
 * to onStartCommand with a generation not above it stops at once (after startForeground, which Android requires for
 * every startForegroundService). A start made after the stop has a higher generation and runs.
 *
 * Called from Python's threads (jnius): the static methods never throw and return what happened. Service callbacks
 * run on the main thread. Only classes of Android 8+ are used; the type of the foreground service on Android 10+.
 */
public class PaymentHoldService extends Service {
    private static final String TAG = "PaymentHold";
    // 0: transaction notifications, 1: an incoming channel (electrum/gui/qml/qeapp.py)
    public static final int NOTIFICATION_ID = 2;
    private static final String CHANNEL_ID = "payment_hold";
    // the backstop: the service stops itself this long after the app left, whatever Python does. Python's own ends
    // come before it: 600 s away, then one wait of up to 150 s while a payment is in flight or settles, and a request
    // paid during that wait settles at least 30 s more, plus three ticks of 1 s (track hold-outgoing, plan v2 §4 and
    // review round 1: at most 783 s; tests/qml/test_payment_hold.py checks the sum against Python's constants)
    public static final long HARD_CAP_AFTER_LEAVING_S = 800;
    // the backstop of a Close: Python ends a closed hold after at most 150 s of waiting for a payment in flight; a
    // post of Python after the Close (a payment of ours in flight keeps the hold, track hold-outgoing) disarms it
    public static final long CLOSE_BACKSTOP_S = 160;
    private static final String ACTION_CLOSE = "org.electrum.hold.CLOSE";

    private static final String EXTRA_GEN = "gen";

    private static final Object LOCK = new Object();
    // under LOCK
    private static long generation = 0;   // of the last start()
    private static long stoppedGen = 0;   // the highest generation a stop() was called for
    private static long activeGen = 0;    // the generation of a hold requested and not yet stopped, refused or ended
    private static boolean registered = false;  // the activity counting was asked for (it starts on the main thread)
    private static boolean counting = false;    // the activity counting runs: started and awaySince are valid
    private static int started = 0;       // the app's started PythonActivity
    private static long awaySince = 0;    // elapsedRealtime when started fell to 0
    private static volatile boolean appRunning = false;
    // the notification as Python last asked for it (start, update), read by buildNotification: an update that comes
    // before onStartCommand is not lost. curEnd: the end of the window of the payments awaited (ms since the epoch); 0:
    // no countdown, no Close action and no FOREGROUND_SERVICE_IMMEDIATE (after a Close, while Python waits for a
    // payment in flight or settles, and while only a payment the user sent holds: track hold-outgoing). Under LOCK
    private static String curTitle = "Platurum";
    private static String curText = "";
    private static String curChannelName = "Payment requests";
    private static String curCloseLabel = "Close";
    private static long curEnd = 0;
    private static boolean closed = false;  // the user's Close, not yet read by Python
    // set by Python when Qt is about to quit («Close? → Yes» and every other quit of the GUI loop, plan check E7 W2):
    // the close then runs its own way to the end of the process, and the self-kill below stays out of it. That does
    // not promise the close finishes: the service is stopWithTask (E8), so a task removed during the close is left
    // to the system, which stops the service; what it does to the process then was not measured (review round 1, A8)
    private static volatile boolean closing = false;

    private static final Handler mainHandler = new Handler(Looper.getMainLooper());
    // only on the main thread
    private static PaymentHoldService instance = null;

    private int lastStartId = 0;
    private long currentGen = 0;
    private PowerManager.WakeLock wakeLock = null;
    private final Runnable hardCap = () -> {
        Log.i(TAG, "the hold ends: hard cap of " + HARD_CAP_AFTER_LEAVING_S + " s after leaving");
        synchronized (LOCK) {
            if (activeGen == currentGen)
                activeGen = 0;
        }
        stopSelfResult(lastStartId);
    };
    private final Runnable closeBackstop = () -> {
        Log.i(TAG, "the hold ends: " + CLOSE_BACKSTOP_S + " s after the user closed it");
        synchronized (LOCK) {
            if (activeGen == currentGen)
                activeGen = 0;
        }
        stopSelfResult(lastStartId);
    };

    private static final Application.ActivityLifecycleCallbacks COUNTING = new Application.ActivityLifecycleCallbacks() {
        @Override
        public void onActivityStarted(Activity activity) {
            if (!(activity instanceof PythonActivity))
                return;  // counted as CloseExit counts, whose count this one starts from
            synchronized (LOCK) {
                started += 1;
            }
            onAwayChanged();
        }

        @Override
        public void onActivityStopped(Activity activity) {
            if (!(activity instanceof PythonActivity))
                return;
            synchronized (LOCK) {
                started = Math.max(0, started - 1);
                if (started == 0)
                    awaySince = SystemClock.elapsedRealtime();
            }
            onAwayChanged();
        }

        @Override
        public void onActivityCreated(Activity activity, Bundle savedInstanceState) {
        }

        @Override
        public void onActivityResumed(Activity activity) {
        }

        @Override
        public void onActivityPaused(Activity activity) {
        }

        @Override
        public void onActivitySaveInstanceState(Activity activity, Bundle outState) {
        }

        /**
         * Track invoice-hold, edit E7 (+ W1-W3 of its check): the app's activity is finishing (its task was removed from
         * Recents, in front or away). Qt's onDestroy, which runs right after this callback (QtActivityBase.onDestroy
         * calls super.onDestroy() first), then blocks the main thread until Python's program ends, and nothing ends
         * it (measured, DR8 on E6). Without the hold the system kills the process of a removed task (measured on the
         * base: «Killing … remove task»); with it, the system spares the process. So the process ends here, at once,
         * as without the hold. This holds for every finishing destroy of PythonActivity for the rest of the life of a
         * process in which a hold was ever started (the counting is registered at the first hold), also after the hold
         * ended: in front onTaskRemoved has ended the hold before this, and the system's kill was decided while the
         * service existed. The finishing paths of PythonActivity (plan check E7 §3): a removed task (this); «Close? →
         * Yes» never finishes it (moveTaskToBack, then C exit()); Back at the root is consumed by Qt; CloseExit's
         * restarts kill the process themselves before the destroy is delivered; a config change or a system destroy is
         * not finishing; BiometricActivity is another class. Not while Qt is quitting (closing): the close then runs its
         * own way to the end of the process; a task removed during it is left to the system (see `closing`).
         */
        @Override
        public void onActivityDestroyed(Activity activity) {
            if (!(activity instanceof PythonActivity) || !activity.isFinishing() || activity.isChangingConfigurations())
                return;
            if (closing) {
                Log.i(TAG, "the task's activity is finishing while the app closes: the close ends the process");
                return;
            }
            Log.i(TAG, "the task's activity is finishing: the process ends, as without the hold");
            synchronized (LOCK) {
                activeGen = 0;
            }
            PaymentHoldService service = instance;
            if (service != null) {
                try {
                    service.stopForeground(STOP_FOREGROUND_REMOVE);
                } catch (Throwable e) {
                    Log.w(TAG, "could not remove the notification: " + e);
                }
            }
            Process.killProcess(Process.myPid());
        }
    };

    /** Python's PaymentHold of this process exists: a start that reaches a process without it (a start redelivered
     * to a new process) stops at once. */
    public static void setAppRunning(boolean running) {
        appRunning = running;
    }

    /** Qt is about to quit: the close of the app follows (plan check E7, W2). */
    public static void setClosing(boolean value) {
        closing = value;
    }

    /** Starts (or keeps) the hold; to be called while the app is in front. endMs: the end of the window (ms since the
     * epoch) for the countdown, 0 for none. "started <gen>", or "refused: ..." */
    public static String start(Context context, String title, String text, String channelName, long endMs,
                               String closeLabel) {
        long gen;
        try {
            synchronized (LOCK) {
                gen = ++generation;
                activeGen = gen;
                curTitle = title;
                curText = text;
                curChannelName = channelName;
                curCloseLabel = closeLabel;
                curEnd = endMs;
            }
            register(context);
            Intent intent = new Intent(context, PaymentHoldService.class);
            intent.putExtra(EXTRA_GEN, gen);
            context.startForegroundService(intent);
            return "started " + gen;
        } catch (Throwable e) {
            synchronized (LOCK) {
                activeGen = 0;
            }
            return "refused: " + e;
        }
    }

    /** The notification's text and end (ms since the epoch; 0: no countdown, no Close action) change. The notification
     * is posted again on the main thread only if the service still holds then (never after onDestroy removed it). */
    public static void update(String text, long endMs) {
        try {
            synchronized (LOCK) {
                curText = text;
                curEnd = endMs;
            }
            mainHandler.post(() -> {
                PaymentHoldService service = instance;
                boolean holding;
                synchronized (LOCK) {
                    holding = service != null && activeGen != 0;
                }
                if (!holding)
                    return;
                // Python posts after a Close only when the hold goes on (track hold-outgoing: a payment of ours in
                // flight is no reason the user can close): its backstop is disarmed, the hard cap stays
                mainHandler.removeCallbacks(service.closeBackstop);
                try {
                    NotificationManager nm = (NotificationManager) service.getSystemService(Context.NOTIFICATION_SERVICE);
                    nm.notify(NOTIFICATION_ID, service.buildNotification());
                } catch (Throwable e) {
                    Log.w(TAG, "could not update the notification: " + e);
                }
            });
        } catch (Throwable e) {
            Log.w(TAG, "could not update the notification: " + e);
        }
    }

    /** Whether the user closed the hold in its notification since the last call (read once). */
    public static boolean takeClosed() {
        synchronized (LOCK) {
            boolean was = closed;
            closed = false;
            return was;
        }
    }

    /** Whether the app's battery setting is «Restricted» (Android 9+); false when it cannot be read. */
    public static boolean isBackgroundRestricted(Context context) {
        try {
            if (Build.VERSION.SDK_INT < 28)
                return false;
            ActivityManager am = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
            return am != null && am.isBackgroundRestricted();
        } catch (Throwable e) {
            return false;
        }
    }

    /** Ends the hold of every start made before this call. "stopping <gen>", or "failed: ..." */
    public static String stop(final String reason) {
        try {
            final long gen;
            synchronized (LOCK) {
                gen = generation;
                stoppedGen = Math.max(stoppedGen, gen);
                activeGen = 0;
            }
            mainHandler.post(() -> {
                PaymentHoldService service = instance;
                if (service != null && service.currentGen <= gen) {
                    Log.i(TAG, "the hold ends: " + reason);
                    // stopSelfResult first: if a newer start already reached the system, the service goes on and
                    // keeps its notification (plan check v3, H5); onDestroy takes the notification away
                    service.stopSelfResult(service.lastStartId);
                }
            });
            return "stopping " + gen;
        } catch (Throwable e) {
            return "failed: " + e;
        }
    }

    /** Whether a hold was requested and is not yet stopped, refused or ended (by the system, or the hard cap). */
    public static boolean isRunning() {
        synchronized (LOCK) {
            return activeGen != 0;
        }
    }

    /** How long the app has been away, in ms: 0 while its PythonActivity is started, -1 until the counting runs (on
     * the main thread, right after the first start()). */
    public static long awayMillis() {
        synchronized (LOCK) {
            if (!counting)
                return -1;
            if (started > 0)
                return 0;
            return Math.max(1, SystemClock.elapsedRealtime() - awaySince);
        }
    }

    private static void register(Context context) {
        final Application app = (Application) context.getApplicationContext();
        synchronized (LOCK) {
            if (registered)
                return;
            registered = true;
        }
        // start() is called while the request page is shown, so the app's activity was started before we count. The
        // count starts from CloseExit's, kept since the process started (LaunchMotion registers it before any
        // activity), and on the main thread, where the activity callbacks run: no start or stop of an activity comes
        // between that read and our registration (review round 1, A2: an importance read on Python's thread could miss
        // one, and a count stuck one too high never reads «away», so the hard cap never arms; plan check v3, H1)
        mainHandler.post(() -> {
            try {
                app.registerActivityLifecycleCallbacks(COUNTING);
                int shown = CloseExit.startedActivities();
                synchronized (LOCK) {
                    started = shown;
                    awaySince = SystemClock.elapsedRealtime();  // none started: away since now
                    counting = true;
                }
                Log.i(TAG, "counting the activities from now; started: " + shown);
            } catch (Throwable e) {
                Log.w(TAG, "the activities are not counted: " + e);
            }
            onAwayChanged();  // a service started before this follows «away» now
        });
    }

    // on the main thread (lifecycle callbacks)
    private static void onAwayChanged() {
        PaymentHoldService service = instance;
        if (service != null)
            service.applyAway();
    }

    @Override
    public void onCreate() {
        super.onCreate();
        instance = this;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        lastStartId = startId;
        if (intent != null && ACTION_CLOSE.equals(intent.getAction())) {
            // the user's Close: Python ends the hold after its wait for a payment in flight (it reads takeClosed
            // first, on every tick and before every start); the backstop stops the service if Python never does
            boolean holding;
            synchronized (LOCK) {
                closed = true;
                curEnd = 0;
                holding = currentGen != 0 && activeGen != 0;
            }
            Log.i(TAG, "the user closed the hold" + (holding ? "" : " (no hold: the service stops)"));
            if (!holding) {
                stopSelfResult(startId);
            } else {
                try {
                    NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
                    nm.notify(NOTIFICATION_ID, buildNotification());
                } catch (Throwable e) {
                    Log.w(TAG, "could not update the notification: " + e);
                }
                mainHandler.removeCallbacks(closeBackstop);
                mainHandler.postDelayed(closeBackstop, CLOSE_BACKSTOP_S * 1000);
            }
            return START_NOT_STICKY;
        }
        long gen = intent != null ? intent.getLongExtra(EXTRA_GEN, 0) : 0;
        try {
            Notification notification = buildNotification();
            if (Build.VERSION.SDK_INT >= 29)
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
            else
                startForeground(NOTIFICATION_ID, notification);
        } catch (Throwable e) {
            Log.w(TAG, "the hold could not start: " + e);
            synchronized (LOCK) {
                if (activeGen == gen)
                    activeGen = 0;
            }
            stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        boolean stopNow;
        synchronized (LOCK) {
            stopNow = intent == null || !appRunning || gen <= stoppedGen;
        }
        if (stopNow) {
            Log.i(TAG, "a start that was stopped already, or not for this process: the hold ends at once");
            stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        currentGen = gen;
        mainHandler.removeCallbacks(closeBackstop);  // a hold started after a Close (check v2, E1)
        Log.i(TAG, "holding (" + gen + ")");
        applyAway();
        return START_NOT_STICKY;
    }

    // on the main thread: the wake lock and the hard cap follow whether the app is away
    private void applyAway() {
        long away = awayMillis();
        mainHandler.removeCallbacks(hardCap);
        if (away > 0) {
            long rest = Math.max(1000, HARD_CAP_AFTER_LEAVING_S * 1000 - away);
            mainHandler.postDelayed(hardCap, rest);
            try {
                if (wakeLock == null) {
                    PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
                    wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "platurum:paymenthold");
                    wakeLock.setReferenceCounted(false);
                }
                wakeLock.acquire(rest);  // released by itself at the cap, if nothing else releases it
            } catch (Throwable e) {
                Log.w(TAG, "no wake lock: " + e);
            }
        } else {
            releaseWakeLock();
        }
    }

    private void releaseWakeLock() {
        try {
            if (wakeLock != null && wakeLock.isHeld())
                wakeLock.release();
        } catch (Throwable e) {
            Log.w(TAG, "could not release the wake lock: " + e);
        }
    }

    // from the statics Python set last (start, update), never from an intent
    private Notification buildNotification() {
        String title, text, channelName, closeLabel;
        long end;
        synchronized (LOCK) {
            title = curTitle;
            text = curText;
            channelName = curChannelName;
            closeLabel = curCloseLabel;
            end = curEnd;
        }
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel(
                CHANNEL_ID, channelName != null ? channelName : "Payment requests", NotificationManager.IMPORTANCE_LOW));
        int icon = getResources().getIdentifier("platurum_notification_icon", "drawable", getPackageName());
        if (icon == 0)
            icon = getApplicationInfo().icon;
        Notification.Builder builder = new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(icon)
                .setContentTitle(title != null ? title : "Platurum")
                .setContentText(text != null ? text : "")
                .setOngoing(true)
                .setOnlyAlertOnce(true);
        if (end > 0) {
            // with a countdown (a payment to this wallet awaited): shown at once, not after Android 12+'s deferral of
            // up to 10 s (BR-157); without one (a payment of ours alone, track hold-outgoing) the deferral stays, so a
            // payment that settles within it shows no notification at all
            if (Build.VERSION.SDK_INT >= 31)
                builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
            // Android's own countdown to the end of the window, and the user's Close of the whole hold
            builder.setWhen(end).setShowWhen(true).setUsesChronometer(true).setChronometerCountDown(true);
            Intent close = new Intent(this, PaymentHoldService.class).setAction(ACTION_CLOSE);
            PendingIntent closeIntent = PendingIntent.getService(this, 1, close,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            builder.addAction(new Notification.Action.Builder(Icon.createWithResource(this, icon),
                    closeLabel != null ? closeLabel : "Close", closeIntent).build());
        } else {
            builder.setShowWhen(false);
        }
        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        if (launch != null) {
            // brings the app back as the launcher does; never CLEAR_TASK, which would finish the activity (E7 W5)
            launch.removeFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK);
            builder.setContentIntent(PendingIntent.getActivity(this, 0, launch, PendingIntent.FLAG_IMMUTABLE));
        }
        return builder.build();
    }

    /**
     * The user removed the app's task (Recents). The hold ends here, at once, on the main thread (track invoice-hold,
     * edit E6 of the coordinator): Qt's onDestroy, which follows, blocks this thread until Python's program ends,
     * and while the app was in front nothing ends it (Qt 6.10 terminateQt quits only a loop stopped for the
     * background; measured, DR8: the process, the notification and the wake lock stayed). Without the foreground
     * service the system kills the process of the removed task, as without the hold. A payment settling at that
     * moment is cut as a removal of the task cuts it without the hold.
     * Edit E8: the service is declared stopWithTask (contrib/android/p4a_hook.py), so Android stops it itself at the
     * removal and does not call this; kept as an inert defence. (Without stopWithTask Android delivers this as a
     * pending start, and a process ended by E7 before it was delivered got the service restarted, measured DR8c.)
     */
    @Override
    public void onTaskRemoved(Intent rootIntent) {
        Log.i(TAG, "the hold ends: the task was removed");
        synchronized (LOCK) {
            activeGen = 0;
            stoppedGen = Math.max(stoppedGen, generation);
        }
        mainHandler.removeCallbacks(hardCap);
        releaseWakeLock();
        try {
            stopForeground(STOP_FOREGROUND_REMOVE);
        } catch (Throwable e) {
            Log.w(TAG, "could not remove the notification: " + e);
        }
        stopSelf();
    }

    // Android 15+: the system's time limit of a dataSync foreground service
    @Override
    public void onTimeout(int startId, int fgsType) {
        Log.i(TAG, "the hold ends: the system's time limit");
        synchronized (LOCK) {
            if (activeGen == currentGen)
                activeGen = 0;
        }
        stopSelfResult(lastStartId);
    }

    @Override
    public void onDestroy() {
        mainHandler.removeCallbacks(hardCap);
        mainHandler.removeCallbacks(closeBackstop);
        releaseWakeLock();
        try {
            stopForeground(STOP_FOREGROUND_REMOVE);
        } catch (Throwable e) {
            Log.w(TAG, "could not remove the notification: " + e);
        }
        synchronized (LOCK) {
            if (activeGen == currentGen)
                activeGen = 0;
        }
        if (instance == this)
            instance = null;
        Log.i(TAG, "the hold has ended");
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
