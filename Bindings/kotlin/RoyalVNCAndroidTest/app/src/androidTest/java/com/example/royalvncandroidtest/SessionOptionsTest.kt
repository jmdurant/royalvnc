package com.example.royalvncandroidtest

import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

class SessionOptionsTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test fun profilesRoundTripAndLegacyDefaultsArePreserved() {
        val legacy = JSONObject("""{"id":"abc","name":"Test","hostname":"localhost"}""")
        val profile = ServerProfile.fromJson(legacy)
        assertEquals(Transport.PLAIN, profile.transport)
        assertFalse(profile.viewOnly)
        for (transport in Transport.entries) {
            val saved = profile.copy(transport = transport, viewOnly = true)
            assertEquals(saved, ServerProfile.fromJson(saved.toJson()))
        }
    }

    @Test fun credentialsAreIsolatedAcrossTransports() {
        val host = "transport-test.invalid"
        val stores = Transport.entries.map { CredentialStore(context, it) }
        try {
            stores.forEachIndexed { i, store -> store.saveCredentials(host, 5900, "", "test-$i") }
            stores.forEachIndexed { i, store -> assertEquals("" to "test-$i", store.loadCredentials(host, 5900)) }
        } finally {
            stores.forEach { it.deleteCredentials(host, 5900) }
        }
    }

    @Test fun cancellingDuringTLSSetupClosesSocketAndReturnsOnce() {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { listener ->
            listener.soTimeout = 5000
            val profile = ServerProfile(name = "Test", hostname = "127.0.0.1", port = listener.localPort,
                transport = Transport.TLS)
            val returned = CountDownLatch(1)
            var count = 0
            lateinit var session: VncSession
            instrumentation.runOnMainSync {
                session = VncSession(profile, ConnectionSettings(context), CredentialStore(context, Transport.TLS)) {
                    count++
                    returned.countDown()
                }
                session.connect()
            }
            try {
                listener.accept().use { peer ->
                    peer.soTimeout = 5000
                    assertEquals(22, peer.getInputStream().read())
                    instrumentation.runOnMainSync { session.disconnect() }
                    assertTrue(returned.await(3, TimeUnit.SECONDS))
                    peer.getInputStream().readBytes()
                    instrumentation.waitForIdleSync()
                    assertEquals(1, count)
                }
            } finally {
                instrumentation.runOnMainSync { session.close() }
            }
        }
    }
}
