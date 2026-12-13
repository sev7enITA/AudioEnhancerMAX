package com.audioenhancermax.worker

import android.os.SystemClock
import android.util.Log
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.SocketTimeoutException

/** Displays desktop announcements without making any network request to the sender. */
class ServerDiscoveryListener {
    @Volatile private var socket: DatagramSocket? = null
    @Volatile private var lastAnnouncementMs: Long = 0
    @Volatile private var lastAddress: String? = null

    val serverIp: String?
        get() = lastAddress?.takeIf { SystemClock.elapsedRealtime() - lastAnnouncementMs < 12000 }

    fun start() {
        val listener = try {
            DatagramSocket(9998).apply { soTimeout = 1000 }
        } catch (error: Exception) {
            Log.w("ServerDiscovery", "Could not listen for desktop announcements", error)
            return
        }
        socket = listener
        Thread({
            listener.use {
                val magic = "AEMAX_SERVER".encodeToByteArray()
                val packet = DatagramPacket(ByteArray(4096), 4096)
                while (!listener.isClosed) {
                    try {
                        packet.length = packet.data.size
                        listener.receive(packet)
                        if (packet.address is Inet4Address && packet.length > magic.size &&
                            magic.indices.all { packet.data[it] == magic[it] }) {
                            lastAnnouncementMs = SystemClock.elapsedRealtime()
                            lastAddress = packet.address.hostAddress
                        }
                    } catch (_: SocketTimeoutException) {
                        continue
                    } catch (error: Exception) {
                        if (!listener.isClosed) Log.w("ServerDiscovery", "Discovery stopped", error)
                        break
                    }
                }
            }
        }, "ServerDiscoveryListener").apply {
            isDaemon = true
            start()
        }
    }

    fun stop() {
        socket?.close()
        socket = null
        lastAddress = null
    }
}
