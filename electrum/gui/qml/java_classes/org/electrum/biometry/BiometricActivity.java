package org.electrum.biometry;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.content.Intent;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;
import android.widget.Toast;

import java.nio.charset.Charset;
import java.security.KeyStore;
import java.util.concurrent.Executor;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.IvParameterSpec;

public class BiometricActivity extends Activity {
    private static final String TAG = "BiometricActivity";
    private static final String KEY_NAME = "electrum_biometric_key";
    private static final int RESULT_SETUP_FAILED = 101;
    private static final int RESULT_POPUP_CANCELLED = 102;
    // Platurum (BR-685): the person was authenticated, but the data could not be encrypted or decrypted (e.g. the key
    // was replaced by an ENCRYPT that never finished). Only for that: a lockout or a missing sensor is RESULT_CANCELED
    private static final int RESULT_DECRYPT_FAILED = 103;
    private CancellationSignal cancellationSignal;
    // Platurum (BR-778): the prompt has ended, or was never shown: nothing to cancel in onDestroy
    private boolean answered = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            Log.e(TAG, "Biometrics not supported on this Android version (requires API 30+)");
            answered = true;
            setResult(RESULT_CANCELED);
            finish();
            return;
        }

        handleIntent();
    }

    // Platurum (BR-778): back on the screen after the app was left, no answer has come and the focus is this activity's own (a
    // prompt that is still up has it itself): Android took the prompt away without a word, this activity would stay as a black
    // window until Back. Closed without an answer, the prompt is started anew (main.qml). Not at once: an answer that waited
    // for the app to come back is delivered first. Never seen on Android 14 and 15 by leaving alone, which ends the prompt
    // with an error there
    private static final int ANSWER_WAIT_MS = 500;
    private boolean restarted = false;
    @Override
    protected void onRestart() {
        super.onRestart();
        restarted = true;
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (!hasFocus || !restarted || answered)
            return;
        new Handler(Looper.getMainLooper()).postDelayed(() -> {
            if (!answered && hasWindowFocus() && !isFinishing() && !isDestroyed())
                finish();
        }, ANSWER_WAIT_MS);
    }

    // Platurum (BR-778): the launcher's icon removes this activity from over PythonActivity (singleTask) and leaves Android's
    // prompt on the screen, for nobody: a finger given to it was lost. Only a prompt without its answer is cancelled: this
    // comes up to seconds after finish(), when the next prompt may be up
    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (!answered && cancellationSignal != null)
            cancellationSignal.cancel();
    }

    private void handleIntent() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return;

        Intent intent = getIntent();
        String action = intent.getStringExtra("action");
        String authMessage = intent.getStringExtra("auth_message");

        Executor executor = getMainExecutor();
        BiometricPrompt biometricPrompt = new BiometricPrompt.Builder(this)
                .setTitle("Platurum")
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG | BiometricManager.Authenticators.DEVICE_CREDENTIAL)
                .setSubtitle(authMessage)
                .build();

        cancellationSignal = new CancellationSignal();

        BiometricPrompt.AuthenticationCallback callback = new BiometricPrompt.AuthenticationCallback() {
            @Override
            public void onAuthenticationError(int errorCode, CharSequence errString) {
                answered = true;
                super.onAuthenticationError(errorCode, errString);
                Log.e(TAG, "Authentication error: " + errorCode + " " + errString);
                if (isDestroyed())  // cancelled by onDestroy: finish() would close the activity made anew after a rotation
                    return;

                if (
                        errorCode == BiometricPrompt.BIOMETRIC_ERROR_CANCELED ||
                        errorCode == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED ||
                        errorCode == BiometricPrompt.BIOMETRIC_ERROR_TIMEOUT
                ) {
                    // Platurum (BR-778): the error goes along (BiometricHelper.errorOf): for the log, and a result 0 with an
                    // error is a trouble of the sensor, one without is Android closing this activity
                    setResult(RESULT_POPUP_CANCELLED, new Intent().putExtra("error", errorCode));
                } else {
                    setResult(RESULT_CANCELED, new Intent().putExtra("error", errorCode));
                }
                finish();
            }

            @Override
            public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                answered = true;
                super.onAuthenticationSucceeded(result);
                Log.d(TAG, "Authentication succeeded!");
                handleAuthenticationSuccess(result);
            }

            @Override
            public void onAuthenticationFailed() {
                super.onAuthenticationFailed();
                Log.d(TAG, "Authentication failed");
            }
        };

        try {
            if ("ENCRYPT".equals(action)) {
                Cipher cipher = getCipher();
                SecretKey secretKey = genSecretKey();
                cipher.init(Cipher.ENCRYPT_MODE, secretKey);
                biometricPrompt.authenticate(new BiometricPrompt.CryptoObject(cipher), cancellationSignal, executor, callback);
            } else if ("DECRYPT".equals(action)) {
                String ivStr = intent.getStringExtra("iv");
                byte[] iv = Base64.decode(ivStr, Base64.NO_WRAP);
                Cipher cipher = getCipher();
                SecretKey secretKey = getSecretKey();
                cipher.init(Cipher.DECRYPT_MODE, secretKey, new IvParameterSpec(iv));
                biometricPrompt.authenticate(new BiometricPrompt.CryptoObject(cipher), cancellationSignal, executor, callback);
            } else {
                answered = true;
                finish();
            }
        } catch (Exception e) {
            answered = true;
            Log.e(TAG, "Setup error", e);
            Toast.makeText(this, "Biometric setup failed: " + e.getMessage(), Toast.LENGTH_SHORT).show();
            setResult(RESULT_SETUP_FAILED);
            finish();
        }
    }

    private void handleAuthenticationSuccess(BiometricPrompt.AuthenticationResult result) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return;
        try {
            BiometricPrompt.CryptoObject cryptoObject = result.getCryptoObject();
            Cipher cipher = cryptoObject.getCipher();
            Intent intent = getIntent();
            String action = intent.getStringExtra("action");
            Intent resultIntent = new Intent();

            if ("ENCRYPT".equals(action)) {
                String data = intent.getStringExtra("data"); // wrap_key string to encrypt
                byte[] encrypted = cipher.doFinal(data.getBytes(Charset.forName("UTF-8")));
                resultIntent.putExtra("data", Base64.encodeToString(encrypted, Base64.NO_WRAP));
                resultIntent.putExtra("iv", Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP));
            } else {
                String dataStr = intent.getStringExtra("data"); // Encrypted blob
                byte[] encrypted = Base64.decode(dataStr, Base64.NO_WRAP);
                byte[] decrypted = cipher.doFinal(encrypted);
                resultIntent.putExtra("data", new String(decrypted, Charset.forName("UTF-8")));
            }
            setResult(RESULT_OK, resultIntent);
        } catch (Exception e) {
            Log.e(TAG, "Crypto error", e);
            setResult(RESULT_DECRYPT_FAILED);
        }
        finish();
    }

    private SecretKey getSecretKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
        keyStore.load(null);
        return (SecretKey) keyStore.getKey(KEY_NAME, null);
    }

    private SecretKey genSecretKey() throws Exception {
        // https://developer.android.com/reference/android/security/keystore/KeyGenParameterSpec.Builder?hl=en
        KeyGenerator keyGenerator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        KeyGenParameterSpec.Builder builder = new KeyGenParameterSpec.Builder(KEY_NAME,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_CBC)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_PKCS7)
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG | KeyProperties.AUTH_DEVICE_CREDENTIAL)
                .setKeySize(256);
        keyGenerator.init(builder.build());
        keyGenerator.generateKey();

        return getSecretKey();
    }

    private Cipher getCipher() throws Exception {
        return Cipher.getInstance(KeyProperties.KEY_ALGORITHM_AES + "/"
                + KeyProperties.BLOCK_MODE_CBC + "/"
                + KeyProperties.ENCRYPTION_PADDING_PKCS7);
    }
}
