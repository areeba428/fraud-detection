# ---------- cluster access ----------
variable "kubeconfig_path" {
  description = "Path to the kubeconfig file."
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "kubeconfig context to deploy into (the Minikube profile name)."
  type        = string
  default     = "fraud-detection"
}

# ---------- what to deploy ----------
variable "namespace" {
  description = "Kubernetes namespace for the API."
  type        = string
  default     = "fraud-detection"
  validation {
    condition     = can(regex("^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$", var.namespace))
    error_message = "namespace must be a valid DNS-1123 label (lowercase letters, digits, '-')."
  }
}

variable "image_name" {
  description = "Container image repository (loaded into Minikube; no registry yet)."
  type        = string
  default     = "fraud-api"
}

variable "image_tag" {
  description = "Image tag built by scripts/build_image.sh: v<model_version>-<git short SHA>[-dirty]."
  type        = string
  validation {
    condition     = can(regex("^v[0-9]+-[0-9a-f]{7,40}(-dirty)?$", var.image_tag))
    error_message = "image_tag must look like v<model_version>-<git sha>, e.g. v1-4392fb1."
  }
}

variable "model_version" {
  description = "Registered model version baked into the image (must match the image tag prefix)."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.model_version))
    error_message = "model_version must be the numeric MLflow model version, e.g. \"1\"."
  }
}

# ---------- scaling ----------
variable "min_replicas" {
  description = "HPA minimum (also the initial replica count)."
  type        = number
  default     = 3
  validation {
    condition     = var.min_replicas >= 1 && floor(var.min_replicas) == var.min_replicas
    error_message = "min_replicas must be a whole number >= 1."
  }
}

variable "max_replicas" {
  description = "HPA maximum. max_replicas x memory_limit must fit in memory_budget_mib."
  type        = number
  default     = 5
  validation {
    condition     = var.max_replicas >= var.min_replicas && floor(var.max_replicas) == var.max_replicas
    error_message = "max_replicas must be a whole number >= min_replicas."
  }
}

variable "hpa_cpu_target" {
  description = "Target average CPU utilisation, in % of the CPU request."
  type        = number
  default     = 70
  validation {
    condition     = var.hpa_cpu_target >= 10 && var.hpa_cpu_target <= 100
    error_message = "hpa_cpu_target must be between 10 and 100."
  }
}

variable "memory_budget_mib" {
  description = "Memory all API pods may use at their limit (6 GB node minus Kubernetes and monitoring)."
  type        = number
  default     = 2560
}

# ---------- resources (from the Phase 3 measurements) ----------
variable "cpu_request" {
  description = "CPU request per pod (HPA percentages are relative to this)."
  type        = string
  default     = "500m"
  validation {
    condition     = can(regex("^[0-9]+(\\.[0-9]+)?m?$", var.cpu_request))
    error_message = "cpu_request must be a CPU quantity like 500m or 1."
  }
}

variable "cpu_limit" {
  description = "CPU limit per pod (one process saturates ~1 core)."
  type        = string
  default     = "1"
  validation {
    condition     = can(regex("^[0-9]+(\\.[0-9]+)?m?$", var.cpu_limit))
    error_message = "cpu_limit must be a CPU quantity like 500m or 1."
  }
}

variable "memory_request" {
  description = "Memory request per pod (measured: idle 166 MiB, peak 181 MiB)."
  type        = string
  default     = "256Mi"
  validation {
    condition     = can(regex("^[0-9]+(Ki|Mi|Gi)$", var.memory_request))
    error_message = "memory_request must be a quantity in Ki, Mi or Gi, e.g. 256Mi."
  }
}

variable "memory_limit" {
  description = "Memory limit per pod."
  type        = string
  default     = "512Mi"
  validation {
    condition     = can(regex("^[0-9]+(Ki|Mi|Gi)$", var.memory_limit))
    error_message = "memory_limit must be a quantity in Ki, Mi or Gi, e.g. 512Mi."
  }
}

# ---------- networking ----------
variable "node_port" {
  description = "NodePort for the Service (reachable at http://<minikube ip>:<node_port>)."
  type        = number
  default     = 30080
  validation {
    condition     = var.node_port >= 30000 && var.node_port <= 32767
    error_message = "node_port must be in the NodePort range 30000-32767."
  }
}

# ---------- API settings (become the ConfigMap / env vars) ----------
variable "decision_threshold" {
  description = "fraud_probability >= threshold -> \"Fraudulent\"."
  type        = number
  default     = 0.5
  validation {
    condition     = var.decision_threshold > 0 && var.decision_threshold < 1
    error_message = "decision_threshold must be between 0 and 1 (exclusive)."
  }
}

variable "max_batch_size" {
  description = "Maximum transactions per /predict/batch request."
  type        = number
  default     = 1000
  validation {
    condition     = var.max_batch_size >= 1 && var.max_batch_size <= 10000
    error_message = "max_batch_size must be between 1 and 10000."
  }
}

variable "model_n_jobs" {
  description = "Threads per prediction (1: inference is serialised; scale with replicas)."
  type        = number
  default     = 1
  validation {
    condition     = var.model_n_jobs >= 1 && var.model_n_jobs <= 4
    error_message = "model_n_jobs must be between 1 and 4."
  }
}

variable "log_level" {
  description = "Application log level."
  type        = string
  default     = "INFO"
  validation {
    condition     = contains(["DEBUG", "INFO", "WARNING", "ERROR"], var.log_level)
    error_message = "log_level must be one of DEBUG, INFO, WARNING, ERROR."
  }
}

# ---------- monitoring (Phase 7) ----------
variable "monitoring_namespace" {
  description = "Namespace for Prometheus and Grafana."
  type        = string
  default     = "monitoring"
}

variable "prometheus_chart_version" {
  description = "prometheus-community/prometheus chart version (exact)."
  type        = string
  default     = "31.0.2"
}

variable "grafana_chart_version" {
  description = "grafana-community/grafana chart version (exact)."
  type        = string
  default     = "14.9.0"
}

variable "prometheus_retention" {
  description = "How long Prometheus keeps samples."
  type        = string
  default     = "3d"
}

variable "prometheus_node_port" {
  description = "NodePort for Prometheus (30000-32767)."
  type        = number
  default     = 30090
}

variable "grafana_node_port" {
  description = "NodePort for Grafana (30000-32767)."
  type        = number
  default     = 30030
}

variable "grafana_admin_password" {
  description = "Grafana admin password. Set it with TF_VAR_grafana_admin_password (scripts/deploy.sh reads it from ~/.config/fraud-detection/grafana-admin-password); never put it in a tfvars file in Git."
  type        = string
  sensitive   = true
  validation {
    condition     = length(var.grafana_admin_password) >= 12
    error_message = "grafana_admin_password must be at least 12 characters."
  }
}

