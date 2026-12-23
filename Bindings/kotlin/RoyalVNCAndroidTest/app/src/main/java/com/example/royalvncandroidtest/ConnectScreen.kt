package com.example.royalvncandroidtest

import androidx.compose.foundation.border
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.input.key.*
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import kotlinx.coroutines.launch
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.StateFlow

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConnectScreen(
    discoveredServers: StateFlow<List<DiscoveredServer>>,
    profileStore: ProfileStore,
    onConnect: (ServerProfile) -> Unit,
    onSettings: () -> Unit
) {
    val servers by discoveredServers.collectAsState()
    var profiles by remember { mutableStateOf(profileStore.loadProfiles()) }

    var hostname by remember { mutableStateOf("") }
    var port by remember { mutableStateOf("5900") }
    var showAddProfile by remember { mutableStateOf(false) }
    var transport by remember { mutableStateOf(Transport.PLAIN) }
    var viewOnly by remember { mutableStateOf(false) }
    var showVpn by remember { mutableStateOf(false) }
    val list = androidx.compose.foundation.lazy.rememberLazyListState()
    val scope = rememberCoroutineScope()
    var editing by remember { mutableStateOf<ServerProfile?>(null) }
    var draftTransport by remember { mutableStateOf(Transport.PLAIN) }
    var draftViewOnly by remember { mutableStateOf(false) }
    var profileName by remember { mutableStateOf("") }
    var profileHost by remember { mutableStateOf("") }
    var profilePort by remember { mutableStateOf("5900") }

    var searchOnOpen by remember { mutableStateOf(false) }
    fun reviewVpnProfile(profile: ServerProfile) {
        hostname = profile.hostname
        port = profile.port.toString()
        transport = profile.transport
        viewOnly = profile.viewOnly
        showVpn = false
        scope.launch { list.scrollToItem(0) }
    }
    if (showVpn) {
        VpnDevicesScreen(searchOnOpen, profiles, servers, onBack = { showVpn = false }, onPick = ::reviewVpnProfile)
        return
    }
    val online = rememberOnlineTailscale()

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("DesktopOnDemand") },
                actions = {
                    IconButton(onClick = onSettings) {
                        Icon(Icons.Default.Settings, contentDescription = "Settings")
                    }
                }
            )
        },
        floatingActionButton = {
            FloatingActionButton(onClick = {
                editing = null
                profileName = ""
                draftTransport = transport
                draftViewOnly = viewOnly
                profileHost = hostname
                profilePort = port
                showAddProfile = true
            }) {
                Icon(Icons.Default.Add, contentDescription = "Save Profile")
            }
        }
    ) { padding ->
        LazyColumn(
            state = list,
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            // Quick Connect
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text("Quick Connect", style = MaterialTheme.typography.titleMedium)
                        Spacer(Modifier.height(8.dp))
                        OutlinedTextField(
                            value = hostname,
                            onValueChange = { hostname = it },
                            label = { Text("Hostname or IP") },
                            modifier = Modifier.fillMaxWidth().fieldNavigation(),
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
                            singleLine = true
                        )
                        Spacer(Modifier.height(8.dp))
                        OutlinedTextField(
                            value = port,
                            onValueChange = { port = it },
                            label = { Text("Port") },
                            modifier = Modifier.fillMaxWidth().fieldNavigation(),
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
                            singleLine = true
                        )
                        Spacer(Modifier.height(12.dp))
                        SessionChoices(transport, viewOnly, { transport = it }, { viewOnly = it })
                        val number = validPort(port)
                        if (number == null) Text("Enter a port from 1 to 65535.")
                        Button(
                            onClick = {
                                if (number != null) onConnect(ServerProfile(
                                    name = hostname.trim(), hostname = hostname.trim(), port = number,
                                    transport = transport, viewOnly = viewOnly
                                ))
                            },
                            modifier = Modifier.fillMaxWidth().tvFocusHighlight(),
                            enabled = hostname.isNotBlank() && number != null
                        ) { Text("Connect") }
                    }
                }
            }

            item {
                Button(
                    onClick = { searchOnOpen = true; showVpn = true },
                    modifier = Modifier.fillMaxWidth().tvFocusHighlight()
                ) {
                    Icon(Icons.Default.Search, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("Find VNC Servers")
                }
            }
            item {
                OutlinedButton(
                    onClick = { searchOnOpen = false; showVpn = true },
                    modifier = Modifier.fillMaxWidth().tvFocusHighlight()
                ) {
                    Icon(Icons.Default.VpnLock, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("Tailscale Directory")
                }
            }

            if (online.isNotEmpty()) {
                item {
                    Column {
                        Text("Online in Tailscale", style = MaterialTheme.typography.titleMedium)
                        Text("Select to review settings. VNC availability hasn’t been checked.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
                items(online, key = { "vpn:" + it.id }) { host ->
                    Card(Modifier.fillMaxWidth().tvFocusHighlight().clickable { reviewVpnProfile(host.profile(profiles)) }) {
                        Column(Modifier.padding(12.dp)) {
                            Text(host.name)
                            if (host.name != host.address) Text(host.address)
                        }
                    }
                }
            }

            // Discovered Servers
            if (servers.isNotEmpty()) {
                item {
                    Spacer(Modifier.height(8.dp))
                    Text("Nearby Servers", style = MaterialTheme.typography.titleMedium)
                }

                items(servers, key = { it.name }) { server ->
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .tvFocusHighlight()
                            .clickable {
                                hostname = server.hostname
                                port = server.port.toString()
                                val match = profiles.firstOrNull {
                                    it.hostname.equals(hostname, ignoreCase = true) && it.port == server.port
                                }
                                if (match != null) {
                                    transport = match.transport
                                    viewOnly = match.viewOnly
                                }
                                scope.launch { list.scrollToItem(0) }
                            }
                    ) {
                        Row(
                            modifier = Modifier
                                .padding(16.dp)
                                .fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                Icons.Default.Search,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.primary
                            )
                            Spacer(Modifier.width(12.dp))
                            Column(modifier = Modifier.weight(1f)) {
                                Text(server.name, style = MaterialTheme.typography.bodyLarge)
                                Text(
                                    "${server.hostname}:${server.port}",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                    }
                }
            }

            // Saved Profiles
            if (profiles.isNotEmpty()) {
                item {
                    Spacer(Modifier.height(8.dp))
                    Text("Saved Profiles", style = MaterialTheme.typography.titleMedium)
                }

                items(profiles, key = { it.id }) { profile ->
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .tvFocusHighlight()
                            .clickable { onConnect(profile) }
                    ) {
                        Row(
                            modifier = Modifier
                                .padding(16.dp)
                                .fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                Icons.Default.Star,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.primary
                            )
                            Spacer(Modifier.width(12.dp))
                            Column(modifier = Modifier.weight(1f)) {
                                Text(profile.name, style = MaterialTheme.typography.bodyLarge)
                                Text(
                                    "${profile.hostname}:${profile.port} · ${profile.transport.label}" +
                                        if (profile.viewOnly) " · View Only" else "",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            IconButton(onClick = {
                                editing = profile
                                profileName = profile.name
                                profileHost = profile.hostname
                                profilePort = profile.port.toString()
                                draftTransport = profile.transport
                                draftViewOnly = profile.viewOnly
                                showAddProfile = true
                            }) { Icon(Icons.Default.Edit, contentDescription = "Edit") }
                            IconButton(onClick = {
                                profileStore.removeProfile(profile.id)
                                profiles = profileStore.loadProfiles()
                            }) {
                                Icon(
                                    Icons.Default.Delete,
                                    contentDescription = "Delete",
                                    tint = MaterialTheme.colorScheme.error
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    // Add Profile Dialog
    if (showAddProfile) {
        AlertDialog(
            onDismissRequest = { showAddProfile = false },
            title = { Text(if (editing == null) "Save Profile" else "Edit Profile") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    OutlinedTextField(
                        value = profileName,
                        onValueChange = { profileName = it },
                        label = { Text("Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().fieldNavigation()
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = profileHost,
                        onValueChange = { profileHost = it },
                        label = { Text("Hostname or IP") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().fieldNavigation()
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = profilePort,
                        onValueChange = { profilePort = it },
                        label = { Text("Port") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().fieldNavigation()
                    )
                    SessionChoices(draftTransport, draftViewOnly, { draftTransport = it }, { draftViewOnly = it })
                }
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        if (profileName.isNotBlank() && profileHost.isNotBlank()) {
                            profileStore.saveProfile(
                                ServerProfile(
                                    id = editing?.id ?: java.util.UUID.randomUUID().toString(),
                                    name = profileName.trim(),
                                    hostname = profileHost.trim(),
                                    port = validPort(profilePort) ?: return@TextButton,
                                    transport = draftTransport, viewOnly = draftViewOnly
                                )
                            )
                            profiles = profileStore.loadProfiles()
                            profileName = ""
                            profileHost = ""
                            profilePort = "5900"
                            showAddProfile = false
                        }
                    },
                    enabled = profileName.isNotBlank() && profileHost.isNotBlank() && validPort(profilePort) != null
                ) {
                    Text("Save")
                }
            },
            dismissButton = {
                TextButton(onClick = { showAddProfile = false }) {
                    Text("Cancel")
                }
            }
        )
    }
}

/**
 * Draws a primary-colored border around the element while it holds D-pad focus,
 * giving Android TV users a clear indication of the current selection. On touch
 * devices focus is never traversed, so nothing is drawn.
 */
@Composable
internal fun Modifier.tvFocusHighlight(): Modifier {
    var focused by remember { mutableStateOf(false) }
    return this
        .onFocusChanged { focused = it.isFocused }
        .then(
            if (focused) {
                Modifier.border(
                    width = 3.dp,
                    color = MaterialTheme.colorScheme.primary,
                    shape = RoundedCornerShape(12.dp)
                )
            } else {
                Modifier
            }
        )
}

internal fun validPort(text: String): Int? =
    text.takeIf { it.all { c -> c in '0'..'9' } }?.toIntOrNull()?.takeIf { it in 1..65535 }

@Composable
internal fun Modifier.fieldNavigation(): Modifier {
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    return onPreviewKeyEvent {
        val direction = when (it.key) {
            Key.DirectionDown -> FocusDirection.Next
            Key.DirectionUp -> FocusDirection.Previous
            else -> return@onPreviewKeyEvent false
        }
        if (it.type == KeyEventType.KeyDown) {
            keyboard?.hide()
            focus.moveFocus(direction)
        }
        true
    }
}

@Composable
private fun SessionChoices(transport: Transport, viewOnly: Boolean,
                           choose: (Transport) -> Unit, setViewOnly: (Boolean) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
        Box(Modifier.weight(1f)) {
            OutlinedButton(onClick = { expanded = true }, modifier = Modifier.tvFocusHighlight()) {
                Text(transport.label)
            }
            DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                Transport.entries.forEach { option ->
                    DropdownMenuItem(text = { Text(option.label) }, onClick = {
                        choose(option)
                        expanded = false
                    })
                }
            }
        }
        Text("View Only")
        Switch(checked = viewOnly, onCheckedChange = setViewOnly, modifier = Modifier.padding(start = 8.dp))
    }
}
