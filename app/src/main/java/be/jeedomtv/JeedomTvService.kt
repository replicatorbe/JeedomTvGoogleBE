package be.jeedomtv

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import be.jeedomtv.presence.LocationMonitor
import be.jeedomtv.presence.PresencePermissions

/**
 * Service au premier plan : garde le processus (et donc la boucle des changements du contrôleur)
 * en vie quand la TV affiche une autre application, pour recevoir les ordres de Jeedom à tout moment.
 */
class JeedomTvService : Service() {

    private val app get() = application as JeedomTvApp

    /** Entrée et sortie de veille : l'état de l'écran est signalé, et au rallumage la boucle repart. */
    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val on = intent.action == Intent.ACTION_SCREEN_ON
            app.controller.onScreenChanged(on)
            location?.onScreen(on)
        }
    }

    /** Position (écran de voiture) ; ne s'enregistre jamais sur une TV, même avec la permission. */
    private var location: LocationMonitor? = null

    /**
     * Retour du réseau après une coupure, ou nouveau réseau par défaut (autre point d'accès Wi-Fi,
     * passage Wi-Fi ↔ Ethernet) : Android annonce alors le nouveau réseau sans perdre l'ancien
     * d'abord, et l'attente en cours, liée à l'ancien, est morte. Le premier rappel, à
     * l'enregistrement, est ignoré.
     */
    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        @Volatile
        private var lost = false

        @Volatile
        private var current: Network? = null

        override fun onLost(network: Network) {
            lost = true
            if (network == current) current = null
        }

        override fun onAvailable(network: Network) {
            val previous = current
            current = network
            val switched = previous != null && previous != network
            if (lost || switched) {
                lost = false
                val reason = if (switched) "nouveau réseau" else "réseau rétabli"
                // Rappel sur un thread du système : le contrôleur vit sur le thread principal.
                ContextCompat.getMainExecutor(app).execute { app.controller.onNetworkMaybeRestored(reason) }
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        promoteToForeground()
        val interactive = getSystemService(PowerManager::class.java).isInteractive
        app.controller.onScreenChanged(interactive)
        location = LocationMonitor(this, app.controller).also {
            it.setEnabled(app.controller.locationEnabled)
            it.onScreen(interactive)
        }
        // Permission accordée (ou retirée) pendant que l'application tourne : relevés lancés ou arrêtés.
        app.controller.onLocationEnabledChanged = { enabled -> location?.setEnabled(enabled) }
        // Diffusions du système seulement : le récepteur n'a pas à être joignable par d'autres applications.
        ContextCompat.registerReceiver(
            this,
            screenReceiver,
            IntentFilter().apply {
                addAction(Intent.ACTION_SCREEN_ON)
                addAction(Intent.ACTION_SCREEN_OFF)
            },
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(networkCallback)
    }

    /*
     * Chaque démarrage redemande le premier plan, pas seulement la création : TCL (TclAppBoot)
     * le refuse au service relancé après une mise à jour, et l'ouverture de l'application, qui
     * redémarre le service, doit pouvoir le lui rendre.
     */
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        promoteToForeground()
        return START_STICKY
    }

    private fun promoteToForeground() {
        // Type « position » seulement avec la permission (écran de voiture) : sans elle, Android 14
        // refuserait le premier plan. Une TV garde exactement le type d'avant.
        val withLocation = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && PresencePermissions.locationUsable(this)
        val locationType = if (withLocation) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE or locationType
        } else {
            locationType
        }
        if (startForegroundQuietly(type)) return
        // Type « position » refusé (Android 14+ : SecurityException, ou ForegroundServiceTypeException,
        // une IllegalStateException, au démarrage en arrière-plan) : sans lui, comme une TV, pour ne
        // jamais rester sans premier plan. Une TV (sans type « position ») ne réessaie pas.
        val retry = foregroundRetryType(type, locationType) ?: return
        Log.w(TAG, "premier plan avec la position refusé : nouvel essai sans elle")
        startForegroundQuietly(retry)
    }

    /** Premier plan demandé ; false s'il est refusé (le processus continue sans lui). */
    private fun startForegroundQuietly(type: Int): Boolean = try {
        ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(), type)
        true
    } catch (e: IllegalStateException) {
        // Android 12+ : premier plan refusé à ce moment.
        Log.w(TAG, "premier plan refusé", e)
        false
    } catch (e: SecurityException) {
        Log.w(TAG, "premier plan refusé (permission)", e)
        false
    }

    override fun onDestroy() {
        app.controller.onLocationEnabledChanged = null
        location?.stop()
        location = null
        unregisterReceiver(screenReceiver)
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(networkCallback)
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "Pilotage par Jeedom", NotificationManager.IMPORTANCE_MIN)
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(getString(R.string.app_name))
            .setContentText("En attente des ordres de Jeedom")
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val CHANNEL_ID = "jeedom"
        private const val NOTIFICATION_ID = 1
        private const val TAG = "JeedomTv"

        /**
         * Démarre (ou relance) le service. Android 12+ refuse un service au premier plan démarré
         * depuis l'arrière-plan hors des cas permis (démarrage de la TV, mise à jour…) : l'application
         * ne doit pas planter pour autant, l'ouverture de l'écran le redémarrera.
         */
        fun start(context: Context) {
            try {
                ContextCompat.startForegroundService(context, Intent(context, JeedomTvService::class.java))
            } catch (e: IllegalStateException) {
                Log.w(TAG, "service au premier plan refusé pour l'instant", e)
            } catch (e: SecurityException) {
                Log.w(TAG, "service au premier plan refusé", e)
            }
        }
    }
}

/**
 * Type du nouvel essai de premier plan après un refus : [type] sans le type « position », ou null
 * s'il n'y en avait pas (une TV : le même refus se répéterait).
 */
internal fun foregroundRetryType(type: Int, locationType: Int): Int? =
    if (locationType == 0) null else type and locationType.inv()
