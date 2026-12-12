variable "namespace" {
  description = "Namespace for Prometheus, kube-state-metrics and Grafana (separate from the app)."
  type        = string
  default     = "monitoring"
}

# ---------- what is monitored ----------
variable "app_namespace" {
  description = "Namespace of the fraud API pods to scrape."
  type        = string
}

variable "app_name" {
  description = "Value of the app.kubernetes.io/name label on the API pods (also the Deployment name)."
  type        = string
}

# ---------- charts (exact versions) ----------
variable "prometheus_chart_version" {
  description = "prometheus-community/prometheus chart version."
  type        = string
  default     = "31.0.2" # Prometheus v3.16.0
}

variable "grafana_chart_version" {
  description = "grafana-community/grafana chart version."
  type        = string
  default     = "14.9.0" # Grafana 13.4.0
}

# ---------- Prometheus ----------
variable "scrape_interval" {
  description = "How often Prometheus scrapes targets and evaluates rules."
  type        = string
  default     = "15s"
}

variable "retention" {
  description = "How long Prometheus keeps samples."
  type        = string
  default     = "3d"
}

variable "retention_size" {
  description = "Upper bound on the TSDB size (oldest blocks are dropped first)."
  type        = string
  default     = "1GB"
}

variable "prometheus_storage_size" {
  description = "PersistentVolumeClaim size for the TSDB (Minikube storage-provisioner)."
  type        = string
  default     = "2Gi"
}

# ---------- exposure ----------
variable "prometheus_node_port" {
  description = "NodePort for the Prometheus UI/API."
  type        = number
  default     = 30090
}

variable "grafana_node_port" {
  description = "NodePort for Grafana."
  type        = number
  default     = 30030
}

# ---------- Grafana ----------
variable "grafana_admin_password" {
  description = "Grafana admin password (set TF_VAR_grafana_admin_password; never commit it)."
  type        = string
  sensitive   = true
}
