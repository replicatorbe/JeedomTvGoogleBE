package be.jeedomtv.view

import android.content.Context
import android.view.LayoutInflater
import androidx.annotation.OptIn
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.rtsp.RtspMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.ui.PlayerView
import androidx.tv.material3.Text
import be.jeedomtv.R
import be.jeedomtv.model.VideoUrl
import kotlinx.coroutines.delay

/** Pause avant une nouvelle tentative après une erreur de lecture. */
private const val RETRY_DELAY_MS = 5_000L

/**
 * Tentatives au plus (erreurs de lecture seulement) : au-delà, l'image de repli reste (la TV n'a
 * que deux décodeurs).
 */
private const val MAX_ATTEMPTS = 3

/**
 * Sans première image au bout de ce délai, « Vidéo indisponible » s'affiche (une caméra RTSP
 * injoignable peut laisser la connexion en attente plusieurs minutes), mais le lecteur continue :
 * un flux lent à démarrer (HLS par ffmpeg, RTSP à images clés espacées, 4G) finit par jouer, et
 * le mot disparaît à la première image. Ce délai ne compte pas comme une tentative échouée.
 */
internal const val VIDEO_START_TIMEOUT_MS = 8_000L

/** [Reconnecting] : le flux a joué puis s'est figé (mise en mémoire tampon) ; la dernière image reste. */
internal enum class VideoStatus { Connecting, Playing, Reconnecting, Failed }

/**
 * « Vidéo indisponible » (déjà affiché ou non) après [VIDEO_START_TIMEOUT_MS] sans première image :
 * affiché si la tentative se connecte encore. Le lecteur n'est pas arrêté pour autant.
 */
internal fun unavailableAfterStartTimeout(status: VideoStatus, unavailable: Boolean): Boolean =
    unavailable || status == VideoStatus.Connecting

/** « Vidéo indisponible » selon l'état du lecteur : affiché en erreur, retiré à la première image. */
internal fun unavailableOnStatus(status: VideoStatus, unavailable: Boolean): Boolean = when (status) {
    VideoStatus.Failed -> true
    VideoStatus.Playing -> false
    VideoStatus.Connecting, VideoStatus.Reconnecting -> unavailable
}

/** Seule une erreur de lecture est une tentative échouée (nouvelle tentative, au plus [MAX_ATTEMPTS]). */
internal fun countsAsFailedAttempt(status: VideoStatus): Boolean = status == VideoStatus.Failed

/**
 * Vidéo en direct (caméra RTSP, flux HLS), sans le son, pour un bandeau ou une question.
 *
 * - [placeholder] (photo jointe) s'affiche en attendant la première image, et en repli si le
 *   flux ne vient pas ; sans elle, un fond noir et un mot d'attente.
 * - Flux en erreur, ou sans image au bout de [VIDEO_START_TIMEOUT_MS] : « Vidéo indisponible »
 *   à la place de la vidéo (petite pilule sur la photo de repli), jusqu'à la première image ; seules
 *   les erreurs de lecture relancent le lecteur.
 * - Un seul lecteur, libéré dès que le composable disparaît (bandeau fermé, réponse envoyée) ou
 *   que l'écran passe en arrière-plan : le décodeur matériel est rendu aussitôt.
 * - L'URL n'est jamais écrite dans les journaux (identifiants des caméras).
 */
@Composable
fun LiveVideo(
    video: VideoUrl,
    placeholder: ImageBitmap?,
    modifier: Modifier = Modifier,
    /** true à la première image, false en attente ou en erreur (badge « EN DIRECT »). */
    onPlayingChange: (Boolean) -> Unit = {},
    /** Attente sans image de repli ; par défaut un mot (« Connexion… », « Vidéo indisponible »). */
    waiting: (@Composable (failed: Boolean) -> Unit)? = null,
    /** Fond tant que la vidéo n'est pas là (la carte de notification garde le sien). */
    background: Color = Color.Black,
) {
    Box(modifier.background(background), contentAlignment = Alignment.Center) {
        val context = LocalContext.current
        val lifecycleState by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
        val started = lifecycleState.isAtLeast(Lifecycle.State.STARTED)

        var attempt by remember(video) { mutableIntStateOf(0) }
        var status by remember(video) { mutableStateOf(VideoStatus.Connecting) }

        // Une tentative a échoué, ou se fait attendre : « Vidéo indisponible » jusqu'à la première image.
        var unavailable by remember(video) { mutableStateOf(false) }

        val player: ExoPlayer? = remember(video, started, attempt) {
            if (started && attempt < MAX_ATTEMPTS) createLivePlayerOrNull(context, video) else null
        }

        DisposableEffect(player) {
            if (player == null) return@DisposableEffect onDispose { }
            status = VideoStatus.Connecting
            val listener = object : Player.Listener {
                override fun onRenderedFirstFrame() {
                    status = VideoStatus.Playing
                }

                // Flux gelé (réseau, caméra) : le badge « EN DIRECT » ne doit pas mentir.
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (playbackState == Player.STATE_BUFFERING && status == VideoStatus.Playing) status = VideoStatus.Reconnecting
                    if (playbackState == Player.STATE_READY && status == VideoStatus.Reconnecting && player.isPlaying) status = VideoStatus.Playing
                }

                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    if (isPlaying && status == VideoStatus.Reconnecting) status = VideoStatus.Playing
                    if (!isPlaying && status == VideoStatus.Playing && player.playbackState == Player.STATE_BUFFERING) {
                        status = VideoStatus.Reconnecting
                    }
                }

                override fun onPlayerError(error: PlaybackException) {
                    // Le message d'erreur peut contenir l'URL : il n'est pas journalisé.
                    status = VideoStatus.Failed
                }
            }
            player.addListener(listener)
            onDispose {
                player.removeListener(listener)
                releaseQuietly(player)
            }
        }

        // Pas de première image à temps : « Vidéo indisponible », mais le lecteur continue de se connecter.
        LaunchedEffect(player) {
            if (player == null) return@LaunchedEffect
            delay(VIDEO_START_TIMEOUT_MS)
            unavailable = unavailableAfterStartTimeout(status, unavailable)
        }
        LaunchedEffect(status) {
            unavailable = unavailableOnStatus(status, unavailable)
        }

        // Nouvelle tentative après une erreur de lecture, quelques fois seulement ; le lecteur en
        // erreur est libéré par la recréation (clé `attempt`).
        LaunchedEffect(status, player) {
            if (countsAsFailedAttempt(status) && player != null) {
                delay(RETRY_DELAY_MS)
                attempt++
            }
        }

        if (player != null) {
            AndroidView(
                factory = { ctx -> createPlayerView(ctx) },
                update = { view -> view.player = player },
                onRelease = { view -> view.player = null },
                modifier = Modifier.fillMaxSize(),
            )
        }

        val playing = status == VideoStatus.Playing && player != null
        LaunchedEffect(playing) { onPlayingChange(playing) }
        // Reconnexion : la dernière image reste à l'écran, avec une pilule discrète.
        val reconnecting = status == VideoStatus.Reconnecting && player != null
        if (reconnecting) {
            Text(
                "Reconnexion…",
                color = Color.White,
                fontSize = 13.sp,
                modifier = Modifier
                    .align(Alignment.TopStart)
                    .padding(10.dp)
                    .background(Color.Black.copy(alpha = 0.55f), RoundedCornerShape(50))
                    .padding(horizontal = 10.dp, vertical = 3.dp),
            )
        }
        if (!playing && !reconnecting) {
            val failed = videoUnavailable(unavailable, status == VideoStatus.Failed, player == null)
            if (placeholder != null) {
                Image(placeholder, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
                // Sur la photo de repli : une petite pilule, la photo reste lisible.
                if (failed) UnavailablePill(Modifier.align(Alignment.TopStart).padding(10.dp))
            } else {
                if (waiting != null) {
                    waiting(failed)
                } else {
                    Text(if (failed) VIDEO_UNAVAILABLE else "Connexion…", color = JeedomTvColors.TextMuted, fontSize = 16.sp)
                }
            }
        }
    }
}

internal const val VIDEO_UNAVAILABLE = "Vidéo indisponible"

/**
 * « Vidéo indisponible » à la place de la vidéo : une tentative a échoué ou se fait attendre (délai
 * de [VIDEO_START_TIMEOUT_MS]), la tentative en cours est en erreur, ou il n'y a plus de lecteur
 * (tentatives épuisées, lecteur impossible à créer).
 */
internal fun videoUnavailable(alreadyFailed: Boolean, failedNow: Boolean, noPlayer: Boolean): Boolean =
    alreadyFailed || failedNow || noPlayer

/** Petite pilule « Vidéo indisponible », comme « Reconnexion… ». */
@Composable
private fun UnavailablePill(modifier: Modifier = Modifier) {
    Text(
        VIDEO_UNAVAILABLE,
        color = Color.White,
        fontSize = 13.sp,
        modifier = modifier
            .background(Color.Black.copy(alpha = 0.55f), RoundedCornerShape(50))
            .padding(horizontal = 10.dp, vertical = 3.dp),
    )
}

/**
 * Lecteur, ou null s'il ne peut pas être créé (décodeur absent, flux refusé d'emblée) : la carte
 * s'affiche quand même, avec « Vidéo indisponible ». Le message d'erreur n'est pas journalisé (URL).
 */
private fun createLivePlayerOrNull(context: Context, video: VideoUrl): ExoPlayer? = try {
    createLivePlayer(context, video)
} catch (e: RuntimeException) {
    android.util.Log.w("JeedomTv", "lecteur vidéo impossible à créer (${e.javaClass.simpleName})")
    null
}

/** Libère le lecteur sans jamais faire tomber la carte. */
private fun releaseQuietly(player: ExoPlayer) {
    try {
        player.release()
    } catch (e: RuntimeException) {
        android.util.Log.w("JeedomTv", "lecteur vidéo mal libéré (${e.javaClass.simpleName})")
    }
}

@OptIn(UnstableApi::class)
private fun createLivePlayer(context: Context, video: VideoUrl): ExoPlayer {
    // Petits tampons : la latence prime (sonnette, portail).
    val loadControl = DefaultLoadControl.Builder()
        .setBufferDurationsMs(500, 2_000, 250, 500)
        .build()
    val renderersFactory = DefaultRenderersFactory(context).setEnableDecoderFallback(true)
    val mediaSource = if (video.isRtsp) {
        // RTP sur TCP : bien plus fiable que l'UDP sur le Wi-Fi d'une TV (comme CameraOnTv).
        RtspMediaSource.Factory().setForceUseRtpTcp(true).createMediaSource(MediaItem.fromUri(video.url))
    } else {
        val item = MediaItem.Builder().setUri(video.url).apply {
            if (video.url.substringBefore('?').endsWith(".m3u8", ignoreCase = true)) setMimeType(MimeTypes.APPLICATION_M3U8)
        }.build()
        DefaultMediaSourceFactory(context).createMediaSource(item)
    }
    return ExoPlayer.Builder(context, renderersFactory)
        .setLoadControl(loadControl)
        .build()
        .apply {
            // Sans le son : la piste audio n'est même pas décodée.
            trackSelectionParameters = trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, true)
                .build()
            volume = 0f
            setMediaSource(mediaSource)
            playWhenReady = true
            prepare()
        }
}

/**
 * Vue du lecteur, en TextureView (voir res/layout/live_video_player.xml) : la vidéo est dessinée
 * dans la fenêtre comme toute autre vue, quels que soient l'ordre des fenêtres de superposition et
 * le moment où la surface est créée. Même vue pour le bandeau et pour la question.
 */
private fun createPlayerView(context: Context): PlayerView =
    LayoutInflater.from(context).inflate(R.layout.live_video_player, null, false) as PlayerView
