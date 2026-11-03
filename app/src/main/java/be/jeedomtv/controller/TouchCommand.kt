package be.jeedomtv.controller

/**
 * Appuis sur un écran tactile (boîtier de voiture, tablette), indépendants des événements
 * Android. Chacun reprend le chemin de la touche équivalente de la télécommande : le focus va
 * d'abord sur l'élément touché, pour que télécommande et toucher partagent le même état.
 */
sealed interface TouchCommand {
    /** Onglet de la page [pageIndex] (index dans toutes les pages) : la page s'affiche, focus dans les onglets. */
    data class Tab(val pageIndex: Int) : TouchCommand

    /** Tuile [index] de la page affichée : focus dessus, puis OK. */
    data class Tile(val index: Int) : TouchCommand

    /** Réponse [index] d'une question : sélectionnée puis envoyée (comme 1-N puis OK). */
    data class Answer(val index: Int) : TouchCommand

    /** Choix [index] d'une tuile `select` en mode de choix : sélectionné puis envoyé. */
    data class Choice(val index: Int) : TouchCommand

    /**
     * Jauge du mode réglage touchée à [fraction] de sa largeur (0 à 1) : la valeur en attente y
     * va, sur un multiple du pas ; elle part ensuite par « Envoyer » (OK), comme aux flèches.
     */
    data class Gauge(val fraction: Double) : TouchCommand

    /** Bouton équivalent à une touche : Confirmer = OK, Annuler = Retour, + = ▲, Min = ◀… */
    data class Key(val command: RemoteCommand) : TouchCommand

    /**
     * Bouton « Fermer » du panneau en superposition : il se ferme, même focus dans les onglets ou
     * mode en cours (Retour, lui, ramènerait d'abord aux tuiles).
     */
    data object ClosePanel : TouchCommand

    /** Notification affichée : fermée, la suivante en attente prend sa place. */
    data object DismissNotification : TouchCommand
}
