package com.example.royalvncandroidtest

import java.io.*
import java.net.ProtocolException
import org.junit.Assert.*
import org.junit.Test

class TransportTest {
    private val banner = "RFB 003.008\n".toByteArray()
    private val offer = banner + byteArrayOf(2, 1, 19, 0, 2, 0, 2, 0, 0, 1, 2, 0, 0, 1, 5, 1)

    @Test fun selectsX509VncAndLeavesTLSBytesUnread() {
        val input = DataInputStream((offer + 22.toByte()).inputStream())
        val out = ByteArrayOutputStream()
        negotiateVeNCrypt(input, DataOutputStream(out))
        assertArrayEquals(banner + byteArrayOf(19, 0, 2, 0, 0, 1, 5), out.toByteArray())
        assertEquals(22, input.read())
    }

    @Test fun refusesDowngradesAndNegativeAcknowledgements() {
        for (index in listOf(10, 14, 16, 17, 26, 27)) {
            val bad = offer.clone()
            bad[index] = (bad[index].toInt() xor 1).toByte()
            assertThrows(ProtocolException::class.java) {
                negotiateVeNCrypt(DataInputStream(bad.inputStream()), DataOutputStream(ByteArrayOutputStream()))
            }
        }
    }

    @Test fun retryRequiresEstablishedTransientFailure() {
        assertEquals(listOf(2, 4, 8, null), (0..3).map { reconnectDelay(it, true, true, true) })
        assertNull(reconnectDelay(0, false, true, true))
        assertNull(reconnectDelay(0, true, false, true))
        assertNull(reconnectDelay(0, true, true, false))
    }

    @Test fun portsDoNotWrapOrSilentlyDefault() {
        for (bad in listOf("", "1x", "-1", "0", "+1", "65536")) assertNull(validPort(bad))
        assertEquals(65535, validPort("65535"))
    }
}
