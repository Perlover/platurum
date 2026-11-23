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
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PersistableBundle;
import android.util.Log;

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

    private static final String EXTRA_INTERVAL_MINUTES = "interval_minutes";
    private static final String EXTRA_FLEX_MILLIS = "flex_millis";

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
    private final Runnable timeout = () -> finish("time is up");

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
                    && extras.getLong(EXTRA_FLEX_MILLIS, -1) == flexMillis) {
                return true;
            }
        }
        PersistableBundle extras = new PersistableBundle();
        extras.putLong(EXTRA_INTERVAL_MINUTES, intervalMinutes);
        extras.putLong(EXTRA_FLEX_MILLIS, flexMillis);
        JobInfo.Builder builder = new JobInfo.Builder(JOB_ID, new ComponentName(context, ChannelWatchJobService.class))
                .setPeriodic(intervalMillis, flexMillis)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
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
                runningJob.finish("the app got started");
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

    /** To be called by the app once it checked the channels. */
    public static void finishJobInApp() {
        mainHandler.post(() -> {
            if (runningJob != null && runningJob.connection == null) {
                runningJob.finish("the app checked the channels");
            }
        });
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
                    finish("the background process exited");
                }

                @Override
                public void onBindingDied(ComponentName name) {
                    finish("the binding died");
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
        Log.i(TAG, "the job got stopped");
        cleanUp();
        return false;
    }

    private void finish(String reason) {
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
