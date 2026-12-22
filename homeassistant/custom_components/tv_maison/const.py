"""Constantes de l'intégration."""

from __future__ import annotations

DOMAIN = "tv_maison"
VERSION = "0.4.0"
DATA_QUESTIONS = "tv_maison_questions"
DATA_LOCK = "tv_maison_lock"
DATA_TRAINS = "tv_maison_trains"
SIGNAL_TRAINS = "tv_maison_trains"

CONF_TOKEN = "token"
DEFAULT_PORT = 8124
PAGES_DIR = "tv_maison"
VIDEOS_FILE = "_videos.yaml"

# Le chemin et l'en-tête sont ceux du contrat (docs/api.md) : l'application les impose.
API_PATH = "/plugins/jeetvbe/core/php/api.php"
KEY_HEADER = "X-JEETVBE-KEY"

MAX_BODY = 65536
LONGPOLL_SECONDS = 25
ONLINE_SECONDS = 60
EXEC_WAIT_SECONDS = 8
