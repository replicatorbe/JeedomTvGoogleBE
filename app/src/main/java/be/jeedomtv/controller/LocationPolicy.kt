package be.jeedomtv.controller

import be.jeedomtv.model.LocationFix
import be.jeedomtv.model.LocationReport
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Quand signaler la position à Jeedom (contrat, `state.location`), sans dépendance Android :
 *
 * - au premier relevé après le démarrage (ou après une position perdue) ;
 * - puis dès que la position a bougé d'au moins [minDistanceM] depuis le dernier envoi, au plus
 *   une fois toutes les [minIntervalMs] ;
 * - immobile, au moins une fois toutes les [maxIntervalMs] ;
 * - rien quand l'écran est éteint ; au rallumage, le premier relevé frais part aussitôt ;
 * - jamais un relevé de plus de [MAX_FIX_AGE_MS] (âge compté à l'envoi, voir [sendable]) : au
 *   réveil de l'écran, on attend un relevé frais ;
 * - `location: null` (une fois) sans relevé depuis [lostAfterMs] : comptés depuis le dernier
 *   relevé, l'activation ou le dernier allumage de l'écran (au réveil, le GPS a le temps de
 *   retrouver la position avant qu'elle ne passe pour perdue).
 *
 * Toutes les heures sont sur la même horloge (ms, `elapsedRealtime` sur l'appareil).
 */
class LocationPolicy(
    /** Activation (permission constatée) : départ du délai de perte tant qu'aucun relevé n'arrive. */
    startedAt: Long,
    private val minDistanceM: Double = 50.0,
    private val minIntervalMs: Long = 15_000L,
    private val maxIntervalMs: Long = 10 * 60_000L,
    private val lostAfterMs: Long = 10 * 60_000L,
) {
    /** Dernier relevé reçu (envoyé ou non). */
    private var latest: LocationFix? = null

    /** Dernier relevé envoyé, et l'heure de son envoi ; null : rien d'envoyé depuis le début ou la perte. */
    private var sent: LocationFix? = null
    private var sentAt: Long? = null

    /** `location: null` déjà envoyé pour la perte en cours. */
    private var lostSent = false

    /** Point de départ du délai de perte quand aucun relevé n'est plus récent. */
    private var referenceAt: Long = startedAt

    private var screenOn = true

    /** Nouveau relevé (GPS ou réseau, déjà choisi par [betterFix]). */
    fun onFix(fix: LocationFix) {
        latest = fix
    }

    /**
     * L'écran s'allume ou s'éteint ; allumé, le délai de perte repart de cet instant, et le
     * prochain relevé frais part comme un premier relevé (Jeedom n'a plus que celui d'avant la veille).
     */
    fun onScreen(on: Boolean, now: Long) {
        if (on && !screenOn) {
            referenceAt = now
            sent = null
            sentAt = null
        }
        screenOn = on
    }

    /**
     * Ce qu'il faut envoyer maintenant, ou null. Appelée à chaque relevé et régulièrement
     * (toutes les [minIntervalMs] au plus) ; l'appelant confirme l'envoi par [onSent].
     */
    fun decide(now: Long): LocationReport? {
        if (!screenOn) return null
        val fix = latest
        val freshSince = maxOf(fix?.atMs ?: Long.MIN_VALUE, referenceAt)
        if (fix == null || now - fix.atMs >= lostAfterMs) {
            // Plus de relevé : perdue après le délai (une seule fois), sinon on attend.
            if (now - freshSince >= lostAfterMs && !lostSent) return LocationReport.Lost
            return null
        }
        // Relevé trop vieux (GPS sans signal, réveil de l'écran) : on attend un relevé frais.
        if (now - fix.atMs > MAX_FIX_AGE_MS) return null
        val last = sent
        val lastAt = sentAt
        if (last == null || lastAt == null) return LocationReport.At(fix)
        if (fix == last) {
            // Aucun relevé nouveau, mais le dernier envoyé reste valable : rappel immobile.
            return if (now - lastAt >= maxIntervalMs) LocationReport.At(fix) else null
        }
        if (now - lastAt < minIntervalMs) return null
        if (distanceM(last, fix) >= minDistanceM) return LocationReport.At(fix)
        if (now - lastAt >= maxIntervalMs) return LocationReport.At(fix)
        return null
    }

    /** [report] vient d'être signalé (il part dans l'état). */
    fun onSent(report: LocationReport, now: Long) {
        when (report) {
            is LocationReport.At -> {
                sent = report.fix
                sentAt = now
                lostSent = false
            }
            LocationReport.Lost -> {
                // Le relevé suivant repartira comme un premier relevé.
                sent = null
                sentAt = null
                latest = null
                lostSent = true
            }
        }
    }

    companion object {
        private const val EARTH_RADIUS_M = 6_371_000.0

        /** Contrat : un relevé plus vieux que ceci n'est jamais envoyé. */
        const val MAX_FIX_AGE_MS = 2 * 60_000L

        /**
         * `location` à mettre dans l'état envoyé maintenant : [report], sauf un relevé de plus de
         * [MAX_FIX_AGE_MS] (le champ est alors absent : Jeedom garde la position d'avant). L'état
         * garde la dernière position décidée, renvoyée avec chaque état (présence, page…) : l'âge se
         * compte ici, à l'envoi.
         */
        fun sendable(report: LocationReport?, now: Long): LocationReport? =
            if (report is LocationReport.At && now - report.fix.atMs > MAX_FIX_AGE_MS) null else report

        /** Distance à vol d'oiseau (haversine), en mètres. */
        fun distanceM(a: LocationFix, b: LocationFix): Double {
            val lat1 = Math.toRadians(a.lat)
            val lat2 = Math.toRadians(b.lat)
            val dLat = lat2 - lat1
            val dLon = Math.toRadians(b.lon - a.lon)
            val h = sin(dLat / 2).pow(2) + cos(lat1) * cos(lat2) * sin(dLon / 2).pow(2)
            return 2 * EARTH_RADIUS_M * asin(sqrt(h.coerceIn(0.0, 1.0)))
        }

        /** Un relevé réseau moins précis ne remplace pas un relevé GPS de moins de cet âge. */
        const val PREFER_ACCURATE_MS = 30_000L

        /**
         * Garder [current] ou prendre [candidate] (deux fournisseurs : GPS et réseau) ? Le plus
         * récent, sauf s'il est nettement moins précis qu'un relevé encore frais.
         */
        fun betterFix(current: LocationFix?, candidate: LocationFix): Boolean {
            if (current == null) return true
            if (candidate.atMs <= current.atMs - PREFER_ACCURATE_MS) return false
            val currentAccuracy = current.accuracyM ?: Float.MAX_VALUE
            val candidateAccuracy = candidate.accuracyM ?: Float.MAX_VALUE
            val fresh = candidate.atMs - current.atMs < PREFER_ACCURATE_MS
            if (fresh && candidateAccuracy > currentAccuracy * 2 && candidateAccuracy > 50f) return false
            return candidate.atMs >= current.atMs
        }
    }
}
