package com.example.royalvncandroidtest

import java.io.DataInputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import kotlin.coroutines.resume
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** Check only the endpoint that Quick Connect will offer for each listed device. */
internal data class VpnServerCheck(val host: VpnHost, val profile: ServerProfile) {
    val id get() = "${profile.hostname.lowercase()}|${profile.port}"

    companion object {
        fun targets(hosts: List<VpnHost>, profiles: List<ServerProfile>,
                    nearby: List<DiscoveredServer> = emptyList()): List<VpnServerCheck> {
            val seen = mutableSetOf<String>()
            val checks = mutableListOf<VpnServerCheck>()
            for (host in hosts) {
                if (host.directoryOnline == false) continue
                val alias = host.name.takeIf { host.source == VpnSource.Tailscale && it.endsWith(".ts.net") }
                if (host.address in seen || alias in seen) continue
                seen.add(host.address)
                if (alias != null) seen.add(alias)
                val matching = profiles.filter {
                    host.address.equals(it.hostname, true) || it.hostname.equals(alias, true)
                }
                if (matching.isEmpty()) checks.add(VpnServerCheck(host, host.profile(emptyList())))
                for (entry in matching) checks.add(VpnServerCheck(host, entry))
            }
            for (profile in profiles) {
                checks.add(VpnServerCheck(VpnHost(VpnSource.Saved, profile.hostname, profile.name), profile))
            }
            for (server in nearby) {
                val host = VpnHost(VpnSource.Nearby, server.hostname, server.name)
                checks.add(VpnServerCheck(host, ServerProfile(name = server.name, hostname = server.hostname, port = server.port)))
            }
            return checks.filter { it.profile.port in 1..65535 && it.profile.hostname.isNotBlank() &&
                '/' !in it.profile.hostname }.distinctBy { it.id }
        }

        private val greeting = Regex("RFB 003\\.([0-9]{3})\n")
        fun isGreeting(bytes: ByteArray): Boolean {
            val match = greeting.matchEntire(bytes.toString(Charsets.US_ASCII)) ?: return false
            return match.groupValues[1].toInt() >= 3
        }
    }

    suspend fun responds(timeoutMs: Int = 4000): Boolean = withTimeoutOrNull(timeoutMs.toLong()) {
        withContext(Dispatchers.IO) {
            val address = try {
                InetAddress.getAllByName(profile.hostname).firstOrNull {
                    !it.isAnyLocalAddress && !it.isLoopbackAddress && !it.isMulticastAddress &&
                        !it.isLinkLocalAddress && NetworkInterface.getByInetAddress(it) == null &&
                        it.hostAddress != "100.100.100.100" && it.hostAddress != "fd7a:115c:a1e0:0:0:0:0:53"
                }
            } catch (_: java.io.IOException) { null } ?: return@withContext false
            ensureActive()
            readGreeting(address, timeoutMs)
        }
    } ?: false

    // The caller resolves a remote endpoint on the IO dispatcher. A cancelled search
    // closes the underlying socket even during a blocking connect, TLS handshake or read.
    internal suspend fun readGreeting(address: InetAddress, timeoutMs: Int): Boolean =
        suspendCancellableCoroutine { pending ->
            val socket = Socket()
            pending.invokeOnCancellation { runCatching { socket.close() } }
            val valid = try {
                socket.use { raw ->
                    raw.connect(InetSocketAddress(address, profile.port), timeoutMs)
                    raw.soTimeout = timeoutMs
                    // VeNCrypt starts with the plain RFB greeting. Never send a version or credentials.
                    val stream = if (profile.transport == Transport.TLS) {
                        raw.startVerifiedTls(profile.hostname, profile.port)
                    } else raw
                    stream.use {
                        val bytes = ByteArray(12)
                        DataInputStream(it.getInputStream()).readFully(bytes)
                        isGreeting(bytes)
                    }
                }
            } catch (_: java.io.IOException) { false }
            pending.resume(valid)
        }
}
