package com.example.royalvncandroidtest

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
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
internal fun VpnDevicesScreen(searchOnOpen: Boolean, profiles: List<ServerProfile>, nearby: List<DiscoveredServer>,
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
    var searching by remember { mutableStateOf(searchOnOpen) }
    fun findServers() {
        loading = true
        searching = true
        refresh++
    }
    fun back() {
        if (searching) searching = false else onBack()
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
            val result = withContext(Dispatchers.IO) { context.loadTailscaleDevices(auth) }
            if (input != null) {
                withContext(Dispatchers.IO) { credentials.saveDirectoryLogin(auth.first, auth.second) }
            }
            configured = true
            setup = false
            clientId = ""
            devices = result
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
        TopAppBar(title = { Text(if (!searching) "Tailscale Directory" else "VNC Servers") }, navigationIcon = {
            IconButton(onClick = ::back) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
    }) { padding ->
        if (searching) {
            val lifecycle = LocalLifecycleOwner.current.lifecycle
            DisposableEffect(lifecycle) {
                val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_STOP) searching = false }
                lifecycle.addObserver(observer)
                onDispose { lifecycle.removeObserver(observer) }
            }
            if (loading) {
                Column(Modifier.padding(padding).padding(16.dp)) {
                    Text("Finding VNC servers…")
                    LinearProgressIndicator()
                    Button(onClick = ::back) { Text("Cancel Search") }
                }
            } else {
                val targets = remember {
                    VpnServerCheck.targets(devices + manual, profiles, nearby)
                }
                val status = error ?: if (configured) {
                    "Online in Tailscale · ${devices.count { it.directoryOnline == true }}"
                } else "Tailscale Directory hasn’t been set up."
                VncResults(targets, padding, status, onDismiss = ::back, onRetry = ::findServers, onPick = onPick)
            }
            return@Scaffold
        }
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding).imePadding(),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            item {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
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
                            Text("In Tailscale’s admin console, create an OAuth client under Trust credentials. Grant only devices:core:read. Android Keystore protects the saved credentials.")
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
                        else -> {
                            Text("Tailscale’s cloud API supplies this device list. It requires a read-only OAuth client ID and secret. Keep your VPN connected to reach desktops.")
                            Button(onClick = { setup = true }) { Text("Set Up Directory") }
                        }
                    }
                    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                }
            }
            if (configured || manual.isNotEmpty()) {
                item {
                    Button(onClick = ::findServers, enabled = !loading, modifier = Modifier.tvFocusHighlight()) {
                        Text("Find VNC Servers")
                    }
                }
            }
            if (devices.isNotEmpty()) {
                item {
                    Text("Devices · ${devices.size}", style = MaterialTheme.typography.titleMedium)
                    Text("Online status comes from Tailscale. Use Find VNC Servers to check for a VNC response.",
                        style = MaterialTheme.typography.bodySmall)
                }
                items(devices, key = { it.id }) { host ->
                    DeviceRow(host, onClick = { onPick(host.profile(profiles)) })
                }
            }
            if (manual.isNotEmpty()) {
                item { Text("Previously Added", style = MaterialTheme.typography.titleMedium) }
                items(manual, key = { "previous:" + it.id }) { host ->
                    DeviceRow(host, onClick = { onPick(host.profile(profiles)) }, onRemove = {
                        manual = manual - host
                        store.save(manual)
                    })
                }
            }
        }
    }
}

@Composable
private fun DeviceRow(host: VpnHost, onClick: () -> Unit, onRemove: (() -> Unit)? = null) {
    Card(Modifier.fillMaxWidth().tvFocusHighlight().clickable(onClick = onClick)) {
        Row(Modifier.fillMaxWidth().padding(12.dp)) {
            Column(Modifier.weight(1f)) {
                Text(host.name)
                if (host.address != host.name) Text(host.address, style = MaterialTheme.typography.bodySmall)
                host.directoryOnline?.let { Text(if (it) "Online" else "Offline", style = MaterialTheme.typography.bodySmall) }
            }
            if (onRemove != null) {
                IconButton(onClick = onRemove) { Icon(Icons.Default.Delete, "Remove address") }
            }
        }
    }
}

@Composable
private fun VncResults(targets: List<VpnServerCheck>, padding: PaddingValues, sourceStatus: String,
                       onDismiss: () -> Unit, onRetry: () -> Unit, onPick: (ServerProfile) -> Unit) {
    var checked by remember(targets) { mutableIntStateOf(0) }
    val matches = remember(targets) { mutableStateListOf<VpnServerCheck>() }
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
                targets.isEmpty() -> Text("No computers available to check.")
                matches.isEmpty() -> Text("Checked $checked. No VNC servers responded.")
                else -> Text("Found ${matches.size} of $checked. Select a server to review its settings.")
            }
            Button(onClick = onDismiss) {
                Text(if (checked < targets.size) "Cancel Search" else "Tailscale Directory")
            }
            if (checked == targets.size) {
                TextButton(onClick = onRetry) { Text("Search Again") }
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
