package com.example.royalvncandroidtest

import org.junit.Assert.*
import org.junit.Test
import java.net.InetAddress

class VpnHostTest {
    @Test fun osRoutesAreIndividualHostsOnly() {
        fun ip(value: String) = InetAddress.getByName(value)
        val routes = listOf(
            ip("0.0.0.0") to 0, ip("10.0.0.0") to 8, ip("10.1.2.0") to 24, ip("fd10::") to 64,
            ip("100.100.100.100") to 32, ip("fd7a:115c:a1e0::53") to 128,
            ip("10.1.2.1") to 32, ip("10.1.2.2") to 32, ip("::1") to 128,
            ip("10.1.2.3") to 32, ip("10.1.2.3") to 32, ip("fd10::42") to 128
        )
        val result = vpnRouteHosts(routes, setOf(ip("10.1.2.1"), ip("10.1.2.2")))
        assertEquals(listOf(ip("10.1.2.3"), ip("fd10::42")), result.map { ip(it.address) })
        assertTrue(result.all { it.source == VpnSource.Tunnel })
    }

    @Test fun acceptsIndividualHostsAndDeduplicates() {
        val hosts = VpnHost.parse("10.1.2.3/32, 10.1.2.3\nFd10::5/128, OFFICE.lan", VpnSource.WireGuard)
        assertEquals(listOf("10.1.2.3", "fd10::5", "office.lan"), hosts.map { it.address })
        assertEquals(5900, hosts.first().profile(emptyList()).port)
        assertTrue(hosts.all { it.source == VpnSource.WireGuard })
    }

    @Test fun rejectsSubnetsConfigurationsAndPasswordsAsABatch() {
        for (invalid in listOf("10.1.2.3,0.0.0.0/0", "10.0.0.0/24", "fd00::/64", "0.0.0.0", "::",
            "10.1.2.500", "host:5900", "https://example.com", "user@host", "tskey-client-example",
            "[Interface]\nPrivateKey = abc=", "AllowedIPs = 10.0.0.4/32", "224.0.0.251", "host,".repeat(101))) {
            assertThrows(invalid, IllegalArgumentException::class.java) {
                VpnHost.parse(invalid, VpnSource.WireGuard)
            }
        }
    }

    @Test fun keepsSavedOptionsWhenMatchingAddressOrMagicDnsName() {
        val host = VpnHost(VpnSource.Tailscale, "100.64.1.1", "mac.home.ts.net")
        val saved = ServerProfile(name = "Work", hostname = "Mac.home.ts.net", port = 5912,
            transport = Transport.TLS, viewOnly = true)
        assertEquals(saved, host.profile(listOf(saved)))
        val ip = saved.copy(hostname = host.address, port = 5900)
        assertEquals(ip, host.profile(listOf(ip, saved)))
    }
}
