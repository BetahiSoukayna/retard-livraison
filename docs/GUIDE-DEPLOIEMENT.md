# Guide de déploiement pas à pas (Windows)

Durée : environ 2 heures la première fois. Coût : environ 1,35 $/jour tant que
la VM existe. **N'oubliez pas l'étape 9 (destroy).**

Toutes les commandes se lancent dans PowerShell, depuis le dossier
`retard-livraison`, sauf indication contraire.

---

## Étape 0 — Installer les outils manquants

```powershell
winget install --id Hashicorp.Terraform -e
winget install --id Amazon.AWSCLI -e
```

**Fermez puis rouvrez PowerShell**, sinon les nouvelles commandes ne sont pas
trouvées. Vérifiez ensuite :

```powershell
terraform -version
aws --version
```

Créez une clé SSH. Elle servira à vous connecter à la VM, à vous et à la CD.
Appuyez sur Entrée aux questions ; une phrase de passe vide est nécessaire pour
la CD.

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\retard_livraison -C "retard-livraison"
```

Deux fichiers sont créés :
- `retard_livraison.pub` : la clé **publique**, que vous pouvez partager. Elle va dans Terraform.
- `retard_livraison` : la clé **privée**, qui doit rester **secrète**. Elle va uniquement dans les secrets GitHub.

## Étape 1 — Compte AWS (dans votre navigateur)

1. **Compte AWS** : https://aws.amazon.com. Une carte bancaire est demandée.
2. **Alerte de budget, en premier** : *Billing → Budgets → Create budget →
   Monthly cost budget*, montant **15 $**, avec votre e-mail. Si vous oubliez
   le destroy, vous serez prévenu.
3. **Utilisateur pour Terraform** : *IAM → Users → Create user*, nommé
   `terraform-admin`. Attachez la politique `AdministratorAccess`, puis
   *Security credentials → Create access key → Command Line Interface*.
   Notez les deux clés : elles ne s'affichent **qu'une fois**.
4. Dans PowerShell, configurez l'AWS CLI. Saisissez vous-même les clés, ne les
   collez jamais dans un chat ou un fichier du projet. Région : `eu-west-3`,
   format : `json`.

```powershell
aws configure
```

5. Vérifiez la connexion :

```powershell
aws sts get-caller-identity
```

## Étape 2 — Créer l'infrastructure (Terraform)

```powershell
cd infra\terraform
copy terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars
```

Remplissez `terraform.tfvars` (ce fichier est ignoré par Git) :
- `ssh_public_key` : le contenu de `$HOME\.ssh\retard_livraison.pub`. Pour l'afficher : `type $HOME\.ssh\retard_livraison.pub`.
- `admin_cidr` : votre IP suivie de `/32`. Pour la connaître : `curl.exe https://checkip.amazonaws.com`.
- `dvc_bucket_name` : un nom unique au monde, par exemple `retard-livraison-bs-2027`.

Lancez ensuite Terraform :

```powershell
terraform init
terraform plan
terraform apply
```

`terraform plan` permet de relire ce qui va être créé. Tapez `yes` quand
`terraform apply` le demande.

📸 **Capture pour le rapport** : la sortie de `apply`, puis un second
`terraform plan`, qui doit afficher « No changes ». Notez les sorties
(`public_ip`, `urls`, `ci_policy_arn`).

Attendez environ 3 minutes que k3s s'installe, puis vérifiez. Remplacez
`<IP>` par votre `public_ip` :

```powershell
ssh -i $HOME\.ssh\retard_livraison ubuntu@<IP> "cat /var/log/k3s-ready; sudo k3s kubectl get nodes"
```

## Étape 3 — Données et modèles vers S3

Depuis la racine du projet (`cd ..\..`) :

```powershell
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"
dvc remote add -d s3 s3://<bucket>/dvc
dvc push
aws s3 sync models/ s3://<bucket>/registry
git add .dvc/config
git commit -m "DVC : stockage S3"
```

## Étape 4 — Dépôt GitHub (privé)

```powershell
gh repo create retard-livraison --private --source . --push
git push origin demo-echec
```

## Étape 5 — Secrets Kubernetes (une fois, sur la VM)

**a. Jeton GitHub pour que la VM télécharge l'image privée.** Sur GitHub :
*Settings → Developer settings → Personal access tokens (classic)*, avec la
seule permission `read:packages`. Puis, en remplaçant `<IP>` et `<JETON>` :

```powershell
ssh -i $HOME\.ssh\retard_livraison ubuntu@<IP>
```

Une fois connecté à la VM, créez les trois secrets :

```bash
sudo k3s kubectl -n livraison create secret docker-registry ghcr-pull --docker-server=ghcr.io --docker-username=BetahiSoukayna --docker-password='<JETON>'
htpasswd -nbB ci '<MOT-DE-PASSE-MLFLOW>' > auth
sudo k3s kubectl -n livraison create secret generic mlflow-basic-auth --from-file=users=auth
rm auth
sudo k3s kubectl -n livraison create secret generic grafana-admin --from-literal=password='<MOT-DE-PASSE-GRAFANA>'
exit
```

Choisissez des mots de passe longs et notez-les.

## Étape 6 — Utilisateur AWS pour la CI (moindre privilège)

Dans la console : *IAM → Users → Create user*, nommé `ci-retard-livraison`.
Attachez **uniquement** la politique dont l'ARN est `ci_policy_arn` (sortie de
Terraform), puis créez une clé d'accès.

## Étape 7 — Secrets et variables GitHub

Les commandes `gh secret set` demandent la valeur et la gardent masquée.
Rien n'est écrit dans un fichier.

```powershell
gh secret set AWS_ACCESS_KEY_ID          # clé de ci-retard-livraison (pas celle de terraform-admin)
gh secret set AWS_SECRET_ACCESS_KEY
gh secret set MLFLOW_USERNAME            # ci
gh secret set MLFLOW_PASSWORD            # le mot de passe MLflow de l'étape 5
Get-Content $HOME\.ssh\retard_livraison -Raw | gh secret set VM_SSH_KEY
```

```powershell
gh variable set VM_HOST --body "<IP>"
gh variable set AWS_REGION --body "eu-west-3"
gh variable set DVC_BUCKET --body "<bucket>"
gh variable set MLFLOW_TRACKING_URI --body "http://mlflow.<IP>.nip.io"
```

## Étape 8 — SonarQube Cloud

1. Ouvrez https://sonarcloud.io, choisissez *Log in with GitHub*, puis importez
   le dépôt `retard-livraison`.
2. *Administration → Analysis Method* : désactivez **Automatic Analysis**. La CI
   s'en charge.
3. *My Account → Security* : générez un jeton, puis enregistrez-le :

```powershell
gh secret set SONAR_TOKEN
```

4. Dans `sonar-project.properties`, remplacez les deux `REMPLACER…` par votre
   organisation et votre clé de projet (affichées sur SonarCloud), puis commitez.

## Étape 9 — Premier déploiement, puis démonstrations

Lancez la CD et suivez son exécution. Le premier run construit l'image, la
déploie, et installe MLflow, Prometheus et Grafana.

```powershell
gh workflow run CD
gh run watch
```

Ouvrez ensuite `http://app.<IP>.nip.io`, puis lancez les démonstrations du
rapport :

| Démonstration | Comment |
|---|---|
| CI bloquante | branche `test-casse` : modifiez une assertion d'un test, `gh pr create`, CI rouge ; corrigez, CI verte |
| Quality Gate | même principe, avec du code dupliqué non testé |
| README seul | modifiez le README sur `main`, push : aucun workflow ne démarre |
| Réentraînement | modifiez `params.yaml` (ou publiez de nouvelles données) via une PR, fusionnez : retrain, build et deploy s'enchaînent seuls |
| Échec contrôlé | PR depuis `demo-echec` (données D3), fusionnez : job retrain rouge, `/model-card` affiche toujours v3 |
| Pod supprimé | `sudo k3s kubectl -n livraison delete pod -l app=retard-api --wait=false`, puis `get pods -w` |
| Rollback | *Actions → Rollback → Run workflow* |
| Alerte | 5 saisies invalides, puis Grafana et Prometheus (alerte déclenchée puis résolue) |
| Autre machine | ouvrez l'URL depuis votre téléphone en 4G |

📸 Faites une capture à chaque étape, et notez les liens des runs dans
`docs/rapport.html`.

## Étape 10 — Tout détruire (obligatoire)

```powershell
cd infra\terraform
terraform destroy
```

Tapez `yes`. Vérifiez ensuite dans la console EC2 qu'il ne reste aucune
instance. Supprimez aussi les clés d'accès des deux utilisateurs IAM.
