"""
Configuration du logging — format texte (dev) ou JSON structuré (prod).

Le format JSON facilite l'ingestion par une stack d'observabilité
(Loki, ELK, Datadog…) : chaque ligne est un objet JSON parsable.
"""

import json
import logging


class JsonFormatter(logging.Formatter):
    """Formate chaque enregistrement de log en une ligne JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(log_level: str = "INFO", log_format: str = "text") -> None:
    """
    Configure le logger racine selon le niveau et le format souhaités.

    Args:
        log_level: niveau ("DEBUG", "INFO", "WARNING"…).
        log_format: "json" pour des logs structurés, sinon format texte lisible.
    """
    handler = logging.StreamHandler()
    if log_format.lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
            datefmt="%H:%M:%S",
        ))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(log_level.upper())
