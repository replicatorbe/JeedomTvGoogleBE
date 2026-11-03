package be.jeedomtv.presence

import android.annotation.SuppressLint
import android.content.Context
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import be.jeedomtv.controller.AppController
import be.jeedomtv.controller.LocationPolicy
import be.jeedomtv.model.LocationFix

/**
 * Position de l'appareil (écran de voiture) par `LocationManager`, GPS et réseau, sans les
 * services Google. Seulement quand le contrôleur a activé la position ([setEnabled] :
 * `capabilities.location`, c.-à-d. `ACCESS_FINE_LOCATION` accordée par adb sur un écran tactile
 * seul) : sur une TV, rien n'est jamais enregistré, même avec la permission. Une permission
 * accordée pendant que l'application tourne lance les relevés au relevé suivant des permissions.
 * Écran éteint, les relevés s'arrêtent (rien n'est envoyé dans ce cas) ; ils reprennent au rallumage.
 *
 * La règle d'envoi (premier relevé, 50 m, 15 s, 10 min, perte) est dans [LocationPolicy], appliquée
 * par le contrôleur ; ici, seulement les relevés, le meilleur des deux fournisseurs gardé.
 */
class LocationMonitor(
    private val context: Context,
    private val controller: AppController,
) {
    private val manager: LocationManager? = context.getSystemService(LocationManager::class.java)

    /** Dernier relevé transmis (le plus récent, sauf moins précis qu'un relevé encore frais). */
    private var latest: LocationFix? = null

    private var registered = false

    /** Position activée par le contrôleur (`capabilities.location`). */
    private var enabled = false

    private var screenOn = false

    private val listener = object : LocationListener {
        override fun onLocationChanged(location: Location) {
            val fix = location.toFix()
            if (!LocationPolicy.betterFix(latest, fix)) return
            latest = fix
            controller.onLocationFix(fix)
        }

        // Avant Android 10, ces méthodes n'ont pas d'implémentation par défaut.
        @Deprecated("Deprecated in Java")
        override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit
        override fun onProviderEnabled(provider: String) = Unit
        override fun onProviderDisabled(provider: String) = Unit
    }

    /** L'écran s'allume ou s'éteint (ou au démarrage du service). */
    fun onScreen(on: Boolean) {
        screenOn = on
        apply()
    }

    /** `capabilities.location` vient de changer : relevés lancés (écran allumé) ou arrêtés. */
    fun setEnabled(on: Boolean) {
        enabled = on
        apply()
    }

    private fun apply() {
        if (locationUpdatesWanted(enabled, screenOn)) start() else stop()
    }

    @SuppressLint("MissingPermission") // Vérifiée juste avant (accordée par adb).
    private fun start() {
        if (registered) return
        val locations = manager ?: return
        if (!PresencePermissions.locationUsable(context)) return
        val providers = PROVIDERS.filter { it in locations.allProviders }
        if (providers.isEmpty()) {
            Log.i(TAG, "position : aucun fournisseur")
            return
        }
        for (provider in providers) {
            try {
                locations.requestLocationUpdates(provider, MIN_TIME_MS, 0f, listener, Looper.getMainLooper())
                registered = true
                // Dernier relevé connu : la position peut partir sans attendre le GPS.
                locations.getLastKnownLocation(provider)?.let { listener.onLocationChanged(it) }
            } catch (e: SecurityException) {
                Log.w(TAG, "position refusée ($provider)")
            } catch (e: IllegalArgumentException) {
                Log.w(TAG, "fournisseur de position indisponible ($provider)")
            }
        }
        if (registered) Log.i(TAG, "position : relevés lancés (${providers.joinToString()})")
    }

    fun stop() {
        if (!registered) return
        registered = false
        manager?.removeUpdates(listener)
        Log.i(TAG, "position : relevés arrêtés")
    }

    private fun Location.toFix() = LocationFix(
        lat = latitude,
        lon = longitude,
        accuracyM = if (hasAccuracy()) accuracy else null,
        speedMs = if (hasSpeed()) speed else null,
        atMs = fixTimeMs(elapsedRealtimeNanos, SystemClock.elapsedRealtime()),
    )

    private companion object {
        const val TAG = "JeedomTv"
        val PROVIDERS = listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)

        /** Un relevé toutes les 5 s au plus : la règle d'envoi en garde un toutes les 15 s au plus. */
        const val MIN_TIME_MS = 5_000L
    }
}

/** Relevés demandés : position activée par le contrôleur et écran allumé. */
internal fun locationUpdatesWanted(enabled: Boolean, screenOn: Boolean): Boolean = enabled && screenOn

/**
 * Heure d'un relevé sur l'horloge du contrôleur (`elapsedRealtime`, ms). Un relevé daté du futur
 * est ramené à [nowMs] ; sans date (`elapsedRealtimeNanos` à 0, certains fournisseurs), il est
 * daté de la réception : sinon il passerait toujours pour périmé.
 */
internal fun fixTimeMs(elapsedRealtimeNanos: Long, nowMs: Long): Long =
    if (elapsedRealtimeNanos <= 0L) nowMs else minOf(elapsedRealtimeNanos / 1_000_000, nowMs)
