# =============================================================================
# Infrastructure minimale :
#   VPC + sous-réseau public + passerelle Internet + table de routage
#   Security Group (80 public ; 22 et 6443 réservés à votre IP)
#   1 VM EC2 Ubuntu 24.04 sur laquelle cloud-init installe k3s
#   1 bucket S3 privé et chiffré : données DVC (dvc/) + registre de modèles (registry/)
# =============================================================================

# ------------------------------------------------------------------ réseau
resource "aws_vpc" "main" {
  cidr_block           = "10.0.0.0/16" # hors des plages de k3s (pods 10.42/16, services 10.43/16)
  enable_dns_hostnames = true
  tags                 = { Name = "${var.project}-vpc" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.project}-igw" }
}

data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.0.1.0/24"
  availability_zone       = data.aws_availability_zones.available.names[0]
  map_public_ip_on_launch = true
  tags                    = { Name = "${var.project}-public" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
  tags = { Name = "${var.project}-rt-public" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# ------------------------------------------------------------------ pare-feu
resource "aws_security_group" "k3s" {
  name        = "${var.project}-sg"
  description = "HTTP public, SSH et API k8s restreints"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "HTTP public: Traefik vers API, Grafana, MLflow"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    description = "SSH par cle uniquement (voir ssh_open_for_github_actions)"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = var.ssh_open_for_github_actions ? ["0.0.0.0/0"] : [var.admin_cidr]
  }
  ingress {
    description = "API Kubernetes (kubectl depuis votre poste)"
    from_port   = 6443
    to_port     = 6443
    protocol    = "tcp"
    cidr_blocks = [var.admin_cidr]
  }
  egress {
    description = "Sortie libre (apt, ghcr.io, S3)"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# ------------------------------------------------------------------ VM k3s
data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical
  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}

resource "aws_key_pair" "admin" {
  key_name   = "${var.project}-key"
  public_key = var.ssh_public_key
}

resource "aws_instance" "k3s" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.k3s.id]
  key_name               = aws_key_pair.admin.key_name

  # cloud-init : installe k3s au premier démarrage (voir user_data.sh.tftpl)
  user_data = templatefile("${path.module}/user_data.sh.tftpl", {})

  metadata_options {
    http_tokens = "required" # IMDSv2 obligatoire (bonne pratique sécurité)
  }
  root_block_device {
    volume_size = 30
    volume_type = "gp3"
    encrypted   = true
  }
  lifecycle {
  ignore_changes = [ami]
}
  tags = { Name = "${var.project}-k3s" }
}

# IP fixe : elle survit à un arrêt/redémarrage de la VM (variable VM_HOST stable).
resource "aws_eip" "k3s" {
  instance = aws_instance.k3s.id
  domain   = "vpc"
  tags     = { Name = "${var.project}-eip" }
}

# ------------------------------------------------------------------ S3 pour DVC
resource "aws_s3_bucket" "dvc" {
  bucket = var.dvc_bucket_name
  # Permet à `terraform destroy` de supprimer le bucket même s'il contient des
  # fichiers. Pratique pour un projet d'étude ; À RETIRER en production.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "dvc" {
  bucket                  = aws_s3_bucket.dvc.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "dvc" {
  bucket = aws_s3_bucket.dvc.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "dvc" {
  bucket = aws_s3_bucket.dvc.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

# Politique au MOINDRE PRIVILÈGE pour la CI : lire/écrire dans CE bucket seulement.
# À attacher à l'utilisateur IAM dont les clés iront dans les secrets GitHub.
resource "aws_iam_policy" "dvc_ci" {
  name        = "${var.project}-dvc-ci"
  description = "Accès DVC + registre de modèles (lecture/écriture) au seul bucket du projet"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.dvc.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.dvc.arn}/*"
      }
    ]
  })
}
