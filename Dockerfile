# syntax=docker/dockerfile:1
# =============================================================================
# Image de l'API. Construction en 2 étapes (multi-stage) :
#   1. "builder" installe les dépendances dans un virtualenv ;
#   2. l'image finale ne copie QUE ce virtualenv + le code + le modèle
#      -> pas de compilateur ni de cache pip : image plus petite et plus sûre.
# =============================================================================
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copier requirements.txt AVANT le code : tant qu'il ne change pas, Docker
# réutilise cette couche en cache (build en quelques secondes au lieu de minutes).
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml .
COPY src/ src/
RUN pip install --no-deps .

# -----------------------------------------------------------------------------
FROM python:3.12-slim

# Traçabilité : le hash de commit est injecté au build (--build-arg GIT_COMMIT=...)
ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.title="retard-livraison-api" \
      org.opencontainers.image.revision="${GIT_COMMIT}" \
      org.opencontainers.image.source="https://github.com/OWNER/retard-livraison"

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MODEL_DIR=/app/models/production \
    PARAMS_PATH=/app/params.yaml \
    GIT_COMMIT=${GIT_COMMIT}

# Utilisateur non-root : si l'application est compromise, l'attaquant n'est pas root.
RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY params.yaml .
# Le modèle est "cuit" dans l'image : image = code + modèle, version immuable.
# (En CI, il provient du registre de modèles S3 ; voir .github/workflows/cd.yml.)
COPY models/production/ models/production/

USER app
EXPOSE 8000

# Docker vérifie lui-même la santé du conteneur (Kubernetes utilisera ses propres sondes).
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "livraison.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
