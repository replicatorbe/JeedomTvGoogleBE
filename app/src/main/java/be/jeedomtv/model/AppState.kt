package be.jeedomtv.model

/** Écran affiché. Les vues se contentent de dessiner l'écran courant. */
sealed interface Screen {
    data object Setup : Screen
    data object Loading : Screen
    data object Pages : Screen
}

/**
 * Mode réglage d'une tuile (curseur, volet). [pending] est la valeur en attente, envoyée par OK ;
 * null pour un volet sans position (▲ / ▼ / OK envoient directement monter, descendre, arrêter).
 */
data class Adjust(
    val tileId: String,
    val pending: Double?,
)

/**
 * Mode de choix d'une tuile `select` : [selected] est l'index du choix en attente, envoyé par OK.
 * La valeur actuelle de la tuile reste mise en évidence dans la liste.
 */
data class ChoiceMode(
    val tileId: String,
    val selected: Int,
)

/** Ordre en attente de confirmation (tuile `confirm: true`). */
data class PendingAction(
    val tileId: String,
    val action: TileAction,
    val value: Double? = null,
    /** Description lisible de l'ordre, affichée dans la boîte de confirmation. */
    val label: String,
    /** Valeur texte d'un `set` sur une tuile `select`. */
    val choice: String? = null,
)

/** Bandeau d'un ordre `notify` de Jeedom. */
data class Banner(
    val title: String,
    val message: String,
    /** Identifiant de l'image jointe (`GET ?action=image`) ; null sans image. */
    val image: String? = null,
    /** Octets de l'image, une fois téléchargée (décodée par la vue) ; null tant qu'elle ne l'est pas. */
    val imageBytes: ByteArray? = null,
    /** Identifiant de la notification (`tag`), pour `dismiss`. */
    val tag: String? = null,
    /** Icône `mdi:` et sa couleur (ARGB), à gauche du titre quand il n'y a ni image ni vidéo. */
    val icon: String? = null,
    val iconColor: Int? = null,
    /** Coin du bandeau par-dessus une autre application. */
    val corner: Corner = Corner.TopEnd,
    /** Flux en direct dans le bandeau, sans le son. */
    val video: VideoUrl? = null,
    /** Durée d'affichage (ms), pour la barre de temps restant de la carte ; 0 si inconnue. */
    val durationMs: Long = 0,
    /**
     * Identité stable, attribuée à la réception de l'ordre : la carte garde son animation, sa
     * barre et sa vidéo quand l'image arrive ou qu'elle change de surface (0 : sans identité).
     */
    val id: Long = 0,
    /**
     * Fin d'affichage, sur l'horloge `elapsedRealtime` (posée à l'affichage réel) : la barre et le
     * minuteur en déduisent le temps restant, aussi après un passage de l'application à la
     * superposition. 0 tant qu'elle n'est pas affichée.
     */
    val endsAtMs: Long = 0,
    /** Le téléchargement de l'image a échoué : la carte texte remplace la carte média. */
    val imageFailed: Boolean = false,
)

/**
 * Superposition par-dessus une autre application (vidéo), quand l'application est cachée :
 * elle s'affiche sans faire passer la vidéo en arrière-plan.
 */
sealed interface Overlay {
    data object None : Overlay

    /** Bandeau d'un ordre `notify` : ni focusable ni tactile, la vidéo garde la main. */
    data class Notice(val banner: Banner) : Overlay

    /**
     * Panneau d'un ordre `show` : la page [pageId] en grille compacte, pilotable à la télécommande.
     * [durationSec] : fermeture automatique (0 = après une minute sans touche).
     */
    data class Panel(val pageId: String, val durationSec: Int) : Overlay
}

/** Étape d'une question : choix, envoi de la réponse, puis résultat affiché ~2 s. */
sealed interface QuestionStatus {
    data object Choosing : QuestionStatus
    data object Sending : QuestionStatus
    data class Sent(val answer: String) : QuestionStatus
    data class Failed(val message: String) : QuestionStatus

    /** Question à plusieurs TV déjà répondue depuis une autre TV (réponse refusée en 409). */
    data object AlreadyAnswered : QuestionStatus

    /** Fermée par un ordre `ask_close` : réponse donnée sur une autre TV ([by], [answer]). */
    data class AnsweredElsewhere(val answer: String, val by: String?) : QuestionStatus
}

/**
 * Question de Jeedom en cours (ordre `ask`). Elle passe au-dessus de tout (pages, réglage,
 * panneau, bandeau) ; à sa fermeture, ce qui était affiché derrière revient tel quel.
 */
data class Question(
    /** Jeton à renvoyer avec la réponse. */
    val ask: String,
    val title: String,
    val message: String,
    val answers: List<String>,
    val timeoutSec: Int,
    /**
     * Fermeture automatique, sur l'horloge `elapsedRealtime` : la vue en déduit le compte à
     * rebours (l'état ne change pas chaque seconde, rien n'est recomposé pour autant).
     */
    val deadlineMs: Long,
    /** Index de la réponse sélectionnée ; la première par défaut. */
    val selected: Int = 0,
    val status: QuestionStatus = QuestionStatus.Choosing,
    /** Affichée en superposition, par-dessus une autre application (sinon dans l'application). */
    val inOverlay: Boolean = false,
    /** Identifiant de l'image jointe (photo du portier…) ; null sans image. */
    val image: String? = null,
    /** Octets de l'image, une fois téléchargée (décodée par la vue) ; null tant qu'elle ne l'est pas. */
    val imageBytes: ByteArray? = null,
    /** Flux en direct à la place de la photo, joué tant qu'on n'a pas répondu. */
    val video: VideoUrl? = null,
)

/**
 * Zone qui reçoit les flèches sur l'écran des pages et dans le panneau : la grille de tuiles,
 * ou la rangée d'onglets (◀ ▶ y changent de page, pour les télécommandes sans CH+ / CH-).
 */
enum class FocusZone { Tiles, Tabs }

/** État complet de l'application : la seule chose que les vues observent. */
data class AppState(
    val screen: Screen = Screen.Loading,
    val config: JeedomConfig? = null,
    /** Nom de la TV donné par Jeedom (réponse de `ping`). */
    val tvName: String? = null,
    val revision: String? = null,
    val pages: List<Page> = emptyList(),
    /** Raccourcis des touches de couleur (`keys` du layout) ; null si le plugin n'en envoie pas. */
    val colorKeys: Map<ColorKey, String>? = null,
    /** Bandeau d'infos (`header` du layout) ; vide : pas de bandeau. */
    val header: List<HeaderItem> = emptyList(),
    /** Barre d'état permanente (`status`) ; null : pas de barre. */
    val status: StatusBar? = null,
    /** Notre écran de veille est affiché : la barre d'état s'efface (il a sa propre horloge). */
    val dreaming: Boolean = false,
    /**
     * Page affichée (onglet sélectionné) ; [NO_PAGE] quand aucune ne peut l'être (toutes les pages
     * sont cachées et aucun `show` n'en a ouvert une).
     */
    val pageIndex: Int = 0,
    /** Index (dans la page) de la tuile sélectionnée : porté par l'état, pas par le focus Compose. */
    val focusedIndex: Int = 0,
    /** Tuiles ou onglets ; dans les onglets, aucune tuile n'est mise en avant. */
    val focusZone: FocusZone = FocusZone.Tiles,
    val adjust: Adjust? = null,
    /** Mode de choix d'une tuile `select`. */
    val choice: ChoiceMode? = null,
    val confirm: PendingAction? = null,
    /** Erreur de connexion, affichée sur l'écran de configuration. */
    val error: String? = null,
    /** Message temporaire (ordre refusé, Jeedom injoignable…). */
    val notice: String? = null,
    /** Tuile qui vient de recevoir un ordre : bref retour visuel (scénario). */
    val flashTileId: String? = null,
    /** Tuile dont Jeedom vient de confirmer l'ordre : coche verte brève. */
    val confirmedTileId: String? = null,
    /** Panneau sur le point de se fermer faute de touche (10 dernières secondes) : fine barre. */
    val panelClosing: Boolean = false,
    /** La boucle des changements en direct est en erreur (dès la première erreur : « hors ligne »). */
    val offline: Boolean = false,
    /**
     * Jeedom répond. Faux après plusieurs erreurs d'affilée, ou sans réponse depuis environ une
     * minute : la barre d'état se grise discrètement. Vrai dès la première réponse.
     */
    val jeedomReachable: Boolean = true,
    /** L'écran de l'application est visible (sinon la TV affiche une autre application). */
    val uiVisible: Boolean = false,
    /** Écran de la TV allumé (false : TV en veille). */
    val screenOn: Boolean = true,
    /** Bandeau `notify` affiché quelques secondes. */
    val banner: Banner? = null,
    /** Notifications en attente derrière celle affichée (badge « +N » sur la carte). */
    val waitingNotifications: Int = 0,
    /** Demande de passage en arrière-plan (ordre `exit`) ; la vue l'exécute puis acquitte. */
    val exitRequested: Boolean = false,
    /** Un ordre `show` veut afficher l'application alors qu'elle est en arrière-plan. */
    val foregroundRequested: Boolean = false,
    /** Superposition affichée par-dessus une autre application. */
    val overlay: Overlay = Overlay.None,
    /** Question de Jeedom en cours. */
    val question: Question? = null,
    /**
     * Présence humaine et propriété de l'allumage, signalées dans `state` ; null tant que
     * l'application ne mesure rien (tests, ou avant le premier relevé des permissions).
     */
    val presence: PresenceReport? = null,
    /** Permissions accordées par adb, pour le diagnostic de l'écran de configuration. */
    val permissions: List<PermissionStatus> = emptyList(),
    /** Lanceurs et écrans de veille ignorés au premier plan (configurables). */
    val ignoredPackages: Set<String> = emptySet(),
    /**
     * Dernière position décidée pour Jeedom (`state.location`) ; null : champ absent (pas de
     * permission, aucun relevé encore). Une TV n'en a jamais.
     */
    val location: LocationReport? = null,
    /**
     * Jeedom injoignable (erreurs réseau ou délais dépassés, pas une clé refusée) depuis ce nombre
     * de minutes, au-delà de 2 : bandeau discret « Jeedom injoignable depuis N min ». null sinon.
     */
    val unreachableMinutes: Int? = null,
) {
    val currentPage: Page?
        get() = pages.getOrNull(pageIndex)

    val focusedTile: Tile?
        get() = currentPage?.tiles?.getOrNull(focusedIndex)

    /** Tuile en mode de choix, s'il y en a une. */
    val choiceTile: Tile?
        get() = choice?.let { c -> findTile(c.tileId) }

    /** Tuile en mode réglage, s'il y en a une. */
    val adjustTile: Tile?
        get() = adjust?.let { a -> findTile(a.tileId) }

    /** État signalé à Jeedom (`POST ?action=state`). */
    val tvState: TvState
        get() {
            // Le panneau en superposition compte comme un affichage : on y regarde une page.
            val panel = overlay is Overlay.Panel
            val questionOverlay = question?.inOverlay == true
            return TvState(
                visible = uiVisible || panel || questionOverlay,
                screenOn = screenOn,
                page = if (screen == Screen.Pages || panel) currentPage?.id else null,
                presence = presence,
                // Pas d'envoi de la position écran éteint (le champ absent la laisse inchangée) ; un
                // relevé de plus de 2 min est retiré à l'envoi (LocationPolicy.sendable, âge à l'envoi).
                location = location?.takeIf { screenOn },
            )
        }

    /**
     * Les fenêtres de l'application reçoivent elles-mêmes les touches : écran affiché, panneau
     * ou question en superposition. Sinon, une autre application a le focus de la télécommande.
     */
    val ownsRemoteKeys: Boolean
        get() = uiVisible || overlay is Overlay.Panel || question?.inOverlay == true

    /** Tableau des trains affiché (page `board` courante), s'il y en a un. */
    val currentBoard: Board?
        get() = currentPage?.takeIf { it.isBoard }?.board

    /**
     * Onglets : les pages non cachées, avec leur index dans [pages]. Une page cachée n'y figure
     * jamais, même affichée (ouverte par `show` ou une touche de couleur) : aucun onglet n'est alors
     * sélectionné.
     */
    val tabPages: List<IndexedValue<Page>>
        get() = pages.withIndex().filter { !it.value.hidden }

    /**
     * Index de la page voisine pour ◀ ▶ et CH+ / CH- ([step] = 1 ou -1), en boucle, sans les pages
     * cachées ; null s'il n'y en a aucune. Depuis une page cachée : la voisine dans l'ordre des pages.
     */
    fun neighbourPageIndex(step: Int): Int? {
        val visible = pages.indices.filter { !pages[it].hidden }
        if (visible.isEmpty()) return null
        val position = visible.indexOf(pageIndex)
        if (position >= 0) return visible[Math.floorMod(position + step, visible.size)]
        return if (step > 0) {
            visible.firstOrNull { it > pageIndex } ?: visible.first()
        } else {
            visible.lastOrNull { it < pageIndex } ?: visible.last()
        }
    }

    /** Première page non cachée (page d'accueil), ou null s'il n'y en a pas. */
    val firstVisiblePageIndex: Int?
        get() = pages.indexOfFirst { !it.hidden }.takeIf { it >= 0 }

    /**
     * Index de la page associée à la touche [key], ou null si la touche est inactive.
     * Sans `keys`, la touche rouge ouvre la première page (non cachée) et les autres ne font rien.
     */
    fun pageIndexFor(key: ColorKey): Int? {
        val keys = colorKeys
            ?: return if (key == ColorKey.Red) firstVisiblePageIndex else null
        val id = keys[key] ?: return null
        return pages.indexOfFirst { it.id == id }.takeIf { it >= 0 }
    }

    fun findTile(id: String): Tile? =
        pages.asSequence().flatMap { it.tiles }.firstOrNull { it.id == id }

    companion object {
        /** Colonnes de la grille de tuiles. */
        const val GRID_COLUMNS = 4

        /** [pageIndex] sans page affichée : toutes les pages sont cachées. */
        const val NO_PAGE = -1
    }
}
