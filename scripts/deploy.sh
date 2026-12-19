#!/usr/bin/env bash
# =============================================================================
# Déploiement sur k3s, exécuté SUR LA VM par la CD (via SSH) :
#   sudo bash /tmp/deploy.sh <image@digest> <ip-publique> <sha-commit>
# Fichiers attendus dans /tmp : k8s/, monitoring/ (copiés par scp).
# Si le rollout échoue (sondes KO, image introuvable...), retour automatique
# à la révision précédente et code de sortie 1 (=> le workflow est rouge).
# =============================================================================
set -euo pipefail
IMAGE="$1"; HOST="$2"; SHA="$3"
K="k3s kubectl"
NS=livraison
cd /tmp

$K apply -f k8s/namespace.yaml

# Les secrets doivent exister (créés une fois à la main, voir k8s/secrets.example.yaml)
for s in ghcr-pull mlflow-basic-auth grafana-admin; do
  $K -n $NS get secret "$s" >/dev/null 2>&1 || { echo "Secret manquant : $s (voir k8s/secrets.example.yaml)"; exit 1; }
done

# Configuration de la supervision : même source que la version locale (monitoring/)
cm() { $K -n $NS create configmap "$1" "${@:2}" --dry-run=client -o yaml | $K apply -f -; }
cm prometheus-config --from-file=prometheus.yml=monitoring/k8s-prometheus.yml --from-file=alerts.yml=monitoring/alerts.yml
cm alertmanager-config --from-file=alertmanager.yml=monitoring/alertmanager.yml
cm grafana-datasources --from-file=prometheus.yml=monitoring/k8s-grafana-datasource.yml
cm grafana-dashboard-providers --from-file=monitoring/grafana/provisioning/dashboards/dashboards.yml
cm grafana-dashboards --from-file=monitoring/grafana/dashboards/retard-api.json

# Rendu des manifests : image par DIGEST + nom d'hôte nip.io
mkdir -p rendered
for f in k8s/api.yaml k8s/mlflow.yaml k8s/monitoring.yaml; do
  sed -e "s#__IMAGE__#${IMAGE}#g" -e "s#__HOST__#${HOST}#g" "$f" > "rendered/$(basename "$f")"
done
$K apply -f rendered/
# Redémarre la supervision pour relire une configuration modifiée
$K -n $NS rollout restart deployment/monitoring

# Trace lisible dans `kubectl rollout history`
$K -n $NS annotate deployment/retard-api kubernetes.io/change-cause="commit ${SHA} image ${IMAGE}" --overwrite

if ! $K -n $NS rollout status deployment/retard-api --timeout=240s; then
  echo "ÉCHEC du rollout : retour à la révision précédente"
  $K -n $NS rollout undo deployment/retard-api
  $K -n $NS rollout status deployment/retard-api --timeout=240s || true
  exit 1
fi
$K -n $NS get pods -o wide
$K -n $NS rollout history deployment/retard-api | tail -5
