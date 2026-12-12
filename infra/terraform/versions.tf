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

  # Local state, stored OUTSIDE the checkout so every checkout on this machine (your
  # terminal and the Jenkins workspace) uses the same state file. scripts/deploy.sh sets
  # the path: terraform init -backend-config=path=$TF_STATE_PATH
  # (default ~/.local/state/fraud-detection/terraform.tfstate). The local backend locks
  # the file during apply. See README for why a team would use a remote backend instead.
  backend "local" {}
}
