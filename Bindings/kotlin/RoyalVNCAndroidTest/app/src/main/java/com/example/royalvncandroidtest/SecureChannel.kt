package com.example.royalvncandroidtest

import android.os.ParcelFileDescriptor
import android.system.Os
import android.system.OsConstants
import java.io.Closeable
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.ProtocolException
import java.net.Socket
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory
import kotlin.concurrent.thread

enum class Transport(val label: String) {
    PLAIN("Unencrypted VNC"), TLS("Direct TLS"), VENCRYPT("VeNCrypt")
}

// Negotiate exactly RFB 3.8 / VeNCrypt 0.2 / X509Vnc before the TLS upgrade.
// Do not buffer past the upgrade boundary or accept less secure alternatives.
internal fun negotiateVeNCrypt(input: DataInputStream, output: DataOutputStream) {
    fun expect(ok: Boolean) {
        if (!ok) throw ProtocolException("Expected VeNCrypt 0.2 with X509Vnc")
    }
    val banner = "RFB 003.008\n".toByteArray()
    expect(ByteArray(12).also { input.readFully(it) }.contentEquals(banner))
    output.write(banner)
    val types = ByteArray(input.readUnsignedByte()).also { input.readFully(it) }
    expect(19.toByte() in types)
    output.writeByte(19)
    expect(input.readUnsignedShort() == 2)
    output.writeShort(2)
    expect(input.readUnsignedByte() == 0)
    val subtypes = IntArray(input.readUnsignedByte()) { input.readInt() }
    expect(261 in subtypes)
    output.writeInt(261)
    expect(input.readUnsignedByte() == 1)
}

internal fun Socket.startVerifiedTls(host: String, port: Int): SSLSocket {
    val factory = SSLSocketFactory.getDefault() as SSLSocketFactory
    val tls = factory.createSocket(this, host, port, true) as SSLSocket
    tls.sslParameters = tls.sslParameters.apply { endpointIdentificationAlgorithm = "HTTPS" }
    tls.startHandshake()
    return tls
}

/** Only the two process-private socket endpoints can access decrypted bytes. */
internal class SecureChannel : Closeable {
    private val raw = Socket()
    private val closed = AtomicBoolean()
    private val pair = ParcelFileDescriptor.createSocketPair()
    private val bridge = pair[1].fileDescriptor
    val nativeFd get() = pair[0].fd

    // Called on a worker. Closing raw also interrupts a pending TLS handshake.
    fun start(host: String, port: Int, transport: Transport): SSLSocket {
        require(transport != Transport.PLAIN)
        raw.connect(InetSocketAddress(host, port), 15000)
        raw.soTimeout = 15000
        if (transport == Transport.VENCRYPT) {
            negotiateVeNCrypt(DataInputStream(raw.getInputStream()), DataOutputStream(raw.getOutputStream()))
        }
        val tls = raw.startVerifiedTls(host, port)
        tls.soTimeout = 0
        return tls
    }

    fun forward(tls: SSLSocket) {
        val input = tls.inputStream
        val output = tls.outputStream
        pump("VNC TLS receive") { bytes ->
            val n = input.read(bytes)
            if (n < 0) return@pump false
            var offset = 0
            while (offset < n) offset += Os.write(bridge, bytes, offset, n - offset)
            true
        }
        pump("VNC TLS send") { bytes ->
            val n = Os.read(bridge, bytes, 0, bytes.size)
            if (n <= 0) return@pump false
            output.write(bytes, 0, n)
            true
        }
    }

    private fun pump(name: String, transfer: (ByteArray) -> Boolean) {
        thread(name = name, isDaemon = true) {
            try {
                val buffer = ByteArray(32768)
                while (!closed.get() && transfer(buffer)) { }
            } catch (_: IOException) {
                // Closing the bridge signals EOF to the VNC engine.
            } catch (_: android.system.ErrnoException) {
                // The native endpoint can close first.
            } finally {
                close()
            }
        }
    }

    override fun close() {
        if (!closed.compareAndSet(false, true)) return
        runCatching { Os.shutdown(bridge, OsConstants.SHUT_RDWR) }
        runCatching { raw.close() }
        pair.forEach { runCatching { it.close() } }
    }
}
