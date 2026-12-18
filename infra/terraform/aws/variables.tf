variable "aws_region" {
  description = "AWS region for the single-node K3s demo core (SPOF documented in ADR-008)."
  type        = string
  default     = "eu-west-3"
}

variable "environment" {
  description = "Deployment environment label (dev, staging, demo)."
  type        = string
  default     = "demo"
}

variable "vpc_cidr" {
  description = "Private VPC CIDR block."
  type        = string
  default     = "10.30.0.0/16"
}

variable "subnet_cidr" {
  description = "Subnet CIDR block for the AWS K3s EC2 host."
  type        = string
  default     = "10.30.1.0/24"
}

variable "instance_type" {
  description = "EC2 instance type for K3s + FastAPI + PostgreSQL + Redis + Argo CD."
  type        = string
  default     = "t3.medium"
}

variable "ami_id" {
  description = "Pinned Ubuntu 24.04 LTS AMI ID for the target AWS region."
  type        = string
  default     = "ami-0123456789abcdef0"
}

variable "contabo_public_ip_cidr" {
  description = "Static /32 CIDR of the Contabo VPS WireGuard hub (NEVER 0.0.0.0/0)."
  type        = string
  default     = "198.51.100.10/32"
}

variable "admin_ssh_cidr" {
  description = "Restricted /32 CIDR allowed for emergency SSH administration."
  type        = string
  default     = "203.0.113.10/32"
}

variable "pg_data_volume_size_gb" {
  description = "Encrypted EBS volume size (GB) for PostgreSQL primary data."
  type        = number
  default     = 30
}

variable "ssh_key_name" {
  description = "Existing AWS EC2 Key Pair name used by Ansible for initial provisioning."
  type        = string
  default     = "bankops-demo-key"
}
