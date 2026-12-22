# Serveur Home Assistant pour l'application TV

Intégration `tv_maison` : elle sert à l'application Android TV les mêmes pages que le plugin Jeedom `jeetvbe`, à partir
des entités de Home Assistant. Elle respecte le même contrat ([`../docs/api.md`](../docs/api.md), schéma 1).
L'application n'est pas modifiée : sur la TV, seules l'adresse et la clé comptent.

## État

| Partie | État |
|---|---|
| Pages, commandes, valeurs en direct, état de la TV | fait, essayé avec l'application 0.14.0 sur émulateur |
| Notifications, questions, images, vidéo, barre d'état | à faire |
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

## Développement

```
uv run --group test pytest
uv run --group test ruff check .
```

`layout.py` et `changes.py` contiennent les règles, sans Home Assistant ; `entities.py` traduit les entités ;
`television.py` gère une TV ; `server.py` répond à l'application.

Ce dossier reprend des règles du plugin `jeetvbe` et suit sa licence, AGPL-3.0.
