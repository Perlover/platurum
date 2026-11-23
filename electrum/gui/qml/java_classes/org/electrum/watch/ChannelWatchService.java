package org.electrum.watch;

import android.content.Intent;
import android.os.Binder;
import android.os.IBinder;

import org.kivy.android.PythonService;

/**
 * Platurum (BR-135): runs python in a process of its own, to check the Lightning channels while the app is not
 * running, and to broadcast a penalty if a peer published an old channel state. See ChannelWatchJobService, which
 * binds to this service, and electrum/channel_watch.py.
 *
 * As org.electrum.gossip.GossipSyncService: python sees PYTHON_ARGUMENT in the environment variable
 * PYTHON_SERVICE_ARGUMENT, and exits when it is done; if the job unbinds before that, the OS destroys the service,
 * and PythonService kills the process.
 */
public class ChannelWatchService extends PythonService {
    public static final String PYTHON_ARGUMENT = "channel_watch";
    // as declared for this service in the manifest, see contrib/android/p4a_hook.py
    public static final String PROCESS_NAME_SUFFIX = ":channelwatch";

    private final IBinder binder = new Binder();

    @Override
    public IBinder onBind(Intent intent) {
        // PythonService starts python when the service gets started, which the OS does not allow an app in the
        // background to do; binding is allowed (see GossipSyncService)
        String appRoot = getFilesDir().getAbsolutePath() + "/app";
        Intent start = new Intent(this, ChannelWatchService.class);
        start.putExtra("androidPrivate", getFilesDir().getAbsolutePath());
        start.putExtra("androidArgument", appRoot);
        start.putExtra("serviceEntrypoint", "main.py");
        start.putExtra("pythonName", "channelwatch");
        start.putExtra("pythonHome", appRoot);
        start.putExtra("pythonPath", appRoot + ":" + appRoot + "/lib");
        start.putExtra("pythonServiceArgument", PYTHON_ARGUMENT);
        start.putExtra("serviceStartAsForeground", "false");
        onStartCommand(start, 0, 0);
        return binder;
    }
}
