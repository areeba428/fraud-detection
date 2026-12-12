output "namespace" {
  description = "Namespace of the monitoring stack."
  value       = kubernetes_namespace_v1.monitoring.metadata[0].name
}

output "prometheus_node_port" {
  description = "NodePort of the Prometheus UI/API."
  value       = var.prometheus_node_port
}

output "grafana_node_port" {
  description = "NodePort of Grafana."
  value       = var.grafana_node_port
}

output "prometheus_cluster_url" {
  description = "Prometheus URL inside the cluster (Grafana's datasource)."
  value       = "http://${local.prometheus_service}.${var.namespace}.svc"
}

output "chart_versions" {
  description = "Deployed chart versions."
  value = {
    prometheus = helm_release.prometheus.version
    grafana    = helm_release.grafana.version
  }
}
