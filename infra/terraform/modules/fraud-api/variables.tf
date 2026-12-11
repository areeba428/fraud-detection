# Inputs are validated in the root module (infra/terraform/variables.tf).

variable "namespace" {
  type = string
}

variable "image_name" {
  type = string
}

variable "image_tag" {
  type = string
}

variable "model_version" {
  type = string
}

variable "min_replicas" {
  type = number
}

variable "max_replicas" {
  type = number
}

variable "hpa_cpu_target" {
  type = number
}

variable "memory_budget_mib" {
  type = number
}

variable "cpu_request" {
  type = string
}

variable "cpu_limit" {
  type = string
}

variable "memory_request" {
  type = string
}

variable "memory_limit" {
  type = string
}

variable "node_port" {
  type = number
}

variable "env" {
  description = "API environment variables (stored in the ConfigMap)."
  type        = map(string)
}

variable "app_name" {
  type    = string
  default = "fraud-api"
}

variable "container_port" {
  type    = number
  default = 8000
}
