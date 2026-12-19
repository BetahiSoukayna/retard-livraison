variable "project" {
  description = "Préfixe des noms de ressources"
  type        = string
  default     = "retard-livraison"
}

variable "region" {
  description = "Région AWS (eu-west-3 = Paris, la plus proche du Maroc avec eu-south-2 Espagne)"
  type        = string
  default     = "eu-west-3"
}

variable "instance_type" {
  description = "t3.medium (4 Go) : k3s (~600 Mo) + 2 pods API + MLflow + Prometheus/Grafana. t3.small (2 Go) est trop juste."
  type        = string
  default     = "t3.medium"
}

variable "ssh_public_key" {
  description = "Contenu de votre clé publique SSH (ex. ~/.ssh/id_ed25519.pub)"
  type        = string
}

variable "admin_cidr" {
  description = "Votre IP publique en /32 : seule autorisée en SSH et sur l'API Kubernetes (ex. 196.12.34.56/32)"
  type        = string
  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && var.admin_cidr != "0.0.0.0/0"
    error_message = "Donnez un CIDR valide et restreint (pas 0.0.0.0/0) : ouvrir SSH au monde entier est dangereux."
  }
}

variable "ssh_open_for_github_actions" {
  description = <<-EOT
    Les runners GitHub hébergés ont des IP changeantes : pour que la CD puisse
    se connecter en SSH, le port 22 doit être ouvert à tous. Le risque est
    limité (Ubuntu sur AWS n'accepte que l'authentification par clé), mais
    l'alternative plus sûre est un runner auto-hébergé sur la VM (false ici).
  EOT
  type        = bool
  default     = true
}

variable "dvc_bucket_name" {
  description = "Nom GLOBALEMENT unique du bucket S3 pour DVC (ex. retard-livraison-<vos-initiales>-2027)"
  type        = string
}
