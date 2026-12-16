package com.example.royalvncandroidtest

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.graphicsLayer
import com.royalapps.royalvnc.VncMouseWheel
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.*
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.royalapps.royalvnc.VncMouseButton
import com.royalapps.royalvnc.X11KeySymbol

private enum class Mode { Pointer, Scroll, Pan }

@Composable
fun TvSessionScreen(
    session: VncSession,
    settings: ConnectionSettings,
) {
    val framebuffer by session.framebufferImage
    val cursor by session.cursorImage
    val isConnected by session.isConnected
    val statusText by session.statusText
    val fbWidth by session.framebufferWidth
    val fbHeight by session.framebufferHeight
    val showCredentialPrompt by session.showCredentialPrompt
    val cursorX by session.cursorX
    val cursorY by session.cursorY

    var showActions by remember { mutableStateOf(false) }
    var showTextInput by remember { mutableStateOf(false) }
    var viewSize by remember { mutableStateOf(IntSize.Zero) }
    val focusRequester = remember { FocusRequester() }
    val cursorSpeed = settings.cursorSpeed

    val readOnly = session.profile.viewOnly
    val ready = framebuffer != null && isConnected && fbWidth > 0 && fbHeight > 0
    var mode by remember { mutableStateOf(if (readOnly) Mode.Pan else Mode.Pointer) }
    var zoom by remember { mutableFloatStateOf(1f) }
    var pan by remember { mutableStateOf(Offset.Zero) }
    var dragging by remember { mutableStateOf(false) }
    val fit = if (ready && viewSize.width > 0 && viewSize.height > 0) {
        minOf(viewSize.width.toFloat() / fbWidth, viewSize.height.toFloat() / fbHeight)
    } else 1f
    val displayScale = fit * zoom
    fun clamp(offset: Offset): Offset {
        val limitX = maxOf(0f, (fbWidth * displayScale - viewSize.width) / 2)
        val limitY = maxOf(0f, (fbHeight * displayScale - viewSize.height) / 2)
        return Offset(offset.x.coerceIn(-limitX, limitX), offset.y.coerceIn(-limitY, limitY))
    }
    val shift = clamp(pan)
    val origin = Offset((viewSize.width - fbWidth * displayScale) / 2,
                        (viewSize.height - fbHeight * displayScale) / 2) + shift
    fun offsetToVnc(offset: Offset): Pair<Short, Short>? {
        if (!ready || readOnly || showActions || showTextInput) return null
        val point = (offset - origin) / displayScale
        if (point.x < 0 || point.y < 0 || point.x >= fbWidth || point.y >= fbHeight) return null
        return point.x.toInt().toShort() to point.y.toInt().toShort()
    }

    fun releaseDrag() {
        if (dragging) session.mouseUp(VncMouseButton.LEFT, cursorX.toInt().toShort(), cursorY.toInt().toShort())
        dragging = false
    }
    fun actions() {
        releaseDrag()
        showActions = true
    }
    BackHandler(enabled = !showActions && !showTextInput && !showCredentialPrompt) {
        if (ready) actions() else session.disconnect()
    }
    LaunchedEffect(ready, showActions, showTextInput, showCredentialPrompt) {
        if (!ready) {
            dragging = false
            showActions = false
            showTextInput = false
        }
        if (!showActions && !showTextInput && !showCredentialPrompt) focusRequester.requestFocus()
    }
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    DisposableEffect(session, lifecycle) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, event ->
            if (event == androidx.lifecycle.Lifecycle.Event.ON_PAUSE) releaseDrag()
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            releaseDrag()
        }
    }

    fun move(dx: Int, dy: Int) {
        when (mode) {
            Mode.Pan -> pan = clamp(shift - Offset(dx * 72f, dy * 72f))
            Mode.Scroll -> session.wheel(when {
                dx < 0 -> VncMouseWheel.LEFT
                dx > 0 -> VncMouseWheel.RIGHT
                dy < 0 -> VncMouseWheel.UP
                else -> VncMouseWheel.DOWN
            })
            Mode.Pointer -> {
                val x = (cursorX.toInt() + dx * cursorSpeed).coerceIn(0, fbWidth - 1)
                val y = (cursorY.toInt() + dy * cursorSpeed).coerceIn(0, fbHeight - 1)
                val point = origin + Offset(x * displayScale, y * displayScale)
                val offX = point.x - viewSize.width / 2f
                val offY = point.y - viewSize.height / 2f
                val limitX = viewSize.width * 0.12f
                val limitY = viewSize.height * 0.12f
                val excessX = offX - offX.coerceIn(-limitX, limitX)
                val excessY = offY - offY.coerceIn(-limitY, limitY)
                if (excessX != 0f || excessY != 0f) {
                    pan = clamp(shift - Offset(excessX, excessY))
                }
                session.mouseMove(x.toShort(), y.toShort())
            }
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black)
            .onSizeChanged { viewSize = it }
            .focusRequester(focusRequester)
            .clipToBounds()
            .onPreviewKeyEvent { event ->
                if (!ready || showActions || showTextInput || showCredentialPrompt ||
                    event.key == Key.Back || event.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                val x = cursorX.toInt().toShort()
                val y = cursorY.toInt().toShort()
                when (event.key) {
                    Key.DirectionUp -> move(0, -1)
                    Key.DirectionDown -> move(0, 1)
                    Key.DirectionLeft -> move(-1, 0)
                    Key.DirectionRight -> move(1, 0)
                    Key.Menu, Key.MediaPlayPause, Key.ButtonY -> actions()
                    Key.DirectionCenter, Key.Enter, Key.ButtonA -> {
                        if (event.key == Key.Enter && event.nativeKeyEvent.device?.isVirtual == false &&
                            event.nativeKeyEvent.device?.keyboardType == android.view.InputDevice.KEYBOARD_TYPE_ALPHABETIC) {
                            session.sendKey(X11KeySymbol.XK_Return)
                            return@onPreviewKeyEvent true
                        }
                        if (event.nativeKeyEvent.repeatCount == 0) {
                            if (dragging) releaseDrag()
                            else if (mode == Mode.Pointer) session.click(VncMouseButton.LEFT, x, y)
                            else actions()
                        }
                    }
                    Key.ButtonB -> session.click(VncMouseButton.RIGHT, x, y)
                    Key.ButtonX, Key.Escape -> session.sendKey(X11KeySymbol.XK_Escape)
                    Key.Backspace -> session.sendKey(X11KeySymbol.XK_BackSpace)
                    Key.Tab -> session.sendKey(X11KeySymbol.XK_Tab)
                    else -> {
                        val code = event.nativeKeyEvent.unicodeChar
                        if (code < 32) return@onPreviewKeyEvent false
                        session.sendKey(keysym(code))
                    }
                }
                true
            }
            .focusable()
            // Pointer-remote / touchscreen support (additive to D-pad): tap =
            // left click, double-tap = double click, long-press = right click.
            .pointerInput(fbWidth, fbHeight, viewSize, origin, zoom, ready, showActions, showTextInput) {
                detectTapGestures(
                    onTap = { offset ->
                        offsetToVnc(offset)?.let { (x, y) ->
                            session.click(VncMouseButton.LEFT, x, y)
                        }
                    },
                    onDoubleTap = { offset ->
                        offsetToVnc(offset)?.let { (x, y) ->
                            session.click(VncMouseButton.LEFT, x, y)
                            session.click(VncMouseButton.LEFT, x, y)
                        }
                    },
                    onLongPress = { offset ->
                        offsetToVnc(offset)?.let { (x, y) ->
                            session.click(VncMouseButton.RIGHT, x, y)
                        }
                    }
                )
            }
            // Hover-to-move: any pointer movement (with or without a button held)
            // repositions the remote cursor, like a trackpad/air-mouse.
            .pointerInput(fbWidth, fbHeight, viewSize, origin, zoom, ready, showActions, showTextInput) {
                awaitPointerEventScope {
                    while (true) {
                        val event = awaitPointerEvent()
                        if (event.type == PointerEventType.Scroll && ready && !showActions && !showTextInput) {
                            val delta = event.changes.first().scrollDelta
                            if (delta.y != 0f) session.wheel(if (delta.y > 0) VncMouseWheel.DOWN else VncMouseWheel.UP)
                            if (delta.x != 0f) session.wheel(if (delta.x > 0) VncMouseWheel.RIGHT else VncMouseWheel.LEFT)
                        }
                        if (event.type == PointerEventType.Move) {
                            event.changes.firstOrNull()?.position?.let { pos ->
                                offsetToVnc(pos)?.let { (x, y) ->
                                    session.mouseMove(x, y)
                                }
                            }
                        }
                    }
                }
            }
    ) {
        if (ready) {
            // Framebuffer display
            Image(
                bitmap = framebuffer!!,
                contentDescription = "Remote Screen",
                contentScale = ContentScale.Fit,
                alignment = Alignment.Center,
                modifier = Modifier.fillMaxSize().graphicsLayer {
                    scaleX = zoom
                    scaleY = zoom
                    translationX = shift.x
                    translationY = shift.y
                }
            )
            if (!readOnly) {
                val position = Modifier.offset {
                    IntOffset((origin.x + cursorX * displayScale).toInt(),
                              (origin.y + cursorY * displayScale).toInt())
                }
                val bitmap = cursor
                if (bitmap != null) {
                    Image(bitmap = bitmap, contentDescription = "Cursor", modifier = position)
                } else {
                    Canvas(position.size(12.dp)) {
                        drawCircle(Color.Black, radius = size.width / 2, center = Offset.Zero)
                        drawCircle(Color.White, radius = size.width / 3, center = Offset.Zero)
                    }
                }
            }

            // Controls hint at bottom
            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(bottom = 24.dp)
            ) {
                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = Color.Black.copy(alpha = 0.6f)
                ) {
                    Text(
                        when {
                            readOnly -> "View Only · Pan · Back for controls"
                            dragging -> "Dragging · Select to release"
                            mode == Mode.Pointer -> "D-pad to move · Select to click · Back for controls"
                            else -> "$mode · Select for controls"
                        },
                        color = Color.White.copy(alpha = 0.7f),
                        fontSize = 14.sp,
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
                    )
                }
            }
        } else {
            // Loading state
            Column(
                modifier = Modifier.fillMaxSize(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                CircularProgressIndicator(color = Color.White)
                Spacer(Modifier.height(16.dp))
                Text(statusText, color = Color.White)
            }
        }
    }

    // Credential prompt dialog
    if (showCredentialPrompt) {
        var username by remember { mutableStateOf("") }
        var password by remember { mutableStateOf("") }

        AlertDialog(
            onDismissRequest = { session.cancelAuthentication() },
            title = { Text("Authentication Required") },
            text = {
                Column {
                    if (session.needsUsername.value) {
                        OutlinedTextField(
                            value = username,
                            onValueChange = { username = it },
                            label = { Text("Username") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth().fieldNavigation()
                        )
                        Spacer(Modifier.height(8.dp))
                    }
                    OutlinedTextField(
                        value = password,
                        onValueChange = { password = it },
                        label = { Text("Password") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().fieldNavigation(),
                        visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation()
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = { session.submitCredentials(username, password) }) {
                    Text("Login")
                }
            },
            dismissButton = {
                TextButton(onClick = { session.cancelAuthentication() }) {
                    Text("Cancel")
                }
            }
        )
    }

    if (showActions && ready) {
        val x = cursorX.toInt().toShort()
        val y = cursorY.toInt().toShort()
        fun done(action: () -> Unit) {
            action()
            showActions = false
        }
        fun resize(next: Float) {
            val target = next.coerceIn(1f, 5f)
            val anchor = if (mode == Mode.Pointer) {
                Offset((cursorX - fbWidth / 2f) * fit, (cursorY - fbHeight / 2f) * fit)
            } else Offset.Zero
            pan = if (target == 1f) Offset.Zero else shift * (target / zoom) + anchor * (zoom - target)
            zoom = target
        }
        AlertDialog(
            onDismissRequest = { showActions = false },
            title = { Text("Controls · ${session.profile.transport.label}") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    if (!readOnly) {
                        TvActionButton("Pointer") { done { mode = Mode.Pointer } }
                        TvActionButton("Scroll") { done { mode = Mode.Scroll } }
                    }
                    TvActionButton("Pan") { done { mode = Mode.Pan } }
                    TvActionButton("Zoom In") { done { resize(zoom * 1.5f) } }
                    TvActionButton("Zoom Out") { done { resize(zoom / 1.5f) } }
                    TvActionButton("Fit Screen") { done { resize(1f) } }
                    if (!readOnly) {
                        TvActionButton("Type Text…") { done { showTextInput = true } }
                        TvActionButton("Right Click") { done { session.click(VncMouseButton.RIGHT, x, y) } }
                        TvActionButton("Double Click") { done { repeat(2) { session.click(VncMouseButton.LEFT, x, y) } } }
                        TvActionButton("Drag") { done {
                            mode = Mode.Pointer
                            dragging = true
                            session.mouseDown(VncMouseButton.LEFT, x, y)
                        } }
                        for ((name, key) in listOf("Escape" to X11KeySymbol.XK_Escape, "Return" to X11KeySymbol.XK_Return,
                            "Tab" to X11KeySymbol.XK_Tab, "Backspace" to X11KeySymbol.XK_BackSpace,
                            "Delete" to X11KeySymbol.XK_Delete, "Space" to X11KeySymbol.XK_space)) {
                            TvActionButton(name) { done { session.sendKey(key) } }
                        }
                        TvActionButton("Ctrl+Alt+Del") { done {
                            session.keyDown(X11KeySymbol.XK_Control_L)
                            session.keyDown(X11KeySymbol.XK_Alt_L)
                            session.sendKey(X11KeySymbol.XK_Delete)
                            session.keyUp(X11KeySymbol.XK_Alt_L)
                            session.keyUp(X11KeySymbol.XK_Control_L)
                        } }
                    }
                }
            },
            dismissButton = {
                TextButton(onClick = { session.disconnect() }, modifier = Modifier.tvFocusHighlight()) { Text("Disconnect") }
            },
            confirmButton = {
                TextButton(onClick = { showActions = false }, modifier = Modifier.tvFocusHighlight()) { Text("Resume") }
            }
        )
    }

    // Text input dialog — focusing the field brings up the Android TV
    // on-screen keyboard so arbitrary text can be sent to the remote.
    if (showTextInput) {
        var inputText by remember { mutableStateOf("") }
        val textFocusRequester = remember { FocusRequester() }

        LaunchedEffect(Unit) {
            try { textFocusRequester.requestFocus() } catch (_: Exception) {}
        }

        fun dismissTextInput() {
            showTextInput = false
            try { focusRequester.requestFocus() } catch (_: Exception) {}
        }

        AlertDialog(
            onDismissRequest = { dismissTextInput() },
            title = { Text("Type Text") },
            text = {
                Column {
                    Text(
                        "Enter text to send to the remote computer.",
                        fontSize = 14.sp
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = inputText,
                        onValueChange = { inputText = it },
                        label = { Text("Text") },
                        singleLine = true,
                        modifier = Modifier
                            .fillMaxWidth()
                            .focusRequester(textFocusRequester)
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    inputText.codePoints().forEach { session.sendKey(keysym(it)) }
                    dismissTextInput()
                }) {
                    Text("Send")
                }
            },
            dismissButton = {
                TextButton(onClick = { dismissTextInput() }) {
                    Text("Cancel")
                }
            }
        )
    }


}

private fun keysym(code: Int): Int = when (code) {
    10, 13 -> X11KeySymbol.XK_Return
    9 -> X11KeySymbol.XK_Tab
    in 32..126, in 160..255 -> code
    else -> code or 0x01000000
}

@Composable
private fun TvActionButton(
    label: String,
    onClick: () -> Unit
) {
    Button(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth().tvFocusHighlight()
    ) {
        Text(label)
    }
}
