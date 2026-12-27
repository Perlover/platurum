package org.electrum.biometry;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.hardware.biometrics.BiometricManager;
import android.hardware.fingerprint.FingerprintManager;
import android.os.Build;
import android.os.PowerManager;

public class BiometricHelper {
    public static boolean isAvailable(Context context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) { // API 30+
            BiometricManager biometricManager = context.getSystemService(BiometricManager.class);
            return biometricManager.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG | BiometricManager.Authenticators.DEVICE_CREDENTIAL) == BiometricManager.BIOMETRIC_SUCCESS;
        }
        return false;
    }

    // Platurum (BR-778): what tells the person's own cancel of the prompt from a prompt Android closed because the app was
    // left (main.qml, _lookAtBiometricAuth); the error of BiometricPrompt is the same for both.
    /** the error of BiometricPrompt in a result of BiometricActivity, for the log; 0: none (Android closed the activity
     * itself: a result without an intent) */
    public static int errorOf(Intent result) {
        return result == null ? 0 : result.getIntExtra("error", 0);
    }

    /** false as soon as the device goes to sleep, before the screen is dark */
    public static boolean isAwake(Context context) {
        return context.getSystemService(PowerManager.class).isInteractive();
    }

    /** the person sees the activity: its window has the focus, the device is awake and unlocked. Any thread. */
    public static boolean isOnScreen(Activity activity) {
        return activity.hasWindowFocus() && isAwake(activity)
                && !activity.getSystemService(KeyguardManager.class).isKeyguardLocked();
    }
}