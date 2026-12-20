package com.example.royalvncandroidtest

import android.content.Context
import java.net.Inet6Address
import java.net.InetAddress
import java.net.URL
import java.net.URLEncoder
import javax.net.ssl.HttpsURLConnection
import org.json.JSONArray
import org.json.JSONObject

internal enum class VpnSource { Tailscale, WireGuard, Tunnel, Saved, Nearby }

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

        fun parse(text: String, source: VpnSource): List<VpnHost> {
            require(text.length <= 8192)
            val fields = text.split(',', '\n', '\r').map { it.trim().lowercase() }.filter { it.isNotEmpty() }
            require(fields.size in 1..100)
            return fields.map { raw ->
                val host = when {
                    ipv4(raw.removeSuffix("/32")) != null -> raw.removeSuffix("/32")
                    ipv6(raw.removeSuffix("/128")) != null -> raw.removeSuffix("/128")
                    validName(raw) -> raw
                    else -> throw IllegalArgumentException("Invalid host")
                }
                VpnHost(source, host)
            }.distinctBy { it.id }
        }

        fun devices(json: String, onlineOnly: Boolean = false): List<VpnHost> {
            val devices = JSONObject(json).getJSONArray("devices")
            return (0 until devices.length()).mapNotNull { i ->
                val device = devices.getJSONObject(i)
                if (device.opt("authorized") != true) return@mapNotNull null
                if (onlineOnly && device.opt("connectedToControl") != true) return@mapNotNull null
                val ips = device.optJSONArray("addresses") ?: return@mapNotNull null
                val values = (0 until ips.length()).map { ips.getString(it).lowercase() }
                val address = values.firstOrNull { ip ->
                    ipv4(ip)?.let {
                        it[0] == 100 && it[1] in 64..127 &&
                            !(it[1] == 100 && (it[2] == 0 || it[2] == 100)) &&
                            !(it[1] == 115 && it[2] in 92..93)
                    } == true
                } ?: values.firstOrNull { ip ->
                    val address = ipv6(ip) ?: return@firstOrNull false
                    address.hostAddress != "fd7a:115c:a1e0:0:0:0:0:53" &&
                        address.address.take(6).map { it.toInt() and 255 } == listOf(0xfd,0x7a,0x11,0x5c,0xa1,0xe0)
                } ?: return@mapNotNull null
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
        (0 until hosts.length()).map { index ->
            val entry = hosts.getJSONObject(index)
            VpnHost.parse(entry.getString("address"), VpnSource.valueOf(entry.getString("source"))).single()
        }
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
              request: (String, String?, String?) -> String = ::send): List<VpnHost> {
        fun encode(input: String) = URLEncoder.encode(input, "UTF-8")
        val form = "grant_type=client_credentials&scope=devices%3Acore%3Aread" +
            "&client_id=" + encode(clientId) + "&client_secret=" + encode(secret)
        val grant = request("oauth/token", form, null)
        val token = JSONObject(grant).getString("access_token")
        require(token.isNotEmpty() && token.all { it.code in 33..126 })
        return VpnHost.devices(request("tailnet/-/devices", null, token), onlineOnly)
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
