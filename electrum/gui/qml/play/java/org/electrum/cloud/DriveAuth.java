package org.electrum.cloud;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;

import com.google.android.gms.auth.GoogleAuthUtil;
import com.google.android.gms.auth.api.identity.AuthorizationRequest;
import com.google.android.gms.auth.api.identity.AuthorizationResult;
import com.google.android.gms.auth.api.identity.Identity;
import com.google.android.gms.common.ConnectionResult;
import com.google.android.gms.common.GoogleApiAvailability;
import com.google.android.gms.common.api.ApiException;
import com.google.android.gms.common.api.Scope;
import com.google.android.gms.tasks.Tasks;

import java.util.Collections;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;

/**
 * Platurum (BR-260, track cloud-play, plan v2 D8 + edits V2-E1, V2-E3): the token of the app's hidden folder in Google Drive (scope
 * drive.appdata) through Play services' Authorization API. Static methods only, no callback into Python; parameters and results are
 * framework and java.lang types only (the Python side, electrum/gui/qml/play/glue.py, calls them from worker threads, where pyjnius cannot
 * look up an app class). Every answer is RAW — [tag, value] — and Python decides what it means (electrum/gui/qml/play/cloud.py kind_of):
 * token, resolution (a consent window can be opened: value is its id, or empty when it was not kept), status (an ApiException's status
 * code), availability (Play services not usable: its ConnectionResult code), cancel (the window was closed), exception (its class name).
 * A consent window's intent is kept only for the request that asked for it (keepIntent), and is opened only by that request's id.
 */
public final class DriveAuth {
    public static final String SCOPE = "https://www.googleapis.com/auth/drive.appdata";

    private static final Object LOCK = new Object();
    private static PendingIntent keptIntent;
    private static String keptId;
    private static long counter;

    private DriveAuth() {
    }

    public static int availability(Context context) {
        return GoogleApiAvailability.getInstance().isGooglePlayServicesAvailable(context);
    }

    private static AuthorizationRequest request() {
        return AuthorizationRequest.builder()
                .setRequestedScopes(Collections.singletonList(new Scope(SCOPE)))
                .build();
    }

    /** on a worker thread (Tasks.await refuses the main thread) */
    public static String[] silentToken(Activity activity, long waitMs, boolean keepIntent) {
        int available;
        try {
            available = availability(activity);
        } catch (Throwable e) {
            return new String[]{"exception", e.getClass().getName()};
        }
        if (available != ConnectionResult.SUCCESS) {
            return new String[]{"availability", Integer.toString(available)};
        }
        try {
            AuthorizationResult result = Tasks.await(Identity.getAuthorizationClient(activity).authorize(request()), waitMs,
                    TimeUnit.MILLISECONDS);
            return fromResult(result, keepIntent);
        } catch (ExecutionException e) {
            Throwable cause = e.getCause();
            if (cause instanceof ApiException) {
                return new String[]{"status", Integer.toString(((ApiException) cause).getStatusCode())};
            }
            return new String[]{"exception", (cause != null ? cause : e).getClass().getName()};
        } catch (Throwable e) {  // TimeoutException, InterruptedException, IllegalStateException
            return new String[]{"exception", e.getClass().getName()};
        }
    }

    private static String[] fromResult(AuthorizationResult result, boolean keepIntent) {
        if (result.hasResolution()) {
            PendingIntent intent = result.getPendingIntent();
            if (!keepIntent || intent == null) {
                return new String[]{"resolution", ""};
            }
            synchronized (LOCK) {
                counter += 1;
                keptId = Long.toString(counter);
                keptIntent = intent;
                return new String[]{"resolution", keptId};
            }
        }
        String token = result.getAccessToken();
        if (token == null || token.isEmpty()) {
            return new String[]{"exception", "no token"};
        }
        return new String[]{"token", token};
    }

    /** opens the consent window of the request whose id is intentId (once); false: no such window */
    public static boolean startConsent(Activity activity, int requestCode, String intentId) {
        PendingIntent intent;
        synchronized (LOCK) {
            if (keptIntent == null || keptId == null || !keptId.equals(intentId)) {
                return false;
            }
            intent = keptIntent;
            keptIntent = null;
            keptId = null;
        }
        try {
            activity.startIntentSenderForResult(intent.getIntentSender(), requestCode, null, 0, 0, 0);
            return true;
        } catch (Throwable e) {
            return false;
        }
    }

    /** the answer of the consent window (Android's UI thread; no blocking call) */
    public static String[] tokenFromIntent(Activity activity, int resultCode, Intent data) {
        if (resultCode != Activity.RESULT_OK) {
            return new String[]{"cancel", ""};
        }
        try {
            return fromResult(Identity.getAuthorizationClient(activity).getAuthorizationResultFromIntent(data), false);
        } catch (ApiException e) {
            return new String[]{"status", Integer.toString(e.getStatusCode())};
        } catch (Throwable e) {
            return new String[]{"exception", e.getClass().getName()};
        }
    }

    /** on a worker thread: Play services forgets this token (after a 401) */
    public static void clearToken(Context context, String token) throws Exception {
        GoogleAuthUtil.clearToken(context, token);
    }
}
