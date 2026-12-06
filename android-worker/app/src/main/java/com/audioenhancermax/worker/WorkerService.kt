package com.audioenhancermax.worker

import android.app.*
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat
import java.net.Inet4Address
import java.net.NetworkInterface

/**
 * Foreground service keeping the Edge Worker alive.
 * Runs the HTTPS server and UDP discovery broadcaster continuously.
 */
class WorkerService : Service() {

    companion object {
        const val TAG = "WorkerService"
        const val CHANNEL_ID = "audioenhancermax_worker"
        const val NOTIFICATION_ID = 1
        const val DEFAULT_PORT = 8877

        var instance: WorkerService? = null
            private set

        var httpServer: HttpServer? = null
            private set
        var discoveryBroadcaster: DiscoveryBroadcaster? = null
            private set
        var serverDiscoveryListener: ServerDiscoveryListener? = null
            private set
        var isRunning: Boolean = false
            private set
        var deviceInfo: DeviceInfo? = null
            private set
        var startError: String? = null
            private set
        var localIp: String = "unknown"
            private set
    }

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (isRunning) return START_STICKY
        startError = null
        val port = intent?.getIntExtra("port", DEFAULT_PORT) ?: DEFAULT_PORT

        // Start foreground immediately
        val notification = buildNotification("Starting...")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }

        localIp = getLocalIpAddress()
        val device = DeviceInfo.detect()
        deviceInfo = device

        try {
            val server = HttpServer(
                port = port,
                tls = WorkerTls.context(),
                deviceInfo = device,
                onTaskStarted = { updateNotification("Processing audio...") },
                onTaskCompleted = {
                    updateNotification("Online: ${httpServer?.tasksCompleted ?: 0} tasks completed")
                }
            )
            server.start()
            httpServer = server
        } catch (error: Exception) {
            startError = "Could not start HTTPS. Check the worker certificate and port."
            Log.w(TAG, "HTTPS worker startup failed", error)
            stopSelf()
            return START_NOT_STICKY
        }

        val pm = getSystemService(POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AudioEnhancerMAX::Worker")
        wakeLock?.acquire(24 * 60 * 60 * 1000L)

        // Start discovery broadcaster (announces this worker)
        discoveryBroadcaster = DiscoveryBroadcaster(port, device)
        discoveryBroadcaster?.start()

        // Listen for desktop announcements. The desktop verifies this worker over HTTPS.
        serverDiscoveryListener = ServerDiscoveryListener()
        serverDiscoveryListener?.start()

        isRunning = true
        updateNotification("✅ Online — $localIp:$port")

        Log.i(TAG, "🚀 Worker started on $localIp:$port")
        Log.i(TAG, "   Device: ${deviceInfo?.deviceModel}")
        Log.i(TAG, "   Cores: ${deviceInfo?.cpuCores}, RAM: ${deviceInfo?.ramGb}GB")

        return START_STICKY
    }

    override fun onDestroy() {
        httpServer?.stop()
        httpServer = null
        discoveryBroadcaster?.stop()
        serverDiscoveryListener?.stop()
        wakeLock?.takeIf { it.isHeld }?.release()
        isRunning = false
        instance = null
        Log.i(TAG, "Worker stopped")
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "AudioEnhancerMAX Worker",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Edge Worker compute node status"
                setShowBadge(false)
            }
            val notificationManager = getSystemService(NotificationManager::class.java)
            notificationManager.createNotificationChannel(channel)
        }
    }

    private fun buildNotification(text: String): Notification {
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP
        }
        val pendingIntent = PendingIntent.getActivity(
            this, 0, intent, PendingIntent.FLAG_IMMUTABLE
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("AudioEnhancerMAX Worker")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_menu_manage)
            .setContentIntent(pendingIntent)
            .setOngoing(true)
            .setSilent(true)
            .build()
    }

    fun updateNotification(text: String) {
        val notification = buildNotification(text)
        val notificationManager = getSystemService(NotificationManager::class.java)
        notificationManager.notify(NOTIFICATION_ID, notification)
    }

    private fun getLocalIpAddress(): String {
        try {
            val interfaces = NetworkInterface.getNetworkInterfaces()
            while (interfaces.hasMoreElements()) {
                val networkInterface = interfaces.nextElement()
                if (networkInterface.isLoopback || !networkInterface.isUp) continue

                val addresses = networkInterface.inetAddresses
                while (addresses.hasMoreElements()) {
                    val address = addresses.nextElement()
                    if (address is Inet4Address && !address.isLoopbackAddress) {
                        return address.hostAddress ?: continue
                    }
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to get IP", e)
        }
        return "unknown"
    }
}
