package com.example.royalvncandroidtest

import android.content.Context
import java.net.Inet6Address
import java.net.InetAddress
import java.net.URL
import java.net.URLEncoder
import javax.net.ssl.HttpsURLConnection
import org.json.JSONArray
import org.json.JSONObject

internal enum class VpnSource { Tailscale, WireGuard, Saved, Nearby }

internal data class VpnHost(val source: VpnSource, val address: String, val name: String = address,
                            val directoryOnline: Boolean? = null) {
    val id get() = "$source:$address"

    fun profile(profiles: List<ServerProfile>): ServerProfile {
        val matches = profiles.filter {
            address.equals(it.hostname, true) || (source == VpnSource.Tailscale &&
                name.endsWith(".ts.net") && name.equals(it.hostname, true))
        }
        return matches.firstOrNull { it.port == 5900 } ?: matches.singleOrNull()
            ?: ServerProfile(name = name, hostname = address)
    }

    companion object {
        private val label = Regex("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
        private fun validName(value: String) = value.length <= 253 && !value.startsWith("tskey-") &&
            value.substringAfterLast('.').any { it in 'a'..'z' } && value.split('.').all { label.matches(it) }

        private fun ipv4(value: String): List<Int>? {
            val parts = value.split('.')
            if (parts.size != 4) return null
            val bytes = parts.map {
                val n = it.toIntOrNull() ?: return null
                if (n !in 0..255 || n.toString() != it) return null
                n
            }
            return bytes.takeIf { it.first() in 1..223 }
        }

        // Require a numeric literal before calling InetAddress so importing hosts never queries DNS.
        private fun ipv6(value: String): Inet6Address? {
            if (':' !in value || value.length > 45 || !value.all { it in "0123456789abcdef:." }) return null
            val ip = runCatching { InetAddress.getByName(value) as? Inet6Address }.getOrNull()
            return ip?.takeUnless { it.isMulticastAddress || it.isAnyLocalAddress }
        }

        // Builds 31–34 stored individual addresses outside the profile list.
        fun previousAddress(source: VpnSource, value: String): VpnHost? {
            if (source != VpnSource.Tailscale && source != VpnSource.WireGuard) return null
            if (ipv4(value) == null && ipv6(value) == null && !validName(value)) return null
            return VpnHost(source, value)
        }

        private fun isTailscaleIPv4(bytes: List<Int>): Boolean =
            bytes.size == 4 && bytes[0] == 100 && bytes[1] in 64..127 &&
                bytes != listOf(100, 101, 102, 103) && // Reserved for tshello.
                !(bytes[1] == 100 && (bytes[2] == 0 || bytes[2] == 100)) &&
                !(bytes[1] == 115 && bytes[2] in 92..93)

        fun devices(json: String, onlineOnly: Boolean = false, local: Set<InetAddress> = emptySet()): List<VpnHost> {
            val quad100 = InetAddress.getByName("fd7a:115c:a1e0::53")
            val devices = JSONObject(json).getJSONArray("devices")
            return (0 until devices.length()).mapNotNull { i ->
                val device = devices.getJSONObject(i)
                if (device.opt("authorized") != true) return@mapNotNull null
                if (onlineOnly && device.opt("connectedToControl") != true) return@mapNotNull null
                val ips = device.optJSONArray("addresses") ?: return@mapNotNull null
                val values = (0 until ips.length()).map { ips.getString(it).lowercase() }
                val ips4 = values.filter { ipv4(it)?.let(::isTailscaleIPv4) == true }
                val ips6 = values.mapNotNull parseIPv6@{ raw ->
                    val ip = ipv6(raw) ?: return@parseIPv6 null
                    if (ip == quad100 || ip.address.take(6).map { it.toInt() and 255 } !=
                        listOf(0xfd, 0x7a, 0x11, 0x5c, 0xa1, 0xe0)) null else raw to ip
                }
                // Compare both families before preferring an IPv4 address.
                if (ips4.any { InetAddress.getByName(it) in local } || ips6.any { it.second in local }) return@mapNotNull null
                val address = ips4.firstOrNull() ?: ips6.firstOrNull()?.first ?: return@mapNotNull null
                val name = device.optString("name").lowercase().takeIf { validName(it) } ?: address
                VpnHost(VpnSource.Tailscale, address, name, directoryOnline = device.opt("connectedToControl") == true)
            }.distinctBy { it.id }.sortedBy { it.name }
        }
    }
}

internal class VpnHosts(context: Context) {
    private val settings = context.getSharedPreferences("vpn_hosts", Context.MODE_PRIVATE)

    fun load(): List<VpnHost> = runCatching {
        val hosts = JSONArray(settings.getString("manual", "[]"))
        (0 until hosts.length()).mapNotNull { index ->
            val entry = hosts.optJSONObject(index) ?: return@mapNotNull null
            val source = VpnSource.entries.firstOrNull { it.name == entry.optString("source") } ?: return@mapNotNull null
            VpnHost.previousAddress(source, entry.optString("address"))
        }.distinctBy { it.id }
    }.getOrDefault(emptyList())

    fun save(hosts: List<VpnHost>) {
        val json = JSONArray()
        hosts.forEach { host ->
            json.put(JSONObject().put("source", host.source.name).put("address", host.address))
        }
        settings.edit().putString("manual", json.toString()).apply()
    }
}

internal object TailscaleDirectory {
    class AuthenticationError : Exception()

    fun fetch(clientId: String, secret: String, onlineOnly: Boolean = false,
              local: Set<InetAddress> = emptySet(), request: (String, String?, String?) -> String = ::send): List<VpnHost> {
        fun encode(input: String) = URLEncoder.encode(input, "UTF-8")
        val form = "grant_type=client_credentials&scope=devices%3Acore%3Aread" +
            "&client_id=" + encode(clientId) + "&client_secret=" + encode(secret)
        val grant = request("oauth/token", form, null)
        val token = JSONObject(grant).getString("access_token")
        require(token.isNotEmpty() && token.all { it.code in 33..126 })
        return VpnHost.devices(request("tailnet/-/devices", null, token), onlineOnly, local)
    }

    private fun send(path: String, form: String?, token: String?): String {
        val connection = URL("https://api.tailscale.com/api/v2/$path").openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = 10000
            connection.readTimeout = 15000
            if (form != null) {
                connection.requestMethod = "POST"
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
                connection.outputStream.use { it.write(form.toByteArray()) }
            }
            if (token != null) connection.setRequestProperty("Authorization", "Bearer $token")
            when (connection.responseCode) {
                400, 401, 403 -> throw AuthenticationError()
                200 -> return connection.inputStream.bufferedReader().use { it.readText() }
                else -> error("Could not load the Tailscale directory")
            }
        } finally {
            connection.disconnect()
        }
    }
}
