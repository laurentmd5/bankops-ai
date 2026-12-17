output "vpc_id" {
  description = "BankOps AI VPC ID"
  value       = aws_vpc.bankops.id
}

output "k3s_instance_id" {
  description = "AWS EC2 K3s core instance ID"
  value       = aws_instance.k3s_core.id
}

output "k3s_private_ip" {
  description = "AWS EC2 private VPC IP"
  value       = aws_instance.k3s_core.private_ip
}

output "postgres_ebs_volume_id" {
  description = "Encrypted EBS volume ID for PostgreSQL primary data"
  value       = aws_ebs_volume.postgres_data.id
}
