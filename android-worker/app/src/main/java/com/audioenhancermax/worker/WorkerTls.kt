package com.audioenhancermax.worker

import android.os.Build
import android.security.keystore.KeyProperties
import android.security.keystore.KeyProtection
import java.io.InputStream
import java.security.KeyStore
import java.security.cert.X509Certificate
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext

internal object WorkerTls {
    private const val alias = "audioenhancermax-worker-server"

    private fun deviceKeyStore() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    fun hasIdentity(): Boolean = deviceKeyStore().isKeyEntry(alias)

    fun importIdentity(input: InputStream, password: CharArray) {
        val packageStore = KeyStore.getInstance("PKCS12").apply { load(input, password) }
        val keyAlias = packageStore.aliases().asSequence().filter(packageStore::isKeyEntry).singleOrNull()
            ?: error("Select a PKCS#12 file with one worker identity.")
        val protection = KeyStore.PasswordProtection(password)
        val entry = try {
            packageStore.getEntry(keyAlias, protection) as? KeyStore.PrivateKeyEntry
                ?: error("The selected file has no worker private key.")
        } finally {
            protection.destroy()
        }
        val certificate = entry.certificate as X509Certificate
        certificate.checkValidity()
        require(entry.privateKey.algorithm == "EC") { "Use an ECDSA worker certificate." }
        require(certificate.subjectAlternativeNames.orEmpty().any { it.firstOrNull() == 7 }) {
            "The certificate needs the worker IP as a subject alternative name."
        }

        val allowedUses = KeyProtection.Builder(KeyProperties.PURPOSE_SIGN)
            .setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256,
                KeyProperties.DIGEST_SHA384, KeyProperties.DIGEST_SHA512)
            .build()
        deviceKeyStore().setEntry(alias, entry, allowedUses)
    }

    fun context(): SSLContext {
        val store = deviceKeyStore()
        val certificate = store.getCertificate(alias) as? X509Certificate
            ?: error("Import a TLS identity before starting the worker.")
        certificate.checkValidity()
        val keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply {
            init(store, null)
        }
        val context = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            SSLContext.getInstance("TLSv1.3")
        } else {
            SSLContext.getInstance("TLSv1.2")
        }
        return context.apply { init(keys.keyManagers, null, null) }
    }
}
