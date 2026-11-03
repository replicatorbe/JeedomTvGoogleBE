package be.jeedomtv.view

import android.app.UiModeManager
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import be.jeedomtv.controller.RemoteCommand
import be.jeedomtv.controller.TouchCommand

/**
 * Appuis tactiles transmis au contrôleur. Sans fournisseur (écran de veille, aperçus) : ignorés.
 * Les vues ne prennent jamais le focus Compose : un appui passe, comme une touche, par le contrôleur.
 */
internal val LocalTouch = staticCompositionLocalOf<(TouchCommand) -> Unit> { {} }

/**
 * Rappels des touches de la télécommande affichés (« ◀▶▲▼ naviguer · OK activer… », chiffres
 * des tuiles, « OK » / « Retour » sur les boutons) : sur une TV, ou sans écran tactile. Sur un
 * écran tactile seul (boîtier de voiture), ils sont remplacés par des boutons à toucher.
 */
internal val LocalRemoteHints = staticCompositionLocalOf { true }

/** Rappels de la télécommande à afficher ? Toujours sur une TV ; ailleurs, seulement sans écran tactile. */
fun showsRemoteHints(television: Boolean, leanback: Boolean, touchscreen: Boolean): Boolean =
    television || leanback || !touchscreen

/** [showsRemoteHints] pour l'appareil : mode d'interface TV, leanback, écran tactile. */
fun Context.showsRemoteHints(): Boolean {
    val uiMode = getSystemService(UiModeManager::class.java)?.currentModeType
    return showsRemoteHints(
        television = uiMode == Configuration.UI_MODE_TYPE_TELEVISION,
        leanback = packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK),
        touchscreen = packageManager.hasSystemFeature(PackageManager.FEATURE_TOUCHSCREEN),
    )
}

/** Fournit aux vues la destination des appuis et le choix des rappels de la télécommande. */
@Composable
fun TouchInput(onTouch: (TouchCommand) -> Unit, content: @Composable () -> Unit) {
    val context = LocalContext.current
    val hints = remember(context) { context.showsRemoteHints() }
    CompositionLocalProvider(LocalTouch provides onTouch, LocalRemoteHints provides hints, content = content)
}

/**
 * Appui (tap) sur l'élément : [command] part au contrôleur. Ni effet visuel ni focus Compose (au
 * contraire de `clickable`) : la sélection reste portée par l'état, la télécommande n'est pas touchée.
 */
internal fun Modifier.onTouch(command: TouchCommand): Modifier = composed {
    val send = LocalTouch.current
    val target by rememberUpdatedState(command)
    pointerInput(send) { detectTapGestures(onTap = { send(target) }) }
}

/** Appui équivalent à la touche [command] de la télécommande. */
internal fun Modifier.onTouchKey(command: RemoteCommand): Modifier = onTouch(TouchCommand.Key(command))

/**
 * Jauge du mode réglage : un appui ou un glissement donne la fraction de largeur touchée au
 * contrôleur ([TouchCommand.Gauge]). Marge verticale de toucher : la jauge ne fait que 14 dp.
 */
internal fun Modifier.onGaugeTouch(): Modifier = composed {
    val send = LocalTouch.current
    fun fraction(x: Float, width: Int) = if (width > 0) (x / width).toDouble().coerceIn(0.0, 1.0) else 0.0
    val touch = this
        .pointerInput(send) { detectTapGestures(onTap = { send(TouchCommand.Gauge(fraction(it.x, size.width))) }) }
        .pointerInput(send) {
            detectHorizontalDragGestures { change, _ -> send(TouchCommand.Gauge(fraction(change.position.x, size.width))) }
        }
    // Marge seulement sur un écran tactile seul : avec la télécommande, la mise en page ne change pas.
    if (LocalRemoteHints.current) touch else touch.padding(vertical = 12.dp)
}

/** Absorbe les appuis : le fond d'une boîte posée sur un voile tactile ne le traverse pas. */
internal fun Modifier.absorbTouch(): Modifier = pointerInput(Unit) { detectTapGestures { } }
