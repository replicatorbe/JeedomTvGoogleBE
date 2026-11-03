package be.jeedomtv.controller

/**
 * Depuis quand Jeedom est injoignable, pour le bandeau « Jeedom injoignable depuis N min » :
 * seules les erreurs réseau et les délais dépassés comptent. Une clé refusée (401) ou toute autre
 * réponse de Jeedom prouve qu'il répond : le compte repart de zéro (la clé refusée a déjà son
 * propre message à l'écran de configuration). Sans dépendance Android ; heures en ms.
 *
 * L'horloge (`elapsedRealtime`) court pendant la veille : écran éteint, rien n'est compté (pas de
 * bandeau), et au rallumage le compte repart de zéro. Sans quoi, après une nuit sans réseau, le
 * bandeau dirait « depuis 540 min ».
 */
class UnreachableTimer(
    /** Le bandeau n'apparaît qu'au-delà de ce délai d'échecs ininterrompus. */
    private val showAfterMs: Long = 2 * 60_000L,
) {
    /** Premier échec réseau depuis la dernière réponse ; null si Jeedom répond. */
    var failingSince: Long? = null
        private set

    private var screenOn = true

    /** Un appel a échoué faute de réseau ou de réponse à temps (ignoré écran éteint). */
    fun onNetworkFailure(now: Long) {
        if (screenOn && failingSince == null) failingSince = now
    }

    /**
     * L'écran s'éteint (le compte s'arrête) ou s'allume (il repart de zéro : seuls les échecs
     * suivants comptent).
     */
    fun onScreen(on: Boolean) {
        screenOn = on
        failingSince = null
    }

    /** Jeedom a répondu (succès, ou erreur HTTP dont un 401) : plus de bandeau. */
    fun onAnswered() {
        failingSince = null
    }

    /** Minutes entières d'échecs à afficher, ou null tant que le bandeau n'a pas lieu d'être. */
    fun minutes(now: Long): Int? {
        val since = failingSince ?: return null
        val elapsed = now - since
        if (elapsed < showAfterMs) return null
        return (elapsed / 60_000L).toInt()
    }

    /** Délai avant le prochain changement de [minutes] (apparition, minute suivante) ; null si rien ne changera. */
    fun nextChangeInMs(now: Long): Long? {
        val since = failingSince ?: return null
        val elapsed = now - since
        if (elapsed < showAfterMs) return showAfterMs - elapsed
        return 60_000L - elapsed % 60_000L
    }
}
