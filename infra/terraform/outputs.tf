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
