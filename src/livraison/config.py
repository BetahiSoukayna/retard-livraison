"""Accès à la configuration (params.yaml) et aux chemins du projet.

- PROJECT_ROOT : dossier courant (là où l'on lance dvc, pytest, python -m ...),
  surchargeable par la variable d'environnement PROJECT_ROOT.
- PARAMS_PATH  : permet à Kubernetes de monter params.yaml depuis une ConfigMap.
- MODEL_DIR    : dossier du modèle EN LIGNE chargé par l'API.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


def project_root() -> Path:
    return Path(os.environ.get("PROJECT_ROOT", Path.cwd())).resolve()


def params_path() -> Path:
    return Path(os.environ.get("PARAMS_PATH", project_root() / "params.yaml"))


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_params(path: str | Path | None = None) -> dict[str, Any]:
    return _load(str(path or params_path()))


def model_dir() -> Path:
    return Path(os.environ.get("MODEL_DIR", project_root() / "models" / "production"))
