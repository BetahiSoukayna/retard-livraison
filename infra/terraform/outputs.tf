output "public_ip" {
  description = "IP publique fixe : à mettre dans la variable GitHub VM_HOST"
  value       = aws_eip.k3s.public_ip
}

output "urls" {
  description = "Accès externes (nip.io résout <nom>.<IP>.nip.io vers <IP> : pas de domaine à acheter)"
  value = {
    application = "http://app.${aws_eip.k3s.public_ip}.nip.io"
    grafana     = "http://grafana.${aws_eip.k3s.public_ip}.nip.io"
    mlflow      = "http://mlflow.${aws_eip.k3s.public_ip}.nip.io"
    prometheus  = "http://prometheus.${aws_eip.k3s.public_ip}.nip.io"
  }
}

output "ssh_command" {
  value = "ssh ubuntu@${aws_eip.k3s.public_ip}"
}

output "dvc_remote_url" {
  description = "dvc remote add s3 <valeur>"
  value       = "s3://${aws_s3_bucket.dvc.bucket}/dvc"
}

output "models_registry_url" {
  value = "s3://${aws_s3_bucket.dvc.bucket}/registry"
}

output "ci_policy_arn" {
  description = "Politique IAM à attacher à l'utilisateur CI"
  value       = aws_iam_policy.dvc_ci.arn
}
