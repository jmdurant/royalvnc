package com.example.royalvncandroidtest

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
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun VpnDevicesScreen(onBack: () -> Unit, onPick: (VpnHost) -> Unit) {
    BackHandler(onBack = onBack)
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
        TopAppBar(title = { Text("VPN Devices") }, navigationIcon = {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
    }) { padding ->
        LazyColumn(
            state = list,
            modifier = Modifier.fillMaxSize().padding(padding).imePadding(),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            item {
                Text("Connect your VPN first. Pick a device to review Quick Connect settings. A listed device may not run VNC.")
            }
            val savedIds = manual.map { it.id }.toSet()
            val hosts = manual + devices.filter { it.id !in savedIds }
            for (source in VpnSource.entries) {
                val section = hosts.filter { it.source == source }
                if (section.isEmpty()) continue
                item { Text(source.name, style = MaterialTheme.typography.titleMedium) }
                items(section, key = { it.id }) { host ->
                    Card(Modifier.fillMaxWidth().tvFocusHighlight().clickable { onPick(host) }) {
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
                    Text("Tailscale Directory", style = MaterialTheme.typography.titleMedium)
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
                            Text("Use a dedicated Tailscale OAuth client with only devices:core:read. After verification it’s stored using Android Keystore. The list refreshes when you open VPN Devices.")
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
                        else -> Button(onClick = { setup = true }) { Text("Set Up Tailscale") }
                    }
                    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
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
            VpnSource.entries.forEach {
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
