# The API (namespace, ConfigMap, Deployment, Service, HPA).
module "fraud_api" {
  source = "./modules/fraud-api"

  namespace     = var.namespace
  image_name    = var.image_name
  image_tag     = var.image_tag
  model_version = var.model_version

  min_replicas      = var.min_replicas
  max_replicas      = var.max_replicas
  hpa_cpu_target    = var.hpa_cpu_target
  memory_budget_mib = var.memory_budget_mib

  cpu_request    = var.cpu_request
  cpu_limit      = var.cpu_limit
  memory_request = var.memory_request
  memory_limit   = var.memory_limit

  node_port = var.node_port

  env = {
    MODEL_PATH         = "/app/model_artifacts"
    DECISION_THRESHOLD = tostring(var.decision_threshold)
    MAX_BATCH_SIZE     = tostring(var.max_batch_size)
    MODEL_N_JOBS       = tostring(var.model_n_jobs)
    LOG_LEVEL          = var.log_level
  }
}

# Prometheus (+ kube-state-metrics) and Grafana, in their own namespace (Phase 7).
module "monitoring" {
  source = "./modules/monitoring"

  namespace     = var.monitoring_namespace
  app_namespace = module.fraud_api.namespace
  app_name      = module.fraud_api.deployment_name

  prometheus_chart_version = var.prometheus_chart_version
  grafana_chart_version    = var.grafana_chart_version
  retention                = var.prometheus_retention
  prometheus_node_port     = var.prometheus_node_port
  grafana_node_port        = var.grafana_node_port
  grafana_admin_password   = var.grafana_admin_password
}

# Used only to print reachable URLs (the Minikube node's IP).
data "kubernetes_nodes" "all" {
  depends_on = [module.fraud_api]
}
