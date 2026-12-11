terraform {
  # >= 1.9 for validations that reference other variables (max_replicas >= min_replicas).
  required_version = ">= 1.9.0"

  required_providers {
    # Exact versions; .terraform.lock.hcl (committed) also pins the package checksums.
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "3.6.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "3.3.0" # used by the monitoring module in Phase 7
    }
  }

  # Local state (terraform.tfstate, gitignored). See README "Terraform state" for
  # why a team would use a remote backend with locking instead.
}
