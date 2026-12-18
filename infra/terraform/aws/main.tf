# BankOps AI — AWS Core Infrastructure (IaC Only — DO NOT apply without explicit cost validation)
# Single-node K3s EC2 host (SPOF explicitly documented in ADR-008).
# PostgreSQL (5432) and Redis (6379) are NEVER exposed publicly.

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "bankops" {
  description             = "KMS key encrypting BankOps AI EBS volumes and backups"
  deletion_window_in_days = 7
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "EnableRootAccountPermissions"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      }
    ]
  })
}

resource "aws_vpc" "bankops" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name = "bankops-${var.environment}-vpc"
  }
}

resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.bankops.id
  # Empty ingress/egress locks down the default VPC security group (CIS / Checkov CKV2_AWS_12)
}

resource "aws_cloudwatch_log_group" "vpc_flow_logs" {
  name              = "/bankops/${var.environment}/vpc-flow-logs"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.bankops.arn
}

resource "aws_iam_role" "vpc_flow_logs" {
  name = "bankops-${var.environment}-vpc-flow-logs-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "vpc-flow-logs.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy" "vpc_flow_logs" {
  name = "bankops-${var.environment}-vpc-flow-logs-policy"
  role = aws_iam_role.vpc_flow_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogGroups",
          "logs:DescribeLogStreams"
        ]
        Resource = "${aws_cloudwatch_log_group.vpc_flow_logs.arn}:*"
      }
    ]
  })
}

resource "aws_flow_log" "bankops" {
  iam_role_arn    = aws_iam_role.vpc_flow_logs.arn
  log_destination = aws_cloudwatch_log_group.vpc_flow_logs.arn
  traffic_type    = "ALL"
  vpc_id          = aws_vpc.bankops.id
}

resource "aws_internet_gateway" "bankops" {
  vpc_id = aws_vpc.bankops.id
  tags = {
    Name = "bankops-${var.environment}-igw"
  }
}

resource "aws_subnet" "k3s" {
  vpc_id                  = aws_vpc.bankops.id
  cidr_block              = var.subnet_cidr
  map_public_ip_on_launch = false

  tags = {
    Name = "bankops-${var.environment}-k3s-subnet"
  }
}

resource "aws_route_table" "k3s" {
  vpc_id = aws_vpc.bankops.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.bankops.id
  }

  tags = {
    Name = "bankops-${var.environment}-rt"
  }
}

resource "aws_route_table_association" "k3s" {
  subnet_id      = aws_subnet.k3s.id
  route_table_id = aws_route_table.k3s.id
}

resource "aws_security_group" "k3s_node" {
  name        = "bankops-${var.environment}-k3s-sg"
  description = "Strict ingress: WireGuard from Contabo hub and restricted admin SSH only"
  vpc_id      = aws_vpc.bankops.id

  ingress {
    description = "WireGuard VPN tunnel from Contabo Edge hub (10.20.0.1)"
    from_port   = 51820
    to_port     = 51820
    protocol    = "udp"
    cidr_blocks = [var.contabo_public_ip_cidr]
  }

  ingress {
    description = "Restricted emergency SSH from operator CIDR"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.admin_ssh_cidr]
  }

  egress {
    description = "Allow HTTPS outbound for GHCR pulls, OTLP Grafana Cloud, and OS patches"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "Allow WireGuard UDP outbound to Contabo hub"
    from_port   = 51820
    to_port     = 51820
    protocol    = "udp"
    cidr_blocks = [var.contabo_public_ip_cidr]
  }

  tags = {
    Name = "bankops-${var.environment}-k3s-sg"
  }
}

resource "aws_instance" "k3s_core" {
  ami                         = var.ami_id
  instance_type               = var.instance_type
  key_name                    = var.ssh_key_name
  subnet_id                   = aws_subnet.k3s.id
  vpc_security_group_ids      = [aws_security_group.k3s_node.id]
  associate_public_ip_address = false
  ebs_optimized               = true
  monitoring                  = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required" # Enforce IMDSv2 (CKV_AWS_79)
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 30
    encrypted             = true
    kms_key_id            = aws_kms_key.bankops.arn
    delete_on_termination = true
  }

  tags = {
    Name = "bankops-${var.environment}-k3s-core"
    Role = "k3s-single-node-spof"
  }
}

resource "aws_ebs_volume" "postgres_data" {
  availability_zone = aws_instance.k3s_core.availability_zone
  size              = var.pg_data_volume_size_gb
  type              = "gp3"
  encrypted         = true
  kms_key_id        = aws_kms_key.bankops.arn

  tags = {
    Name = "bankops-${var.environment}-pg-data"
  }
}

resource "aws_volume_attachment" "postgres_data" {
  device_name = "/dev/xvdf"
  volume_id   = aws_ebs_volume.postgres_data.id
  instance_id = aws_instance.k3s_core.id
}

# Static EIP avoids a costly NAT Gateway (~$35/mo) while keeping SG strictly locked to WireGuard/SSH
resource "aws_eip" "k3s_core" {
  domain   = "vpc"
  instance = aws_instance.k3s_core.id

  tags = {
    Name = "bankops-${var.environment}-k3s-eip"
  }
}
