# Retard de livraison — prédiction et chaîne MLOps complète

Le **gestionnaire logistique** d'un e-commerçant saisit une commande : catégorie,
poids, dimensions, prix, frais de port, distance vendeur-client, état du vendeur,
mois et **délai annoncé au client**. L'application répond **« en retard »** ou
**« à l'heure »**, avec la probabilité et la version du modèle. Le gestionnaire
peut alors prévenir le client ou changer de transporteur **avant** le retard.

- **Données** : *Brazilian E-Commerce Public Dataset by Olist* (Kaggle, 2018,
  licence CC BY-NC-SA 4.0), environ 100 000 commandes réelles anonymisées
  (Brésil, 2016-2018). Après nettoyage : 86 384 commandes d'un seul article,
  dont 6,9 % sont en retard.
- **Modèle** : `RandomForestClassifier` (scikit-learn). Le seuil de décision est
  choisi sur un jeu de validation. Aucune fuite de données : seules les
  informations connues **au moment de la commande** sont utilisées.

![Architecture](docs/architecture.png)

## Versions du modèle (rejouées localement)

Toutes les versions sont évaluées sur le **même jeu de test fixe** (17 277
commandes).

| Version | Données | Config | PR-AUC | F1 retard | Décision |
|---|---|---|---|---|---|
| v1 | D1 (≤ 2017, 31 136 cmd) | C1 `max_depth=5` | 0,121 | 0,170 | promue (premier modèle ≥ 1,5 × hasard) |
| v2 | D2 (+ 2018, 69 107 cmd) | C1 | 0,181 | 0,251 | promue (scénario A : nouvelles données) |
| v3 | D2 | C2 `max_depth=8` | 0,191 | 0,268 | **promue, en ligne** (scénario B : config) |
| — | D3 (étiquettes bruitées) | C2 | 0,162 | 0,207 | **refusée** : échec contrôlé, v3 conservée |

**Règle de promotion** (`params.yaml`). Le premier modèle doit atteindre une
PR-AUC d'au moins 1,5 fois le taux de retard. Ensuite, un candidat ne remplace
le modèle en ligne que s'il fait **au moins aussi bien en PR-AUC ET en F1**, sur
le même jeu de test. Un refus renvoie le code de sortie 2 : le pipeline
s'arrête et rien n'est déployé.

> **Honnêteté sur la performance.** Les vraies causes des retards (transporteur,
> grèves, météo) ne figurent pas dans les données. Environ 1 alerte sur 5
> correspond à un vrai retard, soit une précision environ 3 fois supérieure au
> hasard. C'est un **outil d'aide à la décision**, pas un oracle.

## Prérequis

| Outil | Version | Usage |
|---|---|---|
| Python | 3.12 | code, tests, pipeline |
| Git | ≥ 2.40 | versionnement |
| Docker Desktop | ≥ 24 | image, pile de supervision locale |
| Terraform | ≥ 1.6 | infrastructure AWS (déploiement uniquement) |
| AWS CLI | v2 | identifiants AWS (`aws configure`) |
| Comptes | GitHub, SonarQube Cloud, AWS | CI/CD, qualité, hébergement |

## Démarrage local (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt -r requirements-pipeline.txt
.\.venv\Scripts\python -m pip install --no-deps -e .
.\.venv\Scripts\python -m playwright install chromium
```

**Données** : téléchargez le zip Olist sur Kaggle (compte gratuit), puis
déposez-le dans `data\raw\archive.zip` et décompressez-le dans
`data\raw\olist\`. Si un remote DVC est configuré, `dvc pull` suffit.

```powershell
.\.venv\Scripts\python -m livraison.build              # assemble les 6 tables -> data/interim/orders.csv
.\.venv\Scripts\python -m livraison.datasets test      # jeu de test fixe
.\.venv\Scripts\python -m livraison.datasets publish D1   # D1, D2 ou D3 -> data/train
```

## Tester

```powershell
.\.venv\Scripts\python -m pytest -v                    # 57 tests : unitaires, intégration, e2e (Playwright)
.\.venv\Scripts\python -m pytest -v -m "not e2e"       # sans navigateur
.\.venv\Scripts\ruff check src tests scripts
```

## Entraîner (pipeline DVC + MLflow)

```powershell
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"      # DVC appelle `python` : celui du projet
$env:MLFLOW_TRACKING_URI = "sqlite:///mlflow.db"
dvc repro                                        # validate -> train -> règle de promotion
mlflow ui --backend-store-uri sqlite:///mlflow.db   # http://localhost:5000
```

`dvc repro` ne relance que ce qui a changé : données (`data/train.dvc`),
`params.yaml` ou code du pipeline. Une modification du README ne relance rien.

## Lancer l'application

```powershell
.\.venv\Scripts\python -m uvicorn livraison.api:app --port 8001   # http://localhost:8001
```

| Route | Rôle |
|---|---|
| `GET /` | page web du gestionnaire |
| `POST /predict` | `{"late", "prediction", "probability", "model_version"}`, ou 400/422 avec des messages en français |
| `GET /health` | santé (sondes Kubernetes) |
| `GET /model-card` | fiche du modèle chargé : `model_version`, `architecture`, `config`, `params`, `dataset_version`, `dvc_hash`, `git_commit`, `mlflow_run_id`, `metrics` |
| `GET /metrics` | métriques Prometheus (volume, latence, erreurs) |
| `GET /docs` | documentation interactive de l'API |

## Construire l'image et superviser (Docker)

```powershell
docker compose up -d --build
```

- API : http://localhost:8001
- Grafana : http://localhost:3001
- Prometheus : http://localhost:9091 (onglet *Alerts*)
- Alertmanager : http://localhost:9094

**Démonstration d'alerte** : envoyez 5 saisies invalides en moins d'une minute.
L'alerte `TropDEntreesRejetees` passe à *firing*, puis revient à la normale
environ une minute après les rejets.

```powershell
docker compose down
```

## Déployer sur AWS (avec VOS identifiants)

1. **Infrastructure** :

   ```powershell
   cd infra/terraform
   copy terraform.tfvars.example terraform.tfvars   # remplir : clé SSH, votre IP, nom du bucket
   terraform init
   terraform plan
   terraform apply
   ```

   Un second `terraform plan` doit afficher *No changes*.
2. **Données et registre vers S3** :

   ```powershell
   dvc remote add -d s3 s3://<bucket>/dvc
   dvc push
   aws s3 sync models/ s3://<bucket>/registry
   ```

3. **Secrets Kubernetes**, une seule fois, sur la VM : voir `k8s/secrets.example.yaml`.
4. **GitHub**, dans *Settings > Secrets and variables > Actions* :

   | Type | Nom |
   |---|---|
   | Secrets | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (utilisateur IAM avec la politique `ci_policy_arn`), `VM_SSH_KEY`, `SONAR_TOKEN`, `MLFLOW_USERNAME`, `MLFLOW_PASSWORD` |
   | Variables | `VM_HOST` (IP publique), `AWS_REGION`, `DVC_BUCKET`, `MLFLOW_TRACKING_URI` (`http://mlflow.<IP>.nip.io`) |

5. **SonarQube Cloud** : remplir `sonar-project.properties`.
6. **Pousser sur `main`** : la CD construit l'image, la déploie, lance le smoke
   test et affiche la traçabilité (commit → run → digest → pod).

Accès : `http://app.<IP>.nip.io`, `http://grafana.<IP>.nip.io`,
`http://mlflow.<IP>.nip.io`.

## Revenir à la version précédente

- Avec GitHub : *Actions > Rollback > Run workflow*. Laissez le champ vide pour
  revenir à la révision précédente, ou indiquez le SHA d'un commit.
- Directement sur la VM :

  ```bash
  sudo k3s kubectl -n livraison rollout history deployment/retard-api
  sudo k3s kubectl -n livraison rollout undo deployment/retard-api                  # révision précédente
  sudo k3s kubectl -n livraison rollout undo deployment/retard-api --to-revision=3  # révision précise
  ```

- Le déploiement revient aussi **automatiquement** en arrière si le rollout
  échoue (`scripts/deploy.sh`).

## Détruire (à faire à la fin de la démonstration)

```powershell
cd infra/terraform
terraform destroy
```

Cette commande supprime la VM, l'IP, le réseau et le bucket S3. Supprimez
ensuite les images sur ghcr.io (*Packages*) si besoin.

## Mesures et coût

Mesures dans `reports/measures.json`, obtenues avec `python scripts/measure.py` :

| Mesure | Valeur |
|---|---|
| Durée d'entraînement sur D2 (69 107 commandes) | C1 : 1,7 s · C2 : 2,8 s (médianes, PC portable) |
| Mémoire du modèle chargé | ≈ 4 Mo ; processus API ≈ 180 Mo ; conteneur ≈ 130 Mo |
| Latence d'une prédiction | p50 ≈ 14 ms, p95 ≈ 28 ms |
| Stockage | zip brut 43 Mo · D2 8 Mo · test 2 Mo · un modèle 0,8 Mo · image Docker 720 Mo |

Coût estimé dans `eu-west-3` (Paris), à vérifier sur la calculatrice AWS :

| Poste | Coût |
|---|---|
| t3.medium | ≈ 0,047 $/h |
| IPv4 publique | ≈ 0,005 $/h |
| Disque 30 Go gp3 | ≈ 0,09 $/jour |
| S3 (< 100 Mo) | négligeable |
| **Total** | **≈ 1,35 $/jour, soit ≈ 10 $ pour 7 jours de démonstration** |

Sans GPU : un entraînement prend moins de 3 secondes sur un processeur.

## Arborescence

```
src/livraison/   build (tables -> commandes) · datasets (D1/D2/D3) · features · validate_data
                 train (+ registre v1/v2/v3) · promotion · validation (4xx) · api · static/index.html
tests/           unit · integration · e2e (Playwright)
scripts/         smoke_test · measure · deploy.sh (k3s) · make_demo_model (CI)
.github/workflows/  ci.yml (PR) · cd.yml (main) · rollback.yml
k8s/             api · mlflow · monitoring · namespace · secrets.example
infra/terraform/ VPC, Security Group, EC2 k3s, IP fixe, S3, IAM
monitoring/      Prometheus, alertes, Alertmanager, Grafana
docs/            architecture, rapport (PDF), captures
```

> Démonstration CI/CD du 01/01/2027 : modification du seul README, sans réentraînement ni redéploiement (paths-ignore).

