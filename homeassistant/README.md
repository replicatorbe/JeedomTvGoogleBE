# Serveur Home Assistant pour l'application TV

Intégration `tv_maison` : elle sert à l'application Android TV les mêmes pages que le plugin Jeedom `jeetvbe`, à partir
des entités de Home Assistant. Elle respecte le même contrat ([`../docs/api.md`](../docs/api.md), schéma 1).
L'application n'est pas modifiée : sur la TV, seules l'adresse et la clé comptent.

## État

| Partie | État |
|---|---|
| Pages, commandes, valeurs en direct, état de la TV | fait, essayé avec l'application 0.14.0 sur émulateur |
| Notifications, questions, images, vidéo, barre d'état | fait, essayé sur émulateur (la vidéo reste à essayer sur une vraie caméra) |
| Présence, réveil, veille, trains et météo | à faire |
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
- `labels` traduit une valeur affichée, par exemple `labels: {on: Ouverte, off: Fermée}`.
- La confirmation est imposée pour un verrou, une alarme, un portail ou un garage. Une commande faite d'un script au nom
  neutre n'est pas reconnue : y mettre `confirm: true`.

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

`layout.py`, `changes.py`, `orders.py`, `questions.py` et `status.py` contiennent les règles, sans Home Assistant ; `entities.py` traduit les entités ;
`television.py` gère une TV ; `server.py` répond à
l'application ; `actions.py` porte les actions et `media.py` les images et vidéos.

Ce dossier reprend des règles du plugin `jeetvbe` et suit sa licence, AGPL-3.0.
