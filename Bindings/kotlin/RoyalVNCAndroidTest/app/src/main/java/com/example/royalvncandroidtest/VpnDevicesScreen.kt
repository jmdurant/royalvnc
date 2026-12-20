package com.example.royalvncandroidtest

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun VpnDevicesScreen(routes: List<VpnHost>, profiles: List<ServerProfile>, nearby: List<DiscoveredServer>,
                             onBack: () -> Unit, onPick: (ServerProfile) -> Unit) {
    val context = LocalContext.current.applicationContext
    val store = remember { VpnHosts(context) }
    val credentials = remember { CredentialStore(context) }
    var manual by remember { mutableStateOf(store.load()) }
    var devices by remember { mutableStateOf(emptyList<VpnHost>()) }
    var configured by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var setup by remember { mutableStateOf(false) }
    var clientId by remember { mutableStateOf("") }
    var secret by remember { mutableStateOf("") }
    var login by remember { mutableStateOf<Pair<String, String>?>(null) }
    var refresh by remember { mutableIntStateOf(0) }
    val list = rememberLazyListState()
    var search by remember { mutableStateOf<List<VpnServerCheck>?>(null) }
    fun back() {
        if (search != null) search = null else onBack()
    }
    BackHandler(onBack = ::back)

    LaunchedEffect(refresh) {
        val input = login
        login = null
        loading = true
        error = null
        devices = emptyList()
        try {
            val auth = input ?: withContext(Dispatchers.IO) { credentials.directoryLogin() }
                ?: return@LaunchedEffect
            configured = input == null
            val result = withContext(Dispatchers.IO) { TailscaleDirectory.fetch(auth.first, auth.second) }
            if (input != null) {
                withContext(Dispatchers.IO) { credentials.saveDirectoryLogin(auth.first, auth.second) }
            }
            configured = true
            setup = false
            clientId = ""
            devices = result
            if (result.isNotEmpty()) list.scrollToItem(0)
        } catch (e: CancellationException) {
            throw e
        } catch (_: TailscaleDirectory.AuthenticationError) {
            error = "Check the client ID, secret and devices:core:read permission."
        } catch (_: Exception) {
            if (input == null) configured = true
            error = "Couldn’t load devices. Check your connection or forget the directory and set it up again."
        } finally {
            loading = false
        }
    }

    Scaffold(topBar = {
        TopAppBar(title = { Text(if (search == null) "VPN Devices" else "VNC Servers") }, navigationIcon = {
            IconButton(onClick = ::back) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
    }) { padding ->
        val targets = search
        if (targets != null) {
            val sourceStatus = when {
                error != null -> error.orEmpty()
                configured -> "Online devices from Tailscale · ${devices.count { it.directoryOnline == true }}"
                else -> "No device list from Tailscale. Add an address or set up the directory in VPN Devices."
            }
            VncResults(targets, padding, sourceStatus, onDismiss = { search = null }, onPick = onPick)
            return@Scaffold
        }
        LazyColumn(
            state = list,
            modifier = Modifier.fillMaxSize().padding(padding).imePadding(),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            item {
                Button(enabled = !loading, onClick = {
                    search = VpnServerCheck.targets(devices + manual + routes, profiles, nearby)
                }) { Text("Find VNC Servers") }
                Text("Check nearby servers, saved computers, VPN addresses and shared Tailscale devices.",
                    style = MaterialTheme.typography.bodySmall)
            }
            val savedIds = manual.map { it.id }.toSet()
            val known = manual + devices.filter { it.id !in savedIds }
            val addresses = known.map { it.address }.toSet()
            val hosts = known + routes.filter { it.address !in addresses }
            for (source in VpnSource.entries) {
                val section = hosts.filter { it.source == source }
                if (section.isEmpty()) continue
                item {
                    Text(if (source == VpnSource.Tunnel) "VPN Host Routes" else source.name,
                        style = MaterialTheme.typography.titleMedium)
                }
                items(section, key = { it.id }) { host ->
                    Card(Modifier.fillMaxWidth().tvFocusHighlight().clickable { onPick(host.profile(profiles)) }) {
                        Row(Modifier.fillMaxWidth().padding(12.dp)) {
                            Column(Modifier.weight(1f)) {
                                Text(host.name)
                                if (host.address != host.name) Text(host.address, style = MaterialTheme.typography.bodySmall)
                            }
                            if (host.id in savedIds) {
                                IconButton(onClick = {
                                    manual = manual.filterNot { it.id == host.id }
                                    store.save(manual)
                                }) { Icon(Icons.Default.Delete, "Remove address") }
                            }
                        }
                    }
                }
            }
            item {
                AddVpnHosts { additions ->
                    manual = (manual + additions).distinctBy { it.id }
                    store.save(manual)
                }
            }
            item {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Tailscale", style = MaterialTheme.typography.titleMedium)
                    if (!setup && !configured) {
                        OutlinedButton(onClick = {
                            val pkg = "com.tailscale.ipn"
                            val pm = context.packageManager
                            val intent = pm.getLeanbackLaunchIntentForPackage(pkg)
                                ?: pm.getLaunchIntentForPackage(pkg)
                                ?: Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=" + pkg))
                            if (runCatching { context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isFailure) {
                                error = "Open Tailscale on this device to sign in."
                            }
                        }) { Text("Open Tailscale to Sign In") }
                        Text("Sign in inside Tailscale. To share the device list, set up the directory separately.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                    when {
                        loading -> LinearProgressIndicator()
                        configured -> {
                            if (devices.isEmpty() && error == null) Text("No authorized devices found.")
                            Button(onClick = { refresh++ }) { Text("Refresh Devices") }
                            TextButton(onClick = {
                                if (runCatching { credentials.forgetDirectory() }.isSuccess) {
                                    devices = emptyList()
                                    configured = false
                                    error = null
                                } else error = "Couldn’t clear this device’s secure storage."
                            }) { Text("Forget Directory") }
                        }
                        setup -> {
                            Text("Use a dedicated Tailscale OAuth client with only devices:core:read. It’s stored using Android Keystore. The home screen refreshes online devices when opened.")
                            OutlinedTextField(clientId, { clientId = it }, label = { Text("Client ID") },
                                modifier = Modifier.fillMaxWidth().fieldNavigation(), singleLine = true)
                            OutlinedTextField(secret, { secret = it }, label = { Text("Client Secret") },
                                modifier = Modifier.fillMaxWidth().fieldNavigation(), singleLine = true,
                                visualTransformation = PasswordVisualTransformation(),
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
                            Button(onClick = {
                                login = clientId.trim() to secret.trim()
                                secret = ""
                                refresh++
                            }, enabled = clientId.isNotBlank() && secret.isNotBlank()) { Text("Load Devices") }
                            TextButton(onClick = {
                                setup = false
                                secret = ""
                                clientId = ""
                                error = null
                            }) { Text("Cancel") }
                        }
                        else -> Button(onClick = { setup = true }) { Text("Advanced · OAuth Client") }
                    }
                    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                }
            }
        }
    }
}

@Composable
private fun VncResults(targets: List<VpnServerCheck>, padding: PaddingValues, sourceStatus: String,
                       onDismiss: () -> Unit, onPick: (ServerProfile) -> Unit) {
    var checked by remember(targets) { mutableIntStateOf(0) }
    val matches = remember(targets) { mutableStateListOf<VpnServerCheck>() }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_STOP) onDismiss() }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(targets) {
        // The iterator and Compose state stay on Main. Only socket work moves to IO.
        val pending = targets.iterator()
        repeat(minOf(4, targets.size)) {
            launch {
                while (pending.hasNext()) {
                    val target = pending.next()
                    if (target.responds()) matches.add(target)
                    checked++
                }
            }
        }
    }
    LazyColumn(Modifier.fillMaxSize().padding(padding), contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            when {
                checked < targets.size -> {
                    LinearProgressIndicator(progress = { checked.toFloat() / targets.size })
                    Text("Checked $checked of ${targets.size}")
                }
                targets.isEmpty() -> Text("No nearby VNC servers advertised and no remote addresses to check.")
                matches.isEmpty() -> Text("Checked $checked. No VNC servers responded. Check your VPN and the saved ports.")
                else -> Text("Found ${matches.size} of $checked. Select a server to review its settings.")
            }
            Button(onClick = onDismiss) {
                Text(if (checked < targets.size) "Cancel Search" else "Show All Devices")
            }
            Text(sourceStatus, style = MaterialTheme.typography.bodySmall)
        }
        items(matches, key = { it.id }) { match ->
            Card(Modifier.fillMaxWidth().tvFocusHighlight().clickable { onPick(match.profile) }) {
                Column(Modifier.padding(12.dp)) {
                    Text(match.host.name)
                    if (match.host.address != match.host.name) Text(match.host.address)
                    Text("${match.host.source} · VNC · ${match.profile.port}", style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun AddVpnHosts(onAdd: (List<VpnHost>) -> Unit) {
    var source by remember { mutableStateOf(VpnSource.WireGuard) }
    var text by remember { mutableStateOf("") }
    var invalid by remember { mutableStateOf(false) }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("Add VPN Devices", style = MaterialTheme.typography.titleMedium)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(VpnSource.Tailscale, VpnSource.WireGuard).forEach {
                FilterChip(source == it, onClick = { source = it }, label = { Text(it.name) })
            }
        }
        OutlinedTextField(text, { text = it; invalid = false }, label = { Text("Hostname or IP") },
            modifier = Modifier.fillMaxWidth().fieldNavigation(), isError = invalid, singleLine = true)
        Text("Separate hosts with commas. Use tunnel addresses, including /32 or /128, or DNS names. Never enter a VPN configuration or private key.",
            style = MaterialTheme.typography.bodySmall)
        if (invalid) Text("Check the addresses. Enter up to 100 individual hosts without subnets or ports.",
            color = MaterialTheme.colorScheme.error)
        Button(onClick = {
            val parsed = runCatching { VpnHost.parse(text, source) }.getOrNull()
            if (parsed != null) {
                onAdd(parsed)
                text = ""
            } else invalid = true
        }, enabled = text.isNotBlank()) { Text("Add Addresses") }
    }
}
