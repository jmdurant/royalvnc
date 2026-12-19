package com.example.royalvncandroidtest

import android.content.pm.PackageManager
import android.view.KeyEvent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

class TvRemoteTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun waitFor(matcher: SemanticsMatcher) {
        ui.waitUntil(10000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    @Test fun remoteMovesClicksScrollsAndDisconnects() {
        assumeTrue(ui.activity.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK))
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val worker = Executors.newSingleThreadExecutor()
        val listener = ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))
        listener.soTimeout = 15000
        val wheelReleased = CountDownLatch(1)
        fun serve(): List<Int> {
            val masks = mutableListOf<Int>()
            listener.accept().use { socket ->
                socket.soTimeout = 15000
                val input = DataInputStream(socket.getInputStream())
                val output = DataOutputStream(socket.getOutputStream())
                val banner = "RFB 003.008\n".toByteArray()
                output.write(banner)
                assertArrayEquals(banner, ByteArray(12).also { input.readFully(it) })
                output.write(byteArrayOf(1, 1))
                assertEquals(1, input.readUnsignedByte())
                output.writeInt(0)
                input.readUnsignedByte()
                output.writeShort(160)
                output.writeShort(100)
                output.write(byteArrayOf(32, 24, 0, 1, 0, -1, 0, -1, 0, -1, 16, 8, 0, 0, 0, 0))
                output.writeInt(4)
                output.writeBytes("Test")
                var pixelBytes = 4
                var sent = false
                while (true) {
                    when (val type = input.read()) {
                        -1 -> break
                        0 -> {
                            input.readFully(ByteArray(3))
                            pixelBytes = input.readUnsignedByte() / 8
                            input.readFully(ByteArray(15))
                        }
                        2 -> {
                            input.readUnsignedByte()
                            input.readFully(ByteArray(input.readUnsignedShort() * 4))
                        }
                        3 -> {
                            input.readFully(ByteArray(9))
                            if (!sent) {
                                output.writeInt(1)
                                output.writeInt(0)
                                output.writeShort(160)
                                output.writeShort(100)
                                output.writeInt(0)
                                output.write(ByteArray(160 * 100 * pixelBytes))
                                sent = true
                            }
                        }
                        5 -> {
                            masks += input.readUnsignedByte()
                            if (masks.takeLast(2) == listOf(16, 0)) wheelReleased.countDown()
                            assertTrue(input.readUnsignedShort() in 81..159)
                            assertEquals(50, input.readUnsignedShort())
                        }
                        else -> error("Unexpected RFB client message $type")
                    }
                }
            }
            return masks
        }
        try {
            val fields = ui.onAllNodes(hasSetTextAction())
            fields[0].performTextReplacement("127.0.0.1")
            fields[1].performTextReplacement(listener.localPort.toString())
            // Compose may wait for TV keyboard animations while filling the form.
            // Start the accept deadline only once the client is ready to connect.
            ui.onNodeWithText("Connect").assertIsEnabled()
            val received = worker.submit<List<Int>> { serve() }
            ui.onNodeWithText("Connect").performClick()
            waitFor(hasContentDescription("Remote Screen"))
            fun press(code: Int) {
                instrumentation.sendKeyDownUpSync(code)
                ui.waitForIdle()
            }
            press(KeyEvent.KEYCODE_DPAD_RIGHT)
            press(KeyEvent.KEYCODE_DPAD_CENTER)
            press(KeyEvent.KEYCODE_BACK)
            waitFor(hasText("Scroll"))
            ui.onNodeWithText("Scroll").performClick()
            waitFor(hasText("Scroll · Select for controls"))
            ui.waitUntil(3000) { ui.activity.hasWindowFocus() }
            press(KeyEvent.KEYCODE_DPAD_DOWN)
            assertTrue("Expected wheel release", wheelReleased.await(3, TimeUnit.SECONDS))
            press(KeyEvent.KEYCODE_BACK)
            waitFor(hasText("Disconnect"))
            ui.onNodeWithText("Disconnect").performClick()
            waitFor(hasText("Quick Connect"))
            val masks = received.get(8, TimeUnit.SECONDS)
            assertTrue("Missing click or wheel in $masks", masks.windowed(4).contains(listOf(1, 0, 16, 0)))
        } finally {
            listener.close()
            worker.shutdownNow()
        }
    }
}
