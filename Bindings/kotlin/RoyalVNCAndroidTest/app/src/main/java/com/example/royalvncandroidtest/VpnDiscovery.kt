package com.example.royalvncandroidtest

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import android.net.RouteInfo
import android.os.Build
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.net.InetAddress
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.withContext

// A VPN may expose individual host routes or only broad routing rules.
// Never expand a subnet or claim to know which VPN app installed a route.
internal fun vpnRouteHosts(
    routes: List<Pair<InetAddress, Int>>,
    excluded: Set<InetAddress>
): List<VpnHost> = routes.mapNotNull { (address, prefix) ->
    if (prefix != address.address.size * 8 || address in excluded ||
        address.isAnyLocalAddress || address.isLoopbackAddress || address.isLinkLocalAddress ||
        address.isMulticastAddress || address.hostAddress == "100.100.100.100" ||
        address.hostAddress == "fd7a:115c:a1e0:0:0:0:0:53") return@mapNotNull null
    val ip = address.hostAddress ?: return@mapNotNull null
    runCatching { VpnHost.parse(ip, VpnSource.Tunnel).single() }.getOrNull()
}.distinctBy { it.id }

@Composable
internal fun rememberVpnRoutes(): List<VpnHost> {
    val context = LocalContext.current.applicationContext
    val owner = LocalLifecycleOwner.current
    val routes by produceState(emptyList<VpnHost>(), owner) {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            val callback = object : ConnectivityManager.NetworkCallback() {
                private var current: Network? = null
                private var vpn = false
                private var links: LinkProperties? = null

                override fun onAvailable(network: Network) {
                    current = network
                    vpn = false
                    links = null
                    value = emptyList()
                }

                override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
                    if (current != network) return
                    vpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                    update()
                }

                override fun onLinkPropertiesChanged(network: Network, properties: LinkProperties) {
                    if (current != network) return
                    links = properties
                    update()
                }

                override fun onLost(network: Network) {
                    if (current == network) {
                        current = null
                        value = emptyList()
                    }
                }

                private fun update() {
                    val properties = links
                    value = if (!vpn || properties == null) emptyList() else vpnRouteHosts(
                        properties.routes.filter { Build.VERSION.SDK_INT < 33 || it.type == RouteInfo.RTN_UNICAST }
                            .map { it.destination.address to it.destination.prefixLength },
                        (properties.linkAddresses.map { it.address } + properties.dnsServers).toSet()
                    )
                }
            }
            if (runCatching { manager.registerDefaultNetworkCallback(callback) }.isFailure) {
                return@repeatOnLifecycle
            }
            try {
                awaitCancellation()
            } finally {
                manager.unregisterNetworkCallback(callback)
                value = emptyList()
            }
        }
    }
    return routes
}

@Composable
internal fun rememberOnlineTailscale(): List<VpnHost> {
    val context = LocalContext.current.applicationContext
    val owner = LocalLifecycleOwner.current
    val hosts by produceState(emptyList<VpnHost>(), owner) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            try {
                value = withContext(Dispatchers.IO) {
                    val login = CredentialStore(context).directoryLogin() ?: return@withContext emptyList()
                    val manager = context.getSystemService(ConnectivityManager::class.java)
                    val local = manager.getLinkProperties(manager.activeNetwork)?.linkAddresses.orEmpty()
                    TailscaleDirectory.fetch(login.first, login.second, onlineOnly = true)
                        .filterNot { host -> local.any { it.address == InetAddress.getByName(host.address) } }
                }
                awaitCancellation()
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                // The directory screen has the full error and retry controls.
            } finally {
                value = emptyList()
            }
        }
    }
    return hosts
}
