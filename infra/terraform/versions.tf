terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
  # Pour un travail en équipe, stocker l'état dans S3 (verrouillage natif) :
  # backend "s3" {
  #   bucket       = "mon-bucket-tfstate"
  #   key          = "retard-livraison/terraform.tfstate"
  #   region       = "eu-west-3"
  #   use_lockfile = true
  # }
}

provider "aws" {
  region = var.region
  # Identifiants : JAMAIS dans le code. Terraform lit AWS_ACCESS_KEY_ID /
  # AWS_SECRET_ACCESS_KEY ou le profil ~/.aws (aws configure).
  default_tags {
    tags = {
      Project   = var.project
      ManagedBy = "terraform"
    }
  }
}
