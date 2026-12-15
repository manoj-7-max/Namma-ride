package `in`.nammaride.namma_ride_customer

import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class MainActivity : FlutterActivity() {
    private val alias = "namma-ride-session-v1"
    private val preferences by lazy { getSharedPreferences("sealed-session", MODE_PRIVATE) }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "in.nammaride/session")
            .setMethodCallHandler { call, result ->
                try {
                    check(Build.VERSION.SDK_INT >= Build.VERSION_CODES.M)
                    when (call.method) {
                        "read" -> result.success(readSession())
                        "write" -> {
                            val session = requireNotNull(call.argument<String>("session"))
                            require(session.length <= 16_000)
                            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                            cipher.init(Cipher.ENCRYPT_MODE, key())
                            val bytes = cipher.doFinal(session.toByteArray(Charsets.UTF_8))
                            val sealed = Base64.encodeToString(cipher.iv + bytes, Base64.NO_WRAP)
                            check(preferences.edit().putString("ciphertext", sealed).commit())
                            result.success(null)
                        }
                        "clear" -> {
                            val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
                            store.deleteEntry(alias)
                            check(preferences.edit().remove("ciphertext").commit())
                            result.success(null)
                        }
                        else -> result.notImplemented()
                    }
                } catch (_: Exception) {
                    result.error("SESSION_STORAGE", "Secure session storage unavailable.", null)
                }
            }
    }

    private fun readSession(): String? {
        val sealed = preferences.getString("ciphertext", null) ?: return null
        return try {
            val bytes = Base64.decode(sealed, Base64.NO_WRAP)
            require(bytes.size > 28 && bytes.size <= 20_000)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(0, 12)))
            String(cipher.doFinal(bytes.copyOfRange(12, bytes.size)), Charsets.UTF_8)
        } catch (_: Exception) {
            // A restored ciphertext cannot be opened without the original device key.
            check(preferences.edit().remove("ciphertext").commit())
            null
        }
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = store.getKey(alias, null)
        if (existing is SecretKey) return existing
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                alias,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return generator.generateKey()
    }
}
