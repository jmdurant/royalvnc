package com.example.royalvncandroidtest

import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import com.royalapps.royalvnc.*
import java.lang.ref.WeakReference

class VncSession(
    val profile: ServerProfile,
    private val settings: ConnectionSettings,
    private val credentialStore: CredentialStore,
    private val onDisconnected: (String?) -> Unit
) : VncLoggerDelegate, VncConnectionDelegate {

    private val hostname = profile.hostname
    private val port = profile.port
    private var channel: SecureChannel? = null
    private var retryIndex = 0
    private var established = false
    private var stopping = false
    private val retry = Runnable { if (!closed && !stopping) connect() }

    val framebufferImage = mutableStateOf<ImageBitmap?>(null)
    val cursorImage = mutableStateOf<ImageBitmap?>(null)
    val isConnected = mutableStateOf(false)
    val statusText = mutableStateOf("Connecting...")
    val needsUsername = mutableStateOf(false)
    val showCredentialPrompt = mutableStateOf(false)
    val framebufferWidth = mutableStateOf(0)
    val framebufferHeight = mutableStateOf(0)
    val cursorX = mutableStateOf(0f)
    val cursorY = mutableStateOf(0f)

    private val logTag = "RVNC"
    private val mainHandler = Handler(Looper.getMainLooper())
    private val logger = VncLogger(WeakReference(this))
    private var vncSettings: VncSettings? = null
    @Volatile private var connection: VncConnection? = null
    @Volatile private var pixelBuffer: VncPixelBuffer? = null
    private var pendingAuthRequest: VncAuthenticationRequest? = null
    private var closed = false
    private val credentials = SessionCredentials(
        save = { username, password -> credentialStore.saveCredentials(hostname, port, username, password) },
        delete = { credentialStore.deleteCredentials(hostname, port) }
    )

    fun connect() {
        check(!closed) { "Session is closed" }
        statusText.value = "Connecting · ${profile.transport.label}"
        if (profile.transport == Transport.PLAIN) {
            startNative(null)
            return
        }
        val secure = try { SecureChannel() } catch (_: java.io.IOException) {
            finish("Unable to create secure channel")
            return
        }
        channel = secure
        kotlin.concurrent.thread(name = "VNC TLS setup", isDaemon = true) {
            val result = runCatching { secure.start(hostname, port, profile.transport) }
            mainHandler.post {
                if (closed || channel !== secure) return@post
                result.fold(onSuccess = { socket ->
                    startNative(secure)
                    if (!closed && channel === secure) secure.forward(socket)
                }, onFailure = { error ->
                    secure.close()
                    channel = null
                    when (error) {
                        is javax.net.ssl.SSLException -> finish("TLS verification or handshake failed")
                        is java.net.ProtocolException -> finish(error.message)
                        else -> finish("Could not reach the encrypted server", retryable = error is java.io.IOException)
                    }
                })
            }
        }
    }

    private fun finish(message: String?, retryable: Boolean = false) {
        val delay = reconnectDelay(retryIndex, established, retryable, settings.reconnect && !stopping)
        if (delay != null) {
            retryIndex++
            statusText.value = "Retrying in ${delay}s · Back to cancel"
            mainHandler.postDelayed(retry, delay * 1000L)
        } else {
            close()
            onDisconnected(message)
        }
    }

    private fun startNative(secure: SecureChannel?) {
        credentials.load(credentialStore.loadCredentials(hostname, port))

        val encodings = settings.frameEncodings.toTypedArray()

        val vncSettings = VncSettings(
            false,
            hostname,
            port.toShort(),
            settings.isShared,
            settings.isScalingEnabled,
            false,
            if (profile.viewOnly) VncInputMode.NONE else VncInputMode.FORWARDKEYBOARDSHORTCUTSIFNOTINUSELOCALLY,
            !profile.viewOnly && settings.isClipboardRedirectionEnabled,
            settings.colorDepth,
            if (encodings.isNotEmpty()) encodings else null
        )

        this.vncSettings = vncSettings

        if (secure != null) {
            try {
                vncSettings.useSecureChannel(secure.nativeFd, profile.transport == Transport.VENCRYPT)
            } catch (_: IllegalStateException) {
                finish("Unable to attach secure channel")
                return
            }
        }
        val connection = VncConnection(vncSettings, logger)
        this.connection = connection

        connection.setDelegate(WeakReference(this))
        connection.connect()
    }

    fun disconnect() {
        if (closed || stopping) return
        stopping = true
        cancelAuthentication()
        connection?.disconnect() ?: finish(null)
    }

    fun submitCredentials(username: String, password: String) {
        val request = pendingAuthRequest ?: return
        pendingAuthRequest = null
        showCredentialPrompt.value = false
        credentials.submit(username, password)
        if (request.requiresUsername) {
            request.completeWithUsernameAndPassword(username, password)
        } else {
            request.completeWithPassword(password)
        }
    }

    fun cancelAuthentication() {
        val request = pendingAuthRequest
        pendingAuthRequest = null
        if (request != null) stopping = true
        request?.cancel()
        credentials.clear()
        showCredentialPrompt.value = false
    }

    fun wheel(direction: VncMouseWheel) {
        if (!profile.viewOnly && isConnected.value) {
            connection?.mouseWheel(direction, cursorX.value.toInt().toShort(), cursorY.value.toInt().toShort(), 1)
        }
    }

    fun mouseMove(x: Short, y: Short) {
        if (profile.viewOnly || !isConnected.value) return
        cursorX.value = x.toUShort().toFloat()
        cursorY.value = y.toUShort().toFloat()
        connection?.mouseMove(x, y)
    }

    fun mouseDown(button: VncMouseButton, x: Short, y: Short) {
        if (profile.viewOnly || !isConnected.value) return
        connection?.mouseDown(button, x, y)
    }

    fun mouseUp(button: VncMouseButton, x: Short, y: Short) {
        if (profile.viewOnly || !isConnected.value) return
        connection?.mouseUp(button, x, y)
    }

    fun click(button: VncMouseButton, x: Short, y: Short) {
        if (profile.viewOnly || !isConnected.value) return
        mouseMove(x, y)
        mouseDown(button, x, y)
        mouseUp(button, x, y)
    }

    fun keyDown(key: Int) {
        if (profile.viewOnly || !isConnected.value) return
        connection?.keyDown(key)
    }

    fun keyUp(key: Int) {
        if (profile.viewOnly || !isConnected.value) return
        connection?.keyUp(key)
    }

    fun sendKey(key: Int) {
        if (profile.viewOnly || !isConnected.value) return
        connection?.keyDown(key)
        connection?.keyUp(key)
    }

    fun close() {
        if (closed) return
        closed = true
        mainHandler.removeCallbacks(retry)
        channel?.close()
        channel = null
        cancelAuthentication()
        connection?.setDelegate(null)
        connection?.close()
        connection = null
        vncSettings?.close()
        vncSettings = null
        logger.close()
    }

    // VncLoggerDelegate
    override fun log(logger: VncLogger, logLevel: VncLogLevel, message: String) {
        when (logLevel) {
            VncLogLevel.INFO -> Log.i(logTag, message)
            VncLogLevel.WARNING -> Log.w(logTag, message)
            VncLogLevel.ERROR -> Log.e(logTag, message)
            VncLogLevel.DEBUG -> Log.d(logTag, message)
        }
    }

    // VncConnectionDelegate
    override fun connectionStateDidChange(
        connection: VncConnection,
        connectionState: VncConnectionState
    ) {
        val status = connectionState.status
        val errorDescription = connectionState.errorDescription
        val shouldDisplay = connectionState.shouldDisplayToUser
        val authenticationError = connectionState.isAuthenticationError
        val retryable = status == VncConnectionStatus.DISCONNECTED && connectionState.retryable

        mainHandler.post {
            if (closed || this.connection !== connection) return@post
            when (status) {
                VncConnectionStatus.CONNECTING -> {
                    statusText.value = "Connecting · ${profile.transport.label}"
                }
                VncConnectionStatus.CONNECTED -> {
                    established = true
                    retryIndex = 0
                    credentials.connected()
                    isConnected.value = true
                    statusText.value = "Connected"
                }
                VncConnectionStatus.DISCONNECTING -> {
                    statusText.value = "Disconnecting..."
                }
                VncConnectionStatus.DISCONNECTED -> {
                    if (authenticationError) credentials.rejected()
                    cancelAuthentication()
                    isConnected.value = false
                    framebufferImage.value = null
                    cursorImage.value = null

                    this.connection?.close()
                    this.connection = null
                    vncSettings?.close()
                    vncSettings = null

                    channel?.close()
                    channel = null
                    pixelBuffer = null
                    framebufferWidth.value = 0
                    framebufferHeight.value = 0
                    finish(if (shouldDisplay && !stopping) errorDescription else null, retryable && !authenticationError)
                }
            }
        }
    }

    override fun authenticate(
        connection: VncConnection,
        authenticationRequest: VncAuthenticationRequest
    ) {
        mainHandler.post {
            if (closed || this.connection !== connection) {
                authenticationRequest.cancel()
                return@post
            }
            credentials.takeSaved()?.let { (username, password) ->
                if (authenticationRequest.requiresUsername) {
                    authenticationRequest.completeWithUsernameAndPassword(username, password)
                } else {
                    authenticationRequest.completeWithPassword(password)
                }
                return@post
            }
            // A repeated challenge must allow correction rather than replaying a rejected pair.
            credentials.rejected()
            pendingAuthRequest?.cancel()
            needsUsername.value = authenticationRequest.requiresUsername
            pendingAuthRequest = authenticationRequest
            showCredentialPrompt.value = true
        }
    }

    override fun didCreateFramebuffer(
        connection: VncConnection,
        framebuffer: VncFramebuffer
    ) {
        if (this.connection !== connection) return
        pixelBuffer = VncPixelBuffer(framebuffer)
        val w = framebuffer.width.toUShort().toInt()
        val h = framebuffer.height.toUShort().toInt()
        mainHandler.post {
            if (closed || this.connection !== connection) return@post
            framebufferWidth.value = w
            framebufferHeight.value = h
            cursorX.value = w / 2f
            cursorY.value = h / 2f
        }
    }

    override fun didResizeFramebuffer(
        connection: VncConnection,
        framebuffer: VncFramebuffer
    ) {
        if (this.connection !== connection) return
        pixelBuffer = VncPixelBuffer(framebuffer)
        val w = framebuffer.width.toUShort().toInt()
        val h = framebuffer.height.toUShort().toInt()
        mainHandler.post {
            if (closed || this.connection !== connection) return@post
            framebufferWidth.value = w
            framebufferHeight.value = h
        }
    }

    override fun didUpdateFramebuffer(
        connection: VncConnection,
        framebuffer: VncFramebuffer,
        x: Short,
        y: Short,
        width: Short,
        height: Short
    ) {
        pixelBuffer?.let {
            val bitmap = it.getBitmap(framebuffer)
            val imageBitmap = bitmap.asImageBitmap()
            mainHandler.post {
                if (closed || this.connection !== connection) return@post
                framebufferImage.value = imageBitmap
            }
        }
    }

    override fun didUpdateCursor(
        connection: VncConnection,
        cursor: VncCursor
    ) {
        if (cursor.empty) {
            mainHandler.post {
                if (closed || this.connection !== connection) return@post
                cursorImage.value = null
            }
        } else {
            val bitmap = cursor.getBitmap()
            val imageBitmap = bitmap.asImageBitmap()
            mainHandler.post {
                if (closed || this.connection !== connection) return@post
                cursorImage.value = imageBitmap
            }
        }
    }
}

internal fun reconnectDelay(index: Int, established: Boolean, retryable: Boolean, enabled: Boolean): Int? =
    if (established && retryable && enabled && index in 0..2) 2 shl index else null
