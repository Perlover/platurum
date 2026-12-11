package org.electrum.watch;

import android.app.ActivityManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PersistableBundle;
import android.provider.Settings;
import android.util.Log;

import java.io.File;
import java.util.List;

/**
 * Platurum (BR-135): checks the Lightning channels from time to time, also while the app is not running, and
 * broadcasts the penalty if a peer published an old channel state (electrum/channel_watch.py).
 *
 * The app schedules this job while the store of penalties holds a channel. When the OS runs it:
 *  - if the app is not running, the job runs python in a separate process (ChannelWatchService), which opens no
 *    wallet: it reads the store, asks a server, broadcasts; and waits for it to exit;
 *  - if the app is running, suspended in the background, the job only keeps it awake until it says it is done.
 *
 * Unlike org.electrum.gossip.GossipSyncJobService, it runs on any network, without other conditions, and also after
 * the app got updated and was not started since: the job exists only if a version with this check scheduled it, so the
 * python on disk knows it.
 */
public class ChannelWatchJobService extends JobService {
    private static final String TAG = "ChannelWatchJob";
    private static final int JOB_ID = 7615;  // arbitrary, unique within the app (the gossip job is 7614)
    public static final int NOTIFICATION_ID = 3;  // 0, 1 and 2 are taken (qeapp.py, PaymentHoldService)
    // Platurum (BR-391): the reminder to open the app; 4-9 are the saved state's, 100-109 the transactions' (qeapp.py)
    public static final int REMINDER_NOTIFICATION_ID = 10;
    // ... on a channel of its own: the package name + this (the app's other notifications are on the package name)
    private static final String REMINDER_CHANNEL_SUFFIX = ".reminder";

    private static final String EXTRA_INTERVAL_MINUTES = "interval_minutes";
    private static final String EXTRA_FLEX_MILLIS = "flex_millis";
    // Platurum (BR-395, track watch-reminder plan v2 D6): a failed check is retried after 15 min, 30, 60, ... up to
    // the OS's cap of 5 hours. Kept in the job's extras too: a job scheduled by an older version (the OS's default
    // backoff of 30 s) never asks for a retry (retryAllowed, E8) until the app re-schedules it
    private static final String EXTRA_BACKOFF_MILLIS = "backoff_millis";
    private static final long BACKOFF_MILLIS = 15 * 60 * 1000;
    // left by the check in the background while it runs, removed when it ended well (electrum/channel_watch.py
    // RETRY_FILE_NAME, in the root of the user directory: getFilesDir()/data)
    private static final String RETRY_FILE = "data/channel_watch_retry";

    // The OS stops a job after about ten minutes. Python stops by itself before this.
    private static final long MAX_RUN_MILLIS = 5 * 60 * 1000;

    private static final Handler mainHandler = new Handler(Looper.getMainLooper());

    // whether the app (its python side) runs in this process. It tells us when it starts.
    private static volatile boolean appRunning = false;
    // the job that is running, if any. Only used on the main thread.
    private static ChannelWatchJobService runningJob = null;
    private static volatile boolean jobRunningInApp = false;

    private JobParameters params;
    private ServiceConnection connection;  // set while we are bound to ChannelWatchService
    // (in the app, a check still running after MAX_RUN_MILLIS did not end well either: BR-395, plan v2 E7)
    private final Runnable timeout = () -> finish("time is up", connection == null);

    /**
     * Asks the OS to run the job about every intervalMinutes (15 at least), on any network, also after a reboot.
     * A job that is already scheduled the same way is left alone: scheduling it again would restart its interval,
     * at every start of the app. Returns whether the job is scheduled.
     */
    public static boolean schedule(Context context, long intervalMinutes) {
        JobScheduler scheduler = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        long intervalMillis = intervalMinutes * 60 * 1000;
        // the OS runs the job within the last flexMillis of each interval (see GossipSyncJobService)
        long flexMillis = Math.max(intervalMillis / 4, JobInfo.getMinFlexMillis());
        JobInfo pending = scheduler.getPendingJob(JOB_ID);
        if (pending != null) {
            PersistableBundle extras = pending.getExtras();
            if (extras.getLong(EXTRA_INTERVAL_MINUTES, -1) == intervalMinutes
                    && extras.getLong(EXTRA_FLEX_MILLIS, -1) == flexMillis
                    && extras.getLong(EXTRA_BACKOFF_MILLIS, -1) == BACKOFF_MILLIS) {
                return true;
            }
        }
        PersistableBundle extras = new PersistableBundle();
        extras.putLong(EXTRA_INTERVAL_MINUTES, intervalMinutes);
        extras.putLong(EXTRA_FLEX_MILLIS, flexMillis);
        extras.putLong(EXTRA_BACKOFF_MILLIS, BACKOFF_MILLIS);
        JobInfo.Builder builder = new JobInfo.Builder(JOB_ID, new ComponentName(context, ChannelWatchJobService.class))
                .setPeriodic(intervalMillis, flexMillis)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setBackoffCriteria(BACKOFF_MILLIS, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                .setExtras(extras);
        try {
            builder.setPersisted(true);  // needs the permission RECEIVE_BOOT_COMPLETED
            return scheduler.schedule(builder.build()) == JobScheduler.RESULT_SUCCESS;
        } catch (RuntimeException e) {
            Log.w(TAG, "could not schedule the job", e);
            return false;
        }
    }

    public static void cancel(Context context) {
        JobScheduler scheduler = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        scheduler.cancel(JOB_ID);
    }

    public static boolean isScheduled(Context context) {
        JobScheduler scheduler = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        return scheduler.getPendingJob(JOB_ID) != null;
    }

    /**
     * To be called by the app when it starts, before it uses its files.
     * Stops the background process if one is running.
     */
    public static void onAppStarted(Context context) {
        appRunning = true;
        killBackgroundProcess(context);
        mainHandler.post(() -> {
            if (runningJob != null && runningJob.connection != null) {
                // no retry: the app checks by itself (and removes the marker of this run)
                runningJob.finishWithoutRetry("the app got started");
            }
        });
    }

    private static void killBackgroundProcess(Context context) {
        ActivityManager activityManager = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
        List<ActivityManager.RunningAppProcessInfo> processes = activityManager.getRunningAppProcesses();
        if (processes == null) {
            return;
        }
        String processName = context.getPackageName() + ChannelWatchService.PROCESS_NAME_SUFFIX;
        for (ActivityManager.RunningAppProcessInfo process : processes) {
            if (processName.equals(process.processName)) {
                Log.i(TAG, "killing the background process, as the app got started");
                android.os.Process.killProcess(process.pid);
            }
        }
    }

    /** Whether a job is keeping the app awake, waiting for finishJobInApp(). */
    public static boolean isJobRunningInApp() {
        return jobRunningInApp;
    }

    /** To be called by the app once it checked the channels; `failed`: the check did not end well (BR-395). */
    public static void finishJobInApp(boolean failed) {
        mainHandler.post(() -> {
            if (runningJob != null && runningJob.connection == null) {
                runningJob.finish("the app checked the channels", failed);
            }
        });
    }

    /**
     * Platurum (BR-391, track watch-reminder plan v2 D5): whether Android may pause the app when it is not used for a
     * long time ("Pause app activity if unused"), which cancels this job. Android 12 and later; on 11 the same setting
     * only takes permissions away, which the check does not need. Needs no permission (the method without a package).
     */
    public static boolean isPausedIfUnused(Context context) {
        if (Build.VERSION.SDK_INT < 31) {
            return false;
        }
        return !context.getPackageManager().isAutoRevokeWhitelisted();
    }

    /**
     * Platurum (BR-539): the key of the row "Pause app activity if unused" on the app's screen of the Settings app
     * (AOSP packages/apps/Settings, HibernationSwitchPreferenceController, res/xml/app_info_settings.xml; read in the
     * Settings of the emulator's Android 14 and 15), and where a Settings screen made of fragments looks for the key of
     * the row to scroll to and highlight: in its fragment's arguments, which SettingsActivity fills from the Bundle of
     * the extra ":settings:show_fragment_args" (SettingsPreferenceFragment; an extra of the intent itself under the
     * same key is not read there).
     */
    static final String HIBERNATION_ROW_KEY = "hibernation_switch";
    static final String EXTRA_FRAGMENT_ARG_KEY = ":settings:fragment_args_key";
    static final String EXTRA_SHOW_FRAGMENT_ARGUMENTS = ":settings:show_fragment_args";

    /**
     * Shows the system screen nearest to "Pause app activity if unused" (BR-539): the app's screen of the Settings app,
     * which holds that switch on Android 12 and later (the screen androidx
     * IntentCompat.createManageUnusedAppRestrictionsIntent opens there). The key of the switch's row is our own
     * addition, androidx passes none: the Settings of Android 14 and 15 show this screen without fragments and ignore
     * it (measured on the emulator: no scroll), so it can only help on a phone whose Settings still use them (Android 12
     * and 13, maybe Samsung's One UI) - not checked on any of these, there is no image of them; where it is not known it
     * does nothing. ACTION_AUTO_REVOKE_PERMISSIONS opens the very same screen on the emulator; not taken, as on other
     * makers it may open the permissions instead. Returns whether it got shown.
     */
    public static boolean openUnusedAppSettings(Context context) {
        Uri app = Uri.fromParts("package", context.getPackageName(), null);
        Intent intent = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, app);
        Bundle fragmentArguments = new Bundle();
        fragmentArguments.putString(EXTRA_FRAGMENT_ARG_KEY, HIBERNATION_ROW_KEY);
        intent.putExtra(EXTRA_SHOW_FRAGMENT_ARGUMENTS, fragmentArguments);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            context.startActivity(intent);
            return true;
        } catch (RuntimeException e) {
            Log.w(TAG, "could not open the settings of the app", e);
            return false;
        }
    }

    /**
     * How this phone's settings name the switch (BR-539): "samsung" (One UI: "Remove permissions if app is unused"),
     * "manage" (Android 15 and later: "Manage app if unused", AOSP unused_apps_switch_v2, measured on the emulator's
     * Android 15), "pause" (Android 12 to 14: "Pause app activity if unused", AOSP unused_apps_switch).
     */
    public static String unusedAppSwitchKind() {
        if ("samsung".equalsIgnoreCase(Build.MANUFACTURER)) {
            return "samsung";
        }
        return Build.VERSION.SDK_INT >= 35 ? "manage" : "pause";
    }

    /**
     * Shows that a peer published an old channel state. Callable from the app and from the background process.
     * Returns whether it got shown: not if the user turned off the notifications of the app, nor if the user turned off
     * only their channel (BR-146 R2) - the breach then stays to be told by a later check.
     */
    public static boolean postPenaltyNotification(Context context, String title, String text) {
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null || !nm.areNotificationsEnabled()) {
            return false;
        }
        String packageName = context.getPackageName();
        // the channel of the other notifications of the app, created the same way (qeapp.py _notify_android: the
        // title as its name), which keeps the user's settings of it
        nm.createNotificationChannel(
                new NotificationChannel(packageName, title, NotificationManager.IMPORTANCE_DEFAULT));
        NotificationChannel channel = nm.getNotificationChannel(packageName);
        if (channel != null && channel.getImportance() == NotificationManager.IMPORTANCE_NONE) {
            return false;
        }
        int icon = context.getResources().getIdentifier("platurum_notification_icon", "drawable", packageName);
        if (icon == 0) {
            icon = context.getApplicationInfo().icon;
        }
        Notification.Builder builder = new Notification.Builder(context, packageName)
                .setSmallIcon(icon)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setAutoCancel(true);
        Intent launch = context.getPackageManager().getLaunchIntentForPackage(packageName);
        if (launch != null) {
            builder.setContentIntent(PendingIntent.getActivity(context, 0, launch, PendingIntent.FLAG_IMMUTABLE));
        }
        nm.notify(NOTIFICATION_ID, builder.build());
        return true;
    }

    /**
     * Platurum (BR-391): reminds the person to open the app, so that Android does not pause it. As
     * postPenaltyNotification - its own copy, so that the breach's notification stays as it is - with its own id and
     * its own channel (`channelName`: its name in the system's settings, translated): a person who turns the reminder
     * off turns off only the reminder, never the breach's notification on the app's channel (review A F3). Not shown
     * if that channel is off (BR-146 R2). Callable from the app and from the background process. Returns whether it got
     * shown.
     */
    public static boolean postReminderNotification(Context context, String channelName, String title, String text) {
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null || !nm.areNotificationsEnabled()) {
            return false;
        }
        String packageName = context.getPackageName();
        String channelId = packageName + REMINDER_CHANNEL_SUFFIX;
        nm.createNotificationChannel(
                new NotificationChannel(channelId, channelName, NotificationManager.IMPORTANCE_DEFAULT));
        NotificationChannel channel = nm.getNotificationChannel(channelId);
        if (channel != null && channel.getImportance() == NotificationManager.IMPORTANCE_NONE) {
            return false;
        }
        int icon = context.getResources().getIdentifier("platurum_notification_icon", "drawable", packageName);
        if (icon == 0) {
            icon = context.getApplicationInfo().icon;
        }
        Notification.Builder builder = new Notification.Builder(context, channelId)
                .setSmallIcon(icon)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setAutoCancel(true);
        Intent launch = context.getPackageManager().getLaunchIntentForPackage(packageName);
        if (launch != null) {
            builder.setContentIntent(PendingIntent.getActivity(context, 0, launch, PendingIntent.FLAG_IMMUTABLE));
        }
        nm.notify(REMINDER_NOTIFICATION_ID, builder.build());
        return true;
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        this.params = params;
        if (runningJob != null) {
            return false;
        }
        if (appRunning) {
            Log.i(TAG, "keeping the app awake until it checked the channels");
        } else {
            Log.i(TAG, "starting the background process");
            Intent intent = new Intent(this, ChannelWatchService.class);
            ServiceConnection connection = new ServiceConnection() {
                @Override
                public void onServiceConnected(ComponentName name, IBinder service) {
                }

                @Override
                public void onServiceDisconnected(ComponentName name) {
                    // python is done and its process exited
                    finish("the background process exited", false);
                }

                @Override
                public void onBindingDied(ComponentName name) {
                    finish("the binding died", false);
                }
            };
            if (!bindService(intent, connection, Context.BIND_AUTO_CREATE)) {
                Log.w(TAG, "could not start the background process");
                try {
                    unbindService(connection);
                } catch (RuntimeException e) {
                    // it was not bound
                }
                return false;
            }
            this.connection = connection;
        }
        runningJob = this;
        jobRunningInApp = (connection == null);
        mainHandler.postDelayed(timeout, MAX_RUN_MILLIS);
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        // read before cleanUp(), which forgets them: a check in the background got cut (BR-395, plan v2 E4); a check
        // in the app goes on in the app, but its finishJobInApp() then finds no job to finish, so a failure of it
        // could ask for no retry - a retry is asked for it too (review A F1; a check that then ends well costs one
        // more check later)
        boolean cut = connection != null;
        boolean inApp = jobRunningInApp && runningJob == this;
        Log.i(TAG, "the job got stopped");
        cleanUp();
        return (cut || inApp) && retryAllowed(params);
    }

    /**
     * Platurum (BR-395, plan v2 E8): only a job scheduled by this version asks for a retry - its backoff is ours. A job
     * of an older version keeps the OS's default of 30 s, which would retry in a burst.
     */
    private static boolean retryAllowed(JobParameters params) {
        return params != null && params.getExtras().getLong(EXTRA_BACKOFF_MILLIS, -1) == BACKOFF_MILLIS;
    }

    /** Reads and removes the marker the check in the background leaves while it runs and keeps if it failed. */
    private boolean takeRetryMarker() {
        File marker = new File(getFilesDir(), RETRY_FILE);
        return marker.delete();
    }

    /**
     * `failed`: the check in the app did not end well, or it is still running when time is up. For a check in the
     * background, the marker it left tells (BR-395, plan v2 D6).
     */
    private void finish(String reason, boolean failed) {
        if (runningJob != this) {
            return;
        }
        boolean inBackground = connection != null;
        boolean marker = takeRetryMarker();
        boolean retry = (inBackground ? marker : failed) && retryAllowed(params);
        Log.i(TAG, "the job is done: " + reason + (retry ? " (to be retried)" : ""));
        cleanUp();
        jobFinished(params, retry);
    }

    private void finishWithoutRetry(String reason) {
        if (runningJob != this) {
            return;
        }
        Log.i(TAG, "the job is done: " + reason);
        cleanUp();
        jobFinished(params, false);
    }

    private void cleanUp() {
        mainHandler.removeCallbacks(timeout);
        if (runningJob == this) {
            runningJob = null;
            jobRunningInApp = false;
        }
        if (connection != null) {
            try {
                unbindService(connection);
            } catch (RuntimeException e) {
                Log.w(TAG, "could not unbind", e);
            }
            connection = null;
        }
    }
}
