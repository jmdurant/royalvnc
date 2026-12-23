package com.example.royalvncandroidtest

import android.content.Context
import android.net.ConnectivityManager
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

internal fun Context.loadTailscaleDevices(login: Pair<String, String>, onlineOnly: Boolean = false): List<VpnHost> {
    val manager = getSystemService(ConnectivityManager::class.java)
    val local = manager.getLinkProperties(manager.activeNetwork)?.linkAddresses.orEmpty().map { it.address }.toSet()
    return TailscaleDirectory.fetch(login.first, login.second, onlineOnly, local)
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
                    context.loadTailscaleDevices(login, onlineOnly = true)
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
