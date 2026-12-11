output "namespace" {
  value = kubernetes_namespace_v1.this.metadata[0].name
}

output "service_name" {
  value = kubernetes_service_v1.api.metadata[0].name
}

output "node_port" {
  value = kubernetes_service_v1.api.spec[0].port[0].node_port
}

output "image" {
  value = local.image
}

output "deployment_name" {
  value = kubernetes_deployment_v1.api.metadata[0].name
}
