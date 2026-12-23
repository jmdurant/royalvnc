package com.example.royalvncandroidtest

import java.net.InetAddress
import java.net.ServerSocket
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class VpnServerCheckTest {
    private val loopback = InetAddress.getByName("127.0.0.1")
    private val host = VpnHost(VpnSource.WireGuard, "127.0.0.1")

    @Test fun targetsIncludeSavedDisplaysAndAdvertisedPortsWithoutVpnList() {
        val desk = ServerProfile(name = "Desk", hostname = "office.home.ts.net", port = 5900)
        val display = desk.copy(port = 5901, transport = Transport.TLS)
        val nearby = listOf(DiscoveredServer("Desk", desk.hostname, 5901),
            DiscoveredServer("Other", "other.local", 5910))
        val checks = VpnServerCheck.targets(emptyList(), listOf(desk, display), nearby)
        assertEquals(listOf(5900, 5901, 5910), checks.map { it.profile.port })
        assertEquals(display, checks[1].profile)
        assertEquals(VpnSource.Nearby, checks[2].host.source)
        assertEquals(3, checks.distinctBy { it.id }.size)
    }

    @Test fun targetsSkipOfflineHostsAndKeepSavedSettings() {
        val mac = VpnHost(VpnSource.Tailscale, "100.64.1.5", "mac.home.ts.net", true)
        val saved = ServerProfile(name = "Mac", hostname = "Mac.home.ts.net", port = 5912,
            transport = Transport.TLS, viewOnly = true)
        val hosts = listOf(mac, mac.copy(address = "100.64.1.6", name = "tv.home.ts.net", directoryOnline = false),
            VpnHost(VpnSource.Tailscale, mac.address), VpnHost(VpnSource.WireGuard, "10.44.0.2"))
        val checks = VpnServerCheck.targets(hosts, listOf(saved))
        assertEquals(listOf(saved.hostname, "10.44.0.2"), checks.map { it.profile.hostname })
        assertEquals(saved, checks.first().profile)
        assertEquals(5900, checks.last().profile.port)
    }

    @Test fun onlySupportedVersionsMatch() {
        for (text in listOf("RFB 003.003\n", "RFB 003.007\n", "RFB 003.008\n", "RFB 003.889\n")) {
            assertTrue(VpnServerCheck.isGreeting(text.toByteArray()))
        }
        for (text in listOf("HTTP/1.1 200", "RFB 003.002\n", "RFB 003.00a\n", "RFB 003.008", "RFB 003.008\r")) {
            assertFalse(VpnServerCheck.isGreeting(text.toByteArray()))
        }
    }

    @Test fun rejectsLocalAddress() = runBlocking {
        assertFalse(VpnServerCheck(host, host.profile(emptyList())).responds())
    }

    @Test fun acceptsFragmentedGreetingAndClosesWithoutSendingData() {
        assertTrue(checkServer(listOf("RFB 0", "03.008\n")))
    }

    @Test fun rejectsOtherServiceAndSilentPeer() {
        assertFalse(checkServer(listOf("HTTP/1.1 200")))
        assertFalse(checkServer(emptyList()))
    }

    @Test fun directTlsRejectsPlaintext() {
        assertFalse(checkServer(listOf("RFB 003.008\n"), tls = true))
    }

    @Test fun cancelClosesPendingRead() {
        assertFalse(checkServer(emptyList(), cancel = true))
    }

    private fun checkServer(parts: List<String>, tls: Boolean = false, cancel: Boolean = false) = runBlocking {
        ServerSocket(0, 1, loopback).use { server ->
            server.soTimeout = 3000
            val profile = ServerProfile(name = "Test", hostname = host.address, port = server.localPort,
                transport = if (tls) Transport.TLS else Transport.PLAIN)
            val task = async(Dispatchers.IO) {
                VpnServerCheck(host, profile).readGreeting(loopback, if (cancel) 10000 else 1000)
            }
            server.accept().use { peer ->
                peer.soTimeout = 3000
                for (part in parts) peer.getOutputStream().write(part.toByteArray())
                if (cancel) task.cancelAndJoin()
                assertEquals(if (tls) 0x16 else -1, peer.getInputStream().read())
            }
            if (cancel) false else task.await()
        }
    }
}
