terraform {
  required_version = ">= 1.12.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }

  # Remote state with DynamoDB/S3 locking (uncomment and configure before running terraform apply):
  # backend "s3" {
  #   bucket       = "bankops-ai-terraform-state"
  #   key          = "aws/demo/terraform.tfstate"
  #   region       = "eu-west-3"
  #   encrypt      = true
  #   use_lockfile = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "bankops-ai"
      Environment = var.environment
      ManagedBy   = "terraform"
      Simulator   = "educational-only"
    }
  }
}
