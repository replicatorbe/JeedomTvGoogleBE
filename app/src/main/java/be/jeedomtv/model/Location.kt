package be.jeedomtv.model

/**
 * Un relevé de position (contrat, `state.location`). [atMs] : heure du relevé sur l'horloge
 * `elapsedRealtime`, celle du contrôleur ; l'âge (`ageSeconds`) se calcule à l'envoi.
 */
data class LocationFix(
    /** Degrés décimaux (WGS 84). */
    val lat: Double,
    val lon: Double,
    /** Précision en mètres ; null si inconnue. */
    val accuracyM: Float?,
    /** Vitesse en m/s ; null si inconnue. */
    val speedMs: Float?,
    val atMs: Long,
)

/** `location` de l'état : un relevé, ou la position perdue (`null` explicite). */
sealed interface LocationReport {
    data class At(val fix: LocationFix) : LocationReport

    /** Plus de relevé depuis 10 min : `location: null`. */
    data object Lost : LocationReport
}
