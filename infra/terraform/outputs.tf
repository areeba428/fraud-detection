locals {
  node_ip = one([
    for a in data.kubernetes_nodes.all.nodes[0].status[0].addresses : a.address if a.type == "InternalIP"
  ])
}

output "service_url" {
  description = "API URL from the host (Minikube node IP + NodePort)."
  value       = "http://${local.node_ip}:${module.fraud_api.node_port}"
}

output "service_node_port" {
  description = "NodePort of the fraud-api Service."
  value       = module.fraud_api.node_port
}

output "service_cluster_dns" {
  description = "URL inside the cluster (used by Prometheus in Phase 7)."
  value       = "http://${module.fraud_api.service_name}.${module.fraud_api.namespace}.svc.cluster.local"
}

output "image" {
  description = "Deployed container image."
  value       = module.fraud_api.image
}

output "image_tag" {
  description = "Deployed image tag."
  value       = var.image_tag
}

output "model_version" {
  description = "Model version served by the deployed image."
  value       = var.model_version
}

output "namespace" {
  description = "Namespace of the deployment."
  value       = module.fraud_api.namespace
}

output "prometheus_url" {
  description = "Prometheus UI/API from the host."
  value       = "http://${local.node_ip}:${module.monitoring.prometheus_node_port}"
}

output "grafana_url" {
  description = "Grafana from the host (user admin; password from TF_VAR_grafana_admin_password)."
  value       = "http://${local.node_ip}:${module.monitoring.grafana_node_port}"
}

output "grafana_dashboard_url" {
  description = "The provisioned Fraud API dashboard."
  value       = "http://${local.node_ip}:${module.monitoring.grafana_node_port}/d/fraud-api/fraud-api"
}

output "monitoring_charts" {
  description = "Deployed Helm chart versions."
  value       = module.monitoring.chart_versions
}

