"""Constantes de l'intégration."""

from __future__ import annotations

DOMAIN = "tv_maison"
VERSION = "0.1.0"

CONF_TOKEN = "token"
DEFAULT_PORT = 8124
PAGES_DIR = "tv_maison"

# Le chemin et l'en-tête sont ceux du contrat (docs/api.md) : l'application les impose.
API_PATH = "/plugins/jeetvbe/core/php/api.php"
KEY_HEADER = "X-JEETVBE-KEY"

MAX_BODY = 65536
LONGPOLL_SECONDS = 25
ONLINE_SECONDS = 60
EXEC_WAIT_SECONDS = 8
