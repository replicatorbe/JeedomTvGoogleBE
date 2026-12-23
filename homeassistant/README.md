# Serveur Home Assistant pour l'application TV

Intégration `tv_maison` : elle sert à l'application Android TV les mêmes pages que le plugin Jeedom `jeetvbe`, à partir
des entités de Home Assistant. Elle respecte le même contrat ([`../docs/api.md`](../docs/api.md), schéma 1).
L'application n'est pas modifiée : sur la TV, seules l'adresse et la clé comptent.

## État

| Partie | État |
|---|---|
| Pages, commandes, valeurs en direct, état de la TV | fait, essayé avec l'application 0.14.0 sur émulateur |
| Notifications, questions, images, vidéo, barre d'état | fait, essayé sur émulateur (la vidéo reste à essayer sur une vraie caméra) |
| Présence, réveil, veille, infos de la maison | fait, essayé sur émulateur |
| Trains et météo | fait, essayé sur émulateur |
| Reprise des pages depuis Jeedom, écran de voiture | à faire |

Une TV parle à un seul serveur : ne basculez pas une TV qui utilise encore une fonction « à faire ».

## Installation

1. Copier `custom_components/tv_maison` dans le dossier `custom_components` de Home Assistant.
2. Copier `exemple/tv_salon.yaml` dans le dossier `tv_maison` de la configuration, sous le nom de la TV
   (« TV salon » donne `tv_salon.yaml`), puis l'adapter.
3. Redémarrer Home Assistant, puis Paramètres → Appareils et services → Ajouter → TV Maison.
   Une clé est proposée ; celle d'une TV déjà réglée peut être collée à la place.
4. Sur la TV, saisir l'adresse de Home Assistant avec le port (8124 par défaut) et la clé.

Après une modification des pages : action « TV Maison : recharger les pages ». Un fichier invalide est refusé avec un
message, et les pages précédentes restent affichées.

Le port est en HTTP, comme avec Jeedom : il est prévu pour le réseau local et ne doit pas être ouvert sur Internet.

## Tuiles

Une entité suffit dans le cas courant : les actions, les bornes et les choix en sont déduits.

| Type | Entités comprises |
|---|---|
| `switch` | lumière, prise, interrupteur, ventilateur, climatiseur, verrou, volet, automatisation… |
| `shutter` | volet ; réglage de position s'il la connaît |
| `slider` | climatiseur (consigne), nombre, lumière (%), ventilateur (%), volet (%) |
| `select` | liste de choix, mode de climatiseur |
| `scene`, `button` | scène, script, bouton, automatisation |
| `info` | toute entité, ou un attribut : `state: {entity: …, attribute: …}` |

- `actions` remplace ou complète une action déduite ; `$value` y prend la valeur choisie.
- `labels` traduit une valeur affichée, par exemple `labels: {on: Ouverte, off: Fermée}`. Un bouton n'affiche un état que
  si `state` est donné.
- La confirmation est imposée pour un verrou, une alarme, un portail ou un garage. Une commande faite d'un script au nom
  neutre n'est pas reconnue : y mettre `confirm: true`. Une tuile à l'icône `camera` sans entité n'est pas confirmée : elle montre,
  elle n'ouvre pas.

## Messages

Sans champ `tv`, un message va à toutes les TV en ligne dont l'écran est allumé. Une TV éteinte ne montre jamais un
ancien message : un ordre non livré est abandonné après 60 s. `broadcast: false` dans le fichier d'une TV l'exclut de
ces diffusions ; elle reste joignable par son nom.

```yaml
- action: tv_maison.notify
  data:
    title: Lave-linge
    message: Le programme est terminé
    icon: mdi:washing-machine
    tag: linge # la prochaine notification « linge » remplace celle-ci ; tv_maison.dismiss la retire
```

`tv_maison.ask` attend la réponse et la rend à l'automatisation :

```yaml
- action: tv_maison.ask
  data:
    message: On sonne au portail. Ouvrir ?
    answers: [Ignorer, Ouvrir]
    timeout: 45
    image: camera.entree
    video: camera.entree
  response_variable: reponse
- if: "{{ reponse.result == 'answered' and reponse.answer == 'Ouvrir' }}"
  then:
    - action: button.press
      target: {entity_id: button.portail}
```

`result` vaut `answered`, `timeout` (pas de réponse), `no_tv` (aucune TV allumée) ou `replaced` (une autre question a pris
la place). Seul `answered` porte un choix. Sur plusieurs TV, la première réponse gagne et les autres TV l'affichent.

- `show_page` et `exit` affichent une page ou rendent la main au programme ; la TV doit être nommée.
- **Image** : caméra, entité image, fichier d'un dossier autorisé (`/local/…` pour `www`) ou adresse du réseau local ;
  JPEG ou PNG, 5 Mo au plus.
- **Vidéo** : caméra, adresse de flux, ou nom défini dans `tv_maison/_videos.yaml`, par exemple
  `entree: !secret flux_entree`. La TV lit le flux elle-même : elle reçoit donc l'adresse, identifiants compris.
- Une image ou une vidéo indisponible n'empêche pas le message de partir ; la raison est au journal.

## Présence et infos de la maison

La TV mesure si une personne s'en sert (touches, lecture, application ouverte) et le dit à Home Assistant : « En usage »,
« Reprise en main », « Lecture en cours », « Allumée par ». Ces mesures demandent les permissions accordées par
`tools/setup-tv.sh`.

**Règle d'or : la maison n'éteint que ce qu'elle a allumé, si personne n'y a touché et si aucune question n'attend.** Dans
le doute, la TV reste allumée. Sans `info`, `wake` ou `sleep`, elle n'est jamais allumée ni éteinte.

`tv_maison.info` confie une info à la TV, qui la montre au bon moment :

```yaml
- action: tv_maison.info
  data:
    tv: TV salon
    title: Poubelles
    message: Sortir le bac jaune
    priority: important
    duration: "00:30:00" # ou until: "21:00"
```

| Priorité | TV éteinte |
|---|---|
| `info` (par défaut) | attend qu'une personne allume la TV |
| `important` | allume la TV si `wake_if` est vrai et hors heures calmes, sinon attend |
| `urgent` | allume toujours la TV |

- Sans `page`, l'info est une notification, rappelée dans la barre d'état jusqu'à sa fin. Avec `page`, la page s'affiche en
  plein écran si la TV est libre, et devient un message discret si quelqu'un la regarde.
- Une info renvoyée à l'identique est prolongée sans être réaffichée. Même `key` et autre texte : elle est remplacée.
- `remove_info` retire une info avant sa fin. Après la dernière, une TV allumée pour elles retourne en veille.
- `wake` allume l'écran. `sleep` applique la règle d'or ; `force: true` éteint sans condition.

Réglages facultatifs, dans le fichier de la TV :

```yaml
presence:
  power: remote.tv_salon # allume ou éteint la TV quand l'application ne le peut pas (veille profonde)
  wake_if: "{{ is_state('group.famille', 'home') }}"
  quiet: {from: "22:30", to: "07:00"}
```

## Trains et météo

Chaque trajet d'un tableau crée aussi deux entités, sans interroger iRail une fois de plus :

- capteur « Prochain train … » : départ prévu, avec en attributs `delay` (minutes), `canceled`, `platform`,
  `platform_changed`, `summary`, `real`, `arrival`, `duration`, `transfers`, `occupancy`, et le train de repli
  (`fallback`, `fallback_time`, `fallback_vehicle`), premier train encore prenable après lui dans le même créneau ;
- capteur « Trajet perturbé … » : allumé si un train à venir du créneau est supprimé ou dépasse le seuil de retard, si le
  prochain change de voie ou porte une alerte. En attributs `trains`, `delayed`, `canceled`, `delay_max`, `message` et
  `last_update`.

Ils servent aux automatisations, par exemple une alerte de retard sur un téléphone. Le bouton « Actualiser les trains »
relit les trajets tout de suite, au plus une fois toutes les 20 secondes. Après l'ajout d'un trajet, recharger
l'intégration.

Une page `type: board` montre, comme en gare, les prochains départs de 1 à 3 trajets, avec la météo du jour en tête :

```yaml
pages:
  - id: trains
    name: Trains
    type: board
    hidden: true # absente des onglets : ouverte par `show_page`, `info` ou une touche de couleur
    trains:
      - from: Namur # nom ou identifiant de la gare chez iRail
        to: Bruxelles-Central
        title: Namur → Bruxelles # facultatif
        start: "06:30" # créneau des trains montrés ; toute la journée par défaut
        end: "08:30"
        days: [mon, tue, wed, thu, fri] # tous les jours par défaut
        threshold: 3 # retard, en minutes, à partir duquel il est signalé ; 5 par défaut
        watch_before: 60 # minutes avant le créneau où la lecture passe à une par minute
    weather:
      entity: weather.maison
      city: Namur
      warning: binary_sensor.weather_warning_maison # facultatif : vigilances d'IRM KMI
      rain: {entity: camera.radar_maison, attribute: hint} # facultatif : phrase sur la pluie à venir
```

- Les horaires viennent d'[iRail](https://docs.irail.be), service gratuit : une lecture par minute dans le créneau et son
  avance, une par heure sinon, aucune de 1 h à 5 h. Plusieurs TV sur le même trajet partagent la même lecture. Seules les
  gares, la date et l'heure sont envoyées.
- Une fois le créneau passé, le tableau montre celui du prochain jour choisi.
- En panne, les derniers horaires connus restent affichés, avec l'heure de leur lecture.
- La météo fonctionne avec toute entité `weather`.

## Barre d'état

Une petite barre reste affichée par-dessus les programmes. Elle se décrit dans le fichier de la TV, au bloc `status`
(voir l'exemple). `visible`, `text`, `icon` et les couleurs acceptent un modèle Home Assistant.

`tv_maison.set_indicator` ajoute un indicateur depuis une automatisation, avec une durée facultative ; il survit à un
redémarrage. `tv_maison.remove_indicator` le retire. Un indicateur ajouté avec l'`id` d'un indicateur du fichier prend sa
place.

## Développement

```
uv run --group test pytest
uv run --group test ruff check .
```

`layout.py`, `changes.py`, `orders.py`, `questions.py`, `status.py`,
`presence.py`,
`infos.py`, `trains.py` et `weather.py` contiennent les règles, sans Home Assistant ; `entities.py` traduit les entités ;
`television.py` gère une TV ; `server.py` répond à
l'application ; `irail.py` lit les horaires et `boards.py` assemble les tableaux ; `home.py` décide quand montrer, allumer et mettre en veille ;
`actions.py` porte les actions et `media.py` les images et vidéos.

Ce dossier reprend des règles du plugin `jeetvbe` et suit sa licence, AGPL-3.0.
