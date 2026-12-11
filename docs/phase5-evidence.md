# Phase 5 evidence: Terraform deploys the fraud API to Minikube

Real command output from 2026-12-11 on the WSL2 laptop (Minikube profile
`fraud-detection`, 4 CPUs / 6 GB). Commands were run from the repository root;
`TF` below is `terraform -chdir=infra/terraform`.

## Summary

| Check | Result |
|---|---|
| `terraform fmt -check`, `terraform validate` | pass |
| Plan + apply from no namespace | 5 to add -> `Apply complete! Resources: 5 added` (deploy.sh, 42 s) |
| Second plan | `No changes` (`-detailed-exitcode` = 0) |
| Code change `31ac4d3` -> image `v1-31ac4d3` -> `scripts/deploy.sh` | plan `1 to change` (Deployment image only); rolling update; **0 failed of 3,048 requests** during the deploy; new log line visible in the pods |
| `terraform destroy` -> `scripts/deploy.sh v1-31ac4d3` | 5 destroyed, namespace gone, state empty -> one command recreated everything in 42 s |
| `scripts/k8s_verify.sh` on the final deployment | ALL CHECKS PASSED (self-healing 9 s, rollout 0 failed of 5,247, HPA 3 -> 5 -> 3) |
| `scripts/evaluate_api.py`, full test set | precision 0.9490, recall 0.9976, **88 FP, 4 FN**: identical to Phase 1 |
| Plan after kubectl-based verification | `No changes` (no drift) |

Note: where a command is piped (`| tail`, `| grep`), the recorded exit code is that of
the last command in the pipe. The plan results are shown by their own text ("No changes").

## 1. Formatting and validation

```text
$ terraform -chdir=infra/terraform fmt -recursive -check -diff && echo 'fmt: all files formatted'
fmt: all files formatted
(exit code 0)
```

```text
$ terraform -chdir=infra/terraform validate -no-color
Success! The configuration is valid.
(exit code 0)
```


## 2. Plan and apply from an empty cluster

The manual Phase 4 deployment was removed with `kubectl delete namespace fraud-detection`. Starting point:

```text
$ kubectl --context fraud-detection get namespace fraud-detection; kubectl --context fraud-detection get all -A --no-headers | grep -c fraud-api || true
Error from server (NotFound): namespaces "fraud-detection" not found
0
(exit code 0)
```

```text
$ terraform -chdir=infra/terraform plan -no-color -input=false -var image_tag=v1-4392fb1 -var model_version=1 -out=/tmp/claude-1000/s/882025915747/scratchpad/initial.tfplan

Terraform used the selected providers to generate the following execution
plan. Resource actions are indicated with the following symbols:
  + create
 <= read (data resources)

Terraform will perform the following actions:

  # data.kubernetes_nodes.all will be read during apply
  # (depends on a resource or a module with changes pending)
 <= data "kubernetes_nodes" "all" {
      + id    = (known after apply)
      + nodes = (known after apply)
    }

  # module.fraud_api.kubernetes_config_map_v1.api will be created
  + resource "kubernetes_config_map_v1" "api" {
      + data = {
          + "DECISION_THRESHOLD" = "0.5"
          + "LOG_LEVEL"          = "INFO"
          + "MAX_BATCH_SIZE"     = "1000"
          + "MODEL_N_JOBS"       = "1"
          + "MODEL_PATH"         = "/app/model_artifacts"
        }
      + id   = (known after apply)

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/name"    = "fraud-api"
              + "app.kubernetes.io/part-of" = "fraud-detection"
            }
          + name             = "fraud-api-config"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }
    }

  # module.fraud_api.kubernetes_deployment_v1.api will be created
  + resource "kubernetes_deployment_v1" "api" {
      + id               = (known after apply)
      + wait_for_rollout = true

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/component" = "api"
              + "app.kubernetes.io/name"      = "fraud-api"
              + "app.kubernetes.io/part-of"   = "fraud-detection"
            }
          + name             = "fraud-api"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }

      + spec {
          + min_ready_seconds         = 5
          + paused                    = false
          + progress_deadline_seconds = 300
          + replicas                  = "3"
          + revision_history_limit    = 5

          + selector {
              + match_labels = {
                  + "app.kubernetes.io/name" = "fraud-api"
                }
            }

          + strategy {
              + type = "RollingUpdate"

              + rolling_update {
                  + max_surge       = "1"
                  + max_unavailable = "0"
                }
            }

          + template {
              + metadata {
                  + annotations      = {
                      + "checksum/config"      = "645c90f6b7efaf5febe5358809e8bad813579fa5a313c2bfc7a03fb5a63dad4b"
                      + "prometheus.io/path"   = "/metrics"
                      + "prometheus.io/port"   = "8000"
                      + "prometheus.io/scrape" = "true"
                    }
                  + generation       = (known after apply)
                  + labels           = {
                      + "app.kubernetes.io/component" = "api"
                      + "app.kubernetes.io/name"      = "fraud-api"
                      + "app.kubernetes.io/part-of"   = "fraud-detection"
                      + "app.kubernetes.io/version"   = "v1-4392fb1"
                      + "fraud.model/version"         = "1"
                    }
                  + name             = (known after apply)
                  + resource_version = (known after apply)
                  + uid              = (known after apply)
                }
              + spec {
                  + automount_service_account_token  = true
                  + dns_policy                       = "ClusterFirst"
                  + enable_service_links             = true
                  + host_ipc                         = false
                  + host_network                     = false
                  + host_pid                         = false
                  + hostname                         = (known after apply)
                  + node_name                        = (known after apply)
                  + restart_policy                   = "Always"
                  + scheduler_name                   = (known after apply)
                  + service_account_name             = (known after apply)
                  + share_process_namespace          = false
                  + termination_grace_period_seconds = 30

                  + container {
                      + image                      = "fraud-api:v1-4392fb1"
                      + image_pull_policy          = "IfNotPresent"
                      + name                       = "fraud-api"
                      + restart_policy             = (known after apply)
                      + stdin                      = false
                      + stdin_once                 = false
                      + termination_message_path   = "/dev/termination-log"
                      + termination_message_policy = (known after apply)
                      + tty                        = false

                      + env_from {
                          + config_map_ref {
                              + name = "fraud-api-config"
                            }
                        }

                      + lifecycle {
                          + pre_stop {
                              + exec {
                                  + command = [
                                      + "sleep",
                                      + "5",
                                    ]
                                }
                            }
                        }

                      + liveness_probe {
                          + failure_threshold = 3
                          + period_seconds    = 10
                          + success_threshold = 1
                          + timeout_seconds   = 3

                          + http_get {
                              + path   = "/health"
                              + port   = "http"
                              + scheme = "HTTP"
                            }
                        }

                      + port {
                          + container_port = 8000
                          + name           = "http"
                          + protocol       = "TCP"
                        }

                      + readiness_probe {
                          + failure_threshold = 3
                          + period_seconds    = 5
                          + success_threshold = 1
                          + timeout_seconds   = 3

                          + http_get {
                              + path   = "/ready"
                              + port   = "http"
                              + scheme = "HTTP"
                            }
                        }

                      + resources {
                          + limits   = {
                              + "cpu"    = "1"
                              + "memory" = "512Mi"
                            }
                          + requests = {
                              + "cpu"    = "500m"
                              + "memory" = "256Mi"
                            }
                        }

                      + security_context {
                          + allow_privilege_escalation = false
                          + privileged                 = false
                          + read_only_root_filesystem  = true

                          + capabilities {
                              + drop = [
                                  + "ALL",
                                ]
                            }
                        }

                      + startup_probe {
                          + failure_threshold = 30
                          + period_seconds    = 2
                          + success_threshold = 1
                          + timeout_seconds   = 2

                          + http_get {
                              + path   = "/ready"
                              + port   = "http"
                              + scheme = "HTTP"
                            }
                        }

                      + volume_mount {
                          + mount_path        = "/tmp"
                          + mount_propagation = "None"
                          + name              = "tmp"
                          + read_only         = false
                        }
                    }

                  + image_pull_secrets (known after apply)

                  + readiness_gate (known after apply)

                  + security_context {
                      + run_as_group    = "10001"
                      + run_as_non_root = true
                      + run_as_user     = "10001"

                      + seccomp_profile {
                          + type = "RuntimeDefault"
                        }
                    }

                  + volume {
                      + name = "tmp"

                      + empty_dir {
                          + size_limit = "64Mi"
                        }
                    }
                }
            }
        }

      + timeouts {
          + create = "5m"
          + update = "5m"
        }
    }

  # module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api will be created
  + resource "kubernetes_horizontal_pod_autoscaler_v2" "api" {
      + id = (known after apply)

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/name"    = "fraud-api"
              + "app.kubernetes.io/part-of" = "fraud-detection"
            }
          + name             = "fraud-api"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }

      + spec {
          + max_replicas                      = 5
          + min_replicas                      = 3
          + target_cpu_utilization_percentage = (known after apply)

          + behavior {
              + scale_down {
                  + select_policy                = "Max"
                  + stabilization_window_seconds = 120

                  + policy {
                      + period_seconds = 30
                      + type           = "Pods"
                      + value          = 1
                    }
                }
              + scale_up {
                  + select_policy                = "Max"
                  + stabilization_window_seconds = 0

                  + policy {
                      + period_seconds = 30
                      + type           = "Pods"
                      + value          = 2
                    }
                }
            }

          + metric {
              + type = "Resource"

              + resource {
                  + name = "cpu"

                  + target {
                      + average_utilization = 70
                      + type                = "Utilization"
                    }
                }
            }

          + scale_target_ref {
              + api_version = "apps/v1"
              + kind        = "Deployment"
              + name        = "fraud-api"
            }
        }
    }

  # module.fraud_api.kubernetes_namespace_v1.this will be created
  + resource "kubernetes_namespace_v1" "this" {
      + id                               = (known after apply)
      + wait_for_default_service_account = false

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/part-of" = "fraud-detection"
            }
          + name             = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }
    }

  # module.fraud_api.kubernetes_service_v1.api will be created
  + resource "kubernetes_service_v1" "api" {
      + id                     = (known after apply)
      + status                 = (known after apply)
      + wait_for_load_balancer = true

      + metadata {
          + annotations      = {
              + "prometheus.io/path"   = "/metrics"
              + "prometheus.io/port"   = "8000"
              + "prometheus.io/scrape" = "true"
            }
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/component" = "api"
              + "app.kubernetes.io/name"      = "fraud-api"
              + "app.kubernetes.io/part-of"   = "fraud-detection"
            }
          + name             = "fraud-api"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }

      + spec {
          + allocate_load_balancer_node_ports = true
          + cluster_ip                        = (known after apply)
          + cluster_ips                       = (known after apply)
          + external_traffic_policy           = (known after apply)
          + health_check_node_port            = (known after apply)
          + internal_traffic_policy           = (known after apply)
          + ip_families                       = (known after apply)
          + ip_family_policy                  = (known after apply)
          + publish_not_ready_addresses       = false
          + selector                          = {
              + "app.kubernetes.io/name" = "fraud-api"
            }
          + session_affinity                  = "None"
          + type                              = "NodePort"

          + port {
              + name        = "http"
              + node_port   = 30080
              + port        = 80
              + protocol    = "TCP"
              + target_port = "http"
            }

          + session_affinity_config (known after apply)
        }
    }

Plan: 5 to add, 0 to change, 0 to destroy.

Changes to Outputs:
  + image               = "fraud-api:v1-4392fb1"
  + image_tag           = "v1-4392fb1"
  + model_version       = "1"
  + namespace           = "fraud-detection"
  + service_cluster_dns = "http://fraud-api.fraud-detection.svc.cluster.local"
  + service_node_port   = 30080
  + service_url         = (known after apply)

─────────────────────────────────────────────────────────────────────────────

Saved the plan to: /tmp/claude-1000/s/882025915747/scratchpad/initial.tfplan

To perform exactly these actions, run the following command to apply:
    terraform apply "/tmp/claude-1000/s/882025915747/scratchpad/initial.tfplan"
(exit code 0)
```

Apply through the deploy script (image exists locally, so no build; then image load, init, validate, apply, smoke test):

```text
$ scripts/deploy.sh v1-4392fb1
[deploy 16:14:36] image fraud-api:v1-4392fb1 exists locally
[deploy 16:14:36] model version (from image label): 1
[deploy 16:14:37] loading fraud-api:v1-4392fb1 into minikube profile 'fraud-detection'
[deploy 16:14:55] terraform init
[deploy 16:14:58] terraform validate
Success! The configuration is valid.

[deploy 16:14:59] terraform apply (image_tag=v1-4392fb1, model_version=1)

Terraform used the selected providers to generate the following execution
plan. Resource actions are indicated with the following symbols:
  + create
 <= read (data resources)

Terraform will perform the following actions:

  # data.kubernetes_nodes.all will be read during apply
  # (depends on a resource or a module with changes pending)
 <= data "kubernetes_nodes" "all" {
      + id    = (known after apply)
      + nodes = (known after apply)
    }

  # module.fraud_api.kubernetes_config_map_v1.api will be created
  + resource "kubernetes_config_map_v1" "api" {
      + data = {
          + "DECISION_THRESHOLD" = "0.5"
          + "LOG_LEVEL"          = "INFO"
          + "MAX_BATCH_SIZE"     = "1000"
          + "MODEL_N_JOBS"       = "1"
          + "MODEL_PATH"         = "/app/model_artifacts"
        }
      + id   = (known after apply)

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/name"    = "fraud-api"
              + "app.kubernetes.io/part-of" = "fraud-detection"
            }
          + name             = "fraud-api-config"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }
    }

  # module.fraud_api.kubernetes_deployment_v1.api will be created
  + resource "kubernetes_deployment_v1" "api" {
      + id               = (known after apply)
      + wait_for_rollout = true

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/component" = "api"
              + "app.kubernetes.io/name"      = "fraud-api"
              + "app.kubernetes.io/part-of"   = "fraud-detection"
            }
          + name             = "fraud-api"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }

      + spec {
          + min_ready_seconds         = 5
          + paused                    = false
          + progress_deadline_seconds = 300
          + replicas                  = "3"
          + revision_history_limit    = 5

          + selector {
              + match_labels = {
                  + "app.kubernetes.io/name" = "fraud-api"
                }
            }

          + strategy {
              + type = "RollingUpdate"

              + rolling_update {
                  + max_surge       = "1"
                  + max_unavailable = "0"
                }
            }

          + template {
              + metadata {
                  + annotations      = {
                      + "checksum/config"      = "645c90f6b7efaf5febe5358809e8bad813579fa5a313c2bfc7a03fb5a63dad4b"
                      + "prometheus.io/path"   = "/metrics"
                      + "prometheus.io/port"   = "8000"
                      + "prometheus.io/scrape" = "true"
                    }
                  + generation       = (known after apply)
                  + labels           = {
                      + "app.kubernetes.io/component" = "api"
                      + "app.kubernetes.io/name"      = "fraud-api"
                      + "app.kubernetes.io/part-of"   = "fraud-detection"
                      + "app.kubernetes.io/version"   = "v1-4392fb1"
                      + "fraud.model/version"         = "1"
                    }
                  + name             = (known after apply)
                  + resource_version = (known after apply)
                  + uid              = (known after apply)
                }
              + spec {
                  + automount_service_account_token  = true
                  + dns_policy                       = "ClusterFirst"
                  + enable_service_links             = true
                  + host_ipc                         = false
                  + host_network                     = false
                  + host_pid                         = false
                  + hostname                         = (known after apply)
                  + node_name                        = (known after apply)
                  + restart_policy                   = "Always"
                  + scheduler_name                   = (known after apply)
                  + service_account_name             = (known after apply)
                  + share_process_namespace          = false
                  + termination_grace_period_seconds = 30

                  + container {
                      + image                      = "fraud-api:v1-4392fb1"
                      + image_pull_policy          = "IfNotPresent"
                      + name                       = "fraud-api"
                      + restart_policy             = (known after apply)
                      + stdin                      = false
                      + stdin_once                 = false
                      + termination_message_path   = "/dev/termination-log"
                      + termination_message_policy = (known after apply)
                      + tty                        = false

                      + env_from {
                          + config_map_ref {
                              + name = "fraud-api-config"
                            }
                        }

                      + lifecycle {
                          + pre_stop {
                              + exec {
                                  + command = [
                                      + "sleep",
                                      + "5",
                                    ]
                                }
                            }
                        }

                      + liveness_probe {
                          + failure_threshold = 3
                          + period_seconds    = 10
                          + success_threshold = 1
                          + timeout_seconds   = 3

                          + http_get {
                              + path   = "/health"
                              + port   = "http"
                              + scheme = "HTTP"
                            }
                        }

                      + port {
                          + container_port = 8000
                          + name           = "http"
                          + protocol       = "TCP"
                        }

                      + readiness_probe {
                          + failure_threshold = 3
                          + period_seconds    = 5
                          + success_threshold = 1
                          + timeout_seconds   = 3

                          + http_get {
                              + path   = "/ready"
                              + port   = "http"
                              + scheme = "HTTP"
                            }
                        }

                      + resources {
                          + limits   = {
                              + "cpu"    = "1"
                              + "memory" = "512Mi"
                            }
                          + requests = {
                              + "cpu"    = "500m"
                              + "memory" = "256Mi"
                            }
                        }

                      + security_context {
                          + allow_privilege_escalation = false
                          + privileged                 = false
                          + read_only_root_filesystem  = true

                          + capabilities {
                              + drop = [
                                  + "ALL",
                                ]
                            }
                        }

                      + startup_probe {
                          + failure_threshold = 30
                          + period_seconds    = 2
                          + success_threshold = 1
                          + timeout_seconds   = 2

                          + http_get {
                              + path   = "/ready"
                              + port   = "http"
                              + scheme = "HTTP"
                            }
                        }

                      + volume_mount {
                          + mount_path        = "/tmp"
                          + mount_propagation = "None"
                          + name              = "tmp"
                          + read_only         = false
                        }
                    }

                  + image_pull_secrets (known after apply)

                  + readiness_gate (known after apply)

                  + security_context {
                      + run_as_group    = "10001"
                      + run_as_non_root = true
                      + run_as_user     = "10001"

                      + seccomp_profile {
                          + type = "RuntimeDefault"
                        }
                    }

                  + volume {
                      + name = "tmp"

                      + empty_dir {
                          + size_limit = "64Mi"
                        }
                    }
                }
            }
        }

      + timeouts {
          + create = "5m"
          + update = "5m"
        }
    }

  # module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api will be created
  + resource "kubernetes_horizontal_pod_autoscaler_v2" "api" {
      + id = (known after apply)

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/name"    = "fraud-api"
              + "app.kubernetes.io/part-of" = "fraud-detection"
            }
          + name             = "fraud-api"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }

      + spec {
          + max_replicas                      = 5
          + min_replicas                      = 3
          + target_cpu_utilization_percentage = (known after apply)

          + behavior {
              + scale_down {
                  + select_policy                = "Max"
                  + stabilization_window_seconds = 120

                  + policy {
                      + period_seconds = 30
                      + type           = "Pods"
                      + value          = 1
                    }
                }
              + scale_up {
                  + select_policy                = "Max"
                  + stabilization_window_seconds = 0

                  + policy {
                      + period_seconds = 30
                      + type           = "Pods"
                      + value          = 2
                    }
                }
            }

          + metric {
              + type = "Resource"

              + resource {
                  + name = "cpu"

                  + target {
                      + average_utilization = 70
                      + type                = "Utilization"
                    }
                }
            }

          + scale_target_ref {
              + api_version = "apps/v1"
              + kind        = "Deployment"
              + name        = "fraud-api"
            }
        }
    }

  # module.fraud_api.kubernetes_namespace_v1.this will be created
  + resource "kubernetes_namespace_v1" "this" {
      + id                               = (known after apply)
      + wait_for_default_service_account = false

      + metadata {
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/part-of" = "fraud-detection"
            }
          + name             = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }
    }

  # module.fraud_api.kubernetes_service_v1.api will be created
  + resource "kubernetes_service_v1" "api" {
      + id                     = (known after apply)
      + status                 = (known after apply)
      + wait_for_load_balancer = true

      + metadata {
          + annotations      = {
              + "prometheus.io/path"   = "/metrics"
              + "prometheus.io/port"   = "8000"
              + "prometheus.io/scrape" = "true"
            }
          + generation       = (known after apply)
          + labels           = {
              + "app.kubernetes.io/component" = "api"
              + "app.kubernetes.io/name"      = "fraud-api"
              + "app.kubernetes.io/part-of"   = "fraud-detection"
            }
          + name             = "fraud-api"
          + namespace        = "fraud-detection"
          + resource_version = (known after apply)
          + uid              = (known after apply)
        }

      + spec {
          + allocate_load_balancer_node_ports = true
          + cluster_ip                        = (known after apply)
          + cluster_ips                       = (known after apply)
          + external_traffic_policy           = (known after apply)
          + health_check_node_port            = (known after apply)
          + internal_traffic_policy           = (known after apply)
          + ip_families                       = (known after apply)
          + ip_family_policy                  = (known after apply)
          + publish_not_ready_addresses       = false
          + selector                          = {
              + "app.kubernetes.io/name" = "fraud-api"
            }
          + session_affinity                  = "None"
          + type                              = "NodePort"

          + port {
              + name        = "http"
              + node_port   = 30080
              + port        = 80
              + protocol    = "TCP"
              + target_port = "http"
            }

          + session_affinity_config (known after apply)
        }
    }

Plan: 5 to add, 0 to change, 0 to destroy.

Changes to Outputs:
  + image               = "fraud-api:v1-4392fb1"
  + image_tag           = "v1-4392fb1"
  + model_version       = "1"
  + namespace           = "fraud-detection"
  + service_cluster_dns = "http://fraud-api.fraud-detection.svc.cluster.local"
  + service_node_port   = 30080
  + service_url         = (known after apply)
module.fraud_api.kubernetes_namespace_v1.this: Creating...
module.fraud_api.kubernetes_namespace_v1.this: Creation complete after 0s [id=fraud-detection]
module.fraud_api.kubernetes_config_map_v1.api: Creating...
module.fraud_api.kubernetes_service_v1.api: Creating...
module.fraud_api.kubernetes_config_map_v1.api: Creation complete after 0s [id=fraud-detection/fraud-api-config]
module.fraud_api.kubernetes_service_v1.api: Creation complete after 0s [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Creating...
module.fraud_api.kubernetes_deployment_v1.api: Still creating... [00m10s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Creation complete after 15s [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Creating...
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Creation complete after 0s [id=fraud-detection/fraud-api]
data.kubernetes_nodes.all: Reading...
data.kubernetes_nodes.all: Read complete after 1s [id=438ddeaa38f3e46f462a56926417043c60c3a6ee0b8972ff45d4c91e8f0ef68b]

Apply complete! Resources: 5 added, 0 changed, 0 destroyed.

Outputs:

image = "fraud-api:v1-4392fb1"
image_tag = "v1-4392fb1"
model_version = "1"
namespace = "fraud-detection"
service_cluster_dns = "http://fraud-api.fraud-detection.svc.cluster.local"
service_node_port = 30080
service_url = "http://192.168.58.2:30080"
[deploy 16:15:17] smoke test http://192.168.58.2:30080/ready
[deploy 16:15:17] ready: {"status":"ready","model_version":"1"}
http://192.168.58.2:30080
(exit code 0)
```

```text
$ kubectl -n fraud-detection get deploy,rs,pods,svc,hpa,cm
NAME                        READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/fraud-api   3/3     3            3           21s

NAME                                   DESIRED   CURRENT   READY   AGE
replicaset.apps/fraud-api-7bc9786bff   3         3         3       21s

NAME                             READY   STATUS    RESTARTS   AGE
pod/fraud-api-7bc9786bff-6447r   1/1     Running   0          21s
pod/fraud-api-7bc9786bff-b29zh   1/1     Running   0          21s
pod/fraud-api-7bc9786bff-clbt5   1/1     Running   0          21s

NAME                TYPE       CLUSTER-IP      EXTERNAL-IP   PORT(S)        AGE
service/fraud-api   NodePort   10.105.215.95   <none>        80:30080/TCP   21s

NAME                                            REFERENCE              TARGETS              MINPODS   MAXPODS   REPLICAS   AGE
horizontalpodautoscaler.autoscaling/fraud-api   Deployment/fraud-api   cpu: <unknown>/70%   3         5         3          5s

NAME                         DATA   AGE
configmap/fraud-api-config   5      21s
configmap/kube-root-ca.crt   1      21s
(exit code 0)
```


## 3. Idempotency: a second plan changes nothing

```text
$ terraform -chdir=infra/terraform plan -no-color -input=false -detailed-exitcode -var image_tag=v1-4392fb1 -var model_version=1
module.fraud_api.kubernetes_namespace_v1.this: Refreshing state... [id=fraud-detection]
module.fraud_api.kubernetes_config_map_v1.api: Refreshing state... [id=fraud-detection/fraud-api-config]
module.fraud_api.kubernetes_service_v1.api: Refreshing state... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Refreshing state... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Refreshing state... [id=fraud-detection/fraud-api]
data.kubernetes_nodes.all: Reading...
data.kubernetes_nodes.all: Read complete after 0s [id=438ddeaa38f3e46f462a56926417043c60c3a6ee0b8972ff45d4c91e8f0ef68b]

No changes. Your infrastructure matches the configuration.

Terraform has compared your real infrastructure against your configuration
and found no differences, so no changes are needed.
(exit code 0)
```


## 4. Code change -> new image -> Terraform rolling update under load

Real code change (startup log now includes the training run and effective settings), committed as `31ac4d3`, built with `scripts/build_image.sh` into the clean tag `fraud-api:v1-31ac4d3`.

```text
$ git show --stat --format='%h %s' 31ac4d3 && git show 31ac4d3 -- app/main.py | sed -n '/^@@/,$p'
31ac4d3 API: log training run and effective settings at startup

 app/main.py | 10 +++++++++-
 1 file changed, 9 insertions(+), 1 deletion(-)
@@ -40,7 +40,15 @@ async def lifespan(app: FastAPI):
     loaded = load_model(settings.model_path, settings.model_n_jobs)
     app.state.model = loaded
     MODEL_INFO.labels(model_name=loaded.info.get("name", "fraud-detector"), model_version=loaded.version).set(1)
-    log.info("Loaded model %s v%s from %s", loaded.info.get("name"), loaded.version, settings.model_path)
+    log.info(
+        "Loaded model %s v%s (training run %s) from %s; decision_threshold=%s, max_batch_size=%s",
+        loaded.info.get("name"),
+        loaded.version,
+        loaded.info.get("run_name", "unknown"),
+        settings.model_path,
+        settings.decision_threshold,
+        settings.max_batch_size,
+    )
     yield
 
 
(exit code 0)
```

```text
$ docker image ls fraud-api --format '{{.Repository}}:{{.Tag}}  {{.Size}}  {{.CreatedSince}}'
fraud-api:v1-31ac4d3  592MB  11 seconds ago
fraud-api:v1-4392fb1  592MB  55 minutes ago
(exit code 0)
```

During the deploy, 1 client sends real data/test.csv transactions continuously (new connection per request, `--fail-on-error`), and `kubectl get pods -w` records pod events.

```text
$ scripts/deploy.sh v1-31ac4d3
[deploy 16:16:34] image fraud-api:v1-31ac4d3 exists locally
[deploy 16:16:34] model version (from image label): 1
[deploy 16:16:35] loading fraud-api:v1-31ac4d3 into minikube profile 'fraud-detection'
[deploy 16:17:00] terraform init
[deploy 16:17:03] terraform validate
Success! The configuration is valid.

[deploy 16:17:04] terraform apply (image_tag=v1-31ac4d3, model_version=1)
module.fraud_api.kubernetes_namespace_v1.this: Refreshing state... [id=fraud-detection]
module.fraud_api.kubernetes_config_map_v1.api: Refreshing state... [id=fraud-detection/fraud-api-config]
module.fraud_api.kubernetes_service_v1.api: Refreshing state... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Refreshing state... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Refreshing state... [id=fraud-detection/fraud-api]

Terraform used the selected providers to generate the following execution
plan. Resource actions are indicated with the following symbols:
  ~ update in-place
 <= read (data resources)

Terraform will perform the following actions:

  # data.kubernetes_nodes.all will be read during apply
  # (depends on a resource or a module with changes pending)
 <= data "kubernetes_nodes" "all" {
      + id    = (known after apply)
      + nodes = (known after apply)
    }

  # module.fraud_api.kubernetes_deployment_v1.api will be updated in-place
  ~ resource "kubernetes_deployment_v1" "api" {
        id               = "fraud-detection/fraud-api"
        # (1 unchanged attribute hidden)

      ~ spec {
            # (5 unchanged attributes hidden)

          ~ template {
              ~ metadata {
                  ~ labels           = {
                      ~ "app.kubernetes.io/version"   = "v1-4392fb1" -> "v1-31ac4d3"
                        # (4 unchanged elements hidden)
                    }
                    name             = null
                    # (6 unchanged attributes hidden)
                }
              ~ spec {
                    # (18 unchanged attributes hidden)

                  ~ container {
                      ~ image                      = "fraud-api:v1-4392fb1" -> "fraud-api:v1-31ac4d3"
                        name                       = "fraud-api"
                        # (10 unchanged attributes hidden)

                        # (9 unchanged blocks hidden)
                    }

                    # (2 unchanged blocks hidden)
                }
            }

            # (2 unchanged blocks hidden)
        }

        # (2 unchanged blocks hidden)
    }

Plan: 0 to add, 1 to change, 0 to destroy.

Changes to Outputs:
  ~ image               = "fraud-api:v1-4392fb1" -> "fraud-api:v1-31ac4d3"
  ~ image_tag           = "v1-4392fb1" -> "v1-31ac4d3"
  ~ service_url         = "http://192.168.58.2:30080" -> (known after apply)
module.fraud_api.kubernetes_deployment_v1.api: Modifying... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m10s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m20s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m28s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m38s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Modifications complete after 44s [id=fraud-detection/fraud-api]
data.kubernetes_nodes.all: Reading...
data.kubernetes_nodes.all: Read complete after 0s [id=ec4b120562abdf8d72d3c62a28eacd6db9ac2a8c3dd4b739e378ed6f36189805]

Apply complete! Resources: 0 added, 1 changed, 0 destroyed.

Outputs:

image = "fraud-api:v1-31ac4d3"
image_tag = "v1-31ac4d3"
model_version = "1"
namespace = "fraud-detection"
service_cluster_dns = "http://fraud-api.fraud-detection.svc.cluster.local"
service_node_port = 30080
service_url = "http://192.168.58.2:30080"
[deploy 16:17:51] smoke test http://192.168.58.2:30080/ready
[deploy 16:17:51] ready: {"status":"ready","model_version":"1"}
http://192.168.58.2:30080
(exit code 0)
```

Terraform's part of the deploy output (the Deployment is the only changed resource; the new image tag changes the pod template, which Kubernetes rolls out one pod at a time):

```text
Terraform will perform the following actions:
  # data.kubernetes_nodes.all will be read during apply
  # (depends on a resource or a module with changes pending)
  # module.fraud_api.kubernetes_deployment_v1.api will be updated in-place
  ~ resource "kubernetes_deployment_v1" "api" {
        # (1 unchanged attribute hidden)
      ~ spec {
            # (5 unchanged attributes hidden)
          ~ template {
              ~ metadata {
                  ~ labels           = {
                      ~ "app.kubernetes.io/version"   = "v1-4392fb1" -> "v1-31ac4d3"
                        # (4 unchanged elements hidden)
                    # (6 unchanged attributes hidden)
              ~ spec {
                    # (18 unchanged attributes hidden)
                  ~ container {
                      ~ image                      = "fraud-api:v1-4392fb1" -> "fraud-api:v1-31ac4d3"
                        # (10 unchanged attributes hidden)
                        # (9 unchanged blocks hidden)
                    # (2 unchanged blocks hidden)
            # (2 unchanged blocks hidden)
        # (2 unchanged blocks hidden)
Plan: 0 to add, 1 to change, 0 to destroy.
  ~ image               = "fraud-api:v1-4392fb1" -> "fraud-api:v1-31ac4d3"
  ~ image_tag           = "v1-4392fb1" -> "v1-31ac4d3"
  ~ service_url         = "http://192.168.58.2:30080" -> (known after apply)
module.fraud_api.kubernetes_deployment_v1.api: Modifying... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m10s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m20s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m28s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Still modifying... [id=fraud-detection/fraud-api, 00m38s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Modifications complete after 44s [id=fraud-detection/fraud-api]
Apply complete! Resources: 0 added, 1 changed, 0 destroyed.
```

Pod events during the apply (`kubectl get pods -w`): each new pod is Running 1/1 before an old one starts Terminating (maxUnavailable 0, maxSurge 1):

```text
[16:16:25]  ADDED     fraud-api-7bc9786bff-6447r  1/1  Running
[16:16:25]  ADDED     fraud-api-7bc9786bff-b29zh  1/1  Running
[16:16:25]  ADDED     fraud-api-7bc9786bff-clbt5  1/1  Running
[16:17:06]  ADDED     fraud-api-5b4b7db5cf-h5d4m  0/1  Pending
[16:17:06]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  0/1  Pending
[16:17:06]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  0/1  ContainerCreating
[16:17:07]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  0/1  ContainerCreating
[16:17:07]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  0/1  Running
[16:17:09]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  0/1  Running
[16:17:15]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  0/1  Running
[16:17:15]  MODIFIED  fraud-api-5b4b7db5cf-h5d4m  1/1  Running
[16:17:20]  MODIFIED  fraud-api-7bc9786bff-clbt5  1/1  Terminating
[16:17:20]  ADDED     fraud-api-5b4b7db5cf-qglgx  0/1  Pending
[16:17:20]  MODIFIED  fraud-api-7bc9786bff-clbt5  1/1  Terminating
[16:17:20]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  0/1  Pending
[16:17:20]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  0/1  ContainerCreating
[16:17:20]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  0/1  ContainerCreating
[16:17:21]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  0/1  Running
[16:17:22]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  0/1  Running
[16:17:26]  MODIFIED  fraud-api-7bc9786bff-clbt5  0/1  Completed
[16:17:27]  MODIFIED  fraud-api-7bc9786bff-clbt5  0/1  Completed
[16:17:27]  DELETED   fraud-api-7bc9786bff-clbt5  0/1  Completed
[16:17:27]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  0/1  Running
[16:17:27]  MODIFIED  fraud-api-5b4b7db5cf-qglgx  1/1  Running
[16:17:32]  MODIFIED  fraud-api-7bc9786bff-b29zh  1/1  Terminating
[16:17:32]  MODIFIED  fraud-api-7bc9786bff-b29zh  1/1  Terminating
[16:17:32]  ADDED     fraud-api-5b4b7db5cf-d2npb  0/1  Pending
[16:17:32]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  0/1  Pending
[16:17:32]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  0/1  ContainerCreating
[16:17:33]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  0/1  ContainerCreating
[16:17:33]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  0/1  Running
[16:17:34]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  0/1  Running
[16:17:39]  MODIFIED  fraud-api-7bc9786bff-b29zh  0/1  Completed
[16:17:39]  MODIFIED  fraud-api-7bc9786bff-b29zh  0/1  Completed
[16:17:39]  DELETED   fraud-api-7bc9786bff-b29zh  0/1  Completed
[16:17:42]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  0/1  Running
[16:17:42]  MODIFIED  fraud-api-5b4b7db5cf-d2npb  1/1  Running
[16:17:47]  MODIFIED  fraud-api-7bc9786bff-6447r  1/1  Terminating
[16:17:47]  MODIFIED  fraud-api-7bc9786bff-6447r  1/1  Terminating
[16:17:53]  MODIFIED  fraud-api-7bc9786bff-6447r  0/1  Completed
[16:17:53]  MODIFIED  fraud-api-7bc9786bff-6447r  0/1  Completed
[16:17:53]  DELETED   fraud-api-7bc9786bff-6447r  0/1  Completed
```

Load during the whole deploy:

```text
concurrency=1 keepalive=False duration=120.0s requests=3,048 errors=0 throughput=25.4 req/s
latency ms: p50=32.7 p95=75.6 p99=112.0 max=210.0
```

```text
$ kubectl -n fraud-detection get rs -o wide
NAME                   DESIRED   CURRENT   READY   AGE     CONTAINERS   IMAGES                 SELECTOR
fraud-api-5b4b7db5cf   3         3         3       87s     fraud-api    fraud-api:v1-31ac4d3   app.kubernetes.io/name=fraud-api,pod-template-hash=5b4b7db5cf
fraud-api-7bc9786bff   0         0         0       3m32s   fraud-api    fraud-api:v1-4392fb1   app.kubernetes.io/name=fraud-api,pod-template-hash=7bc9786bff
(exit code 0)
```

```text
$ kubectl -n fraud-detection get pods -o custom-columns=POD:.metadata.name,IMAGE:.spec.containers[0].image,VERSION_LABEL:.metadata.labels.app\.kubernetes\.io/version,READY:.status.containerStatuses[0].ready
POD                          IMAGE                  VERSION_LABEL   READY
fraud-api-5b4b7db5cf-d2npb   fraud-api:v1-31ac4d3   <none>          true
fraud-api-5b4b7db5cf-h5d4m   fraud-api:v1-31ac4d3   <none>          true
fraud-api-5b4b7db5cf-qglgx   fraud-api:v1-31ac4d3   <none>          true
(exit code 0)
```

```text
$ kubectl -n fraud-detection logs deploy/fraud-api | grep 'Loaded model'
Found 3 pods, using pod/fraud-api-5b4b7db5cf-h5d4m
2026-12-11 11:17:14,719 INFO fraud-api: Loaded model fraud-detector v1 (training run rf_class_weight_balanced) from /app/model_artifacts; decision_threshold=0.5, max_batch_size=1000
(exit code 0)
```

```text
$ terraform -chdir=infra/terraform plan -no-color -input=false -detailed-exitcode -var image_tag=v1-31ac4d3 -var model_version=1 | tail -4
No changes. Your infrastructure matches the configuration.

Terraform has compared your real infrastructure against your configuration
and found no differences, so no changes are needed.
(exit code 0)
```

(The VERSION_LABEL column above printed <none> because shell quoting mangled the escaped dots in the custom-columns path; the labels read directly:)

```text
$ kubectl -n fraud-detection get pods -o jsonpath='{range .items[*]}{.metadata.name}{"  version="}{.metadata.labels.app\.kubernetes\.io/version}{"  model="}{.metadata.labels.fraud\.model/version}{"\n"}{end}'
fraud-api-5b4b7db5cf-d2npb  version=v1-31ac4d3  model=1
fraud-api-5b4b7db5cf-h5d4m  version=v1-31ac4d3  model=1
fraud-api-5b4b7db5cf-qglgx  version=v1-31ac4d3  model=1
(exit code 0)
```


## 5. terraform destroy, then one command recreates everything

```text
$ terraform -chdir=infra/terraform destroy -auto-approve -no-color -input=false -var image_tag=v1-31ac4d3 -var model_version=1 | grep -vE '^\s+[-] |^\s+\}|^\s+# \(|^\s*$' | tail -25
  # module.fraud_api.kubernetes_deployment_v1.api will be destroyed
                    name             = null
                                    ] -> null
                                ] -> null
  # module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api will be destroyed
  # module.fraud_api.kubernetes_namespace_v1.this will be destroyed
  # module.fraud_api.kubernetes_service_v1.api will be destroyed
                ]
        ] -> null
            ] -> null
            ] -> null
Plan: 0 to add, 0 to change, 5 to destroy.
Changes to Outputs:
module.fraud_api.kubernetes_service_v1.api: Destroying... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Destroying... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Destruction complete after 0s
module.fraud_api.kubernetes_service_v1.api: Destruction complete after 0s
module.fraud_api.kubernetes_deployment_v1.api: Destroying... [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Destruction complete after 0s
module.fraud_api.kubernetes_config_map_v1.api: Destroying... [id=fraud-detection/fraud-api-config]
module.fraud_api.kubernetes_config_map_v1.api: Destruction complete after 0s
module.fraud_api.kubernetes_namespace_v1.this: Destroying... [id=fraud-detection]
module.fraud_api.kubernetes_namespace_v1.this: Still destroying... [id=fraud-detection, 00m10s elapsed]
module.fraud_api.kubernetes_namespace_v1.this: Destruction complete after 11s
Destroy complete! Resources: 5 destroyed.
(exit code 0)
```

```text
$ kubectl get namespace fraud-detection; terraform -chdir=infra/terraform state list | wc -l
Error from server (NotFound): namespaces "fraud-detection" not found
0
(exit code 0)
```

Recreate the full working deployment with a single command:

```text
$ scripts/deploy.sh v1-31ac4d3 2>&1 | grep -vE '^\s+[+~-] |^\s+\}|^\s+\(known|^\s+# |^\s*$'
[deploy 16:19:00] image fraud-api:v1-31ac4d3 exists locally
[deploy 16:19:01] model version (from image label): 1
[deploy 16:19:02] loading fraud-api:v1-31ac4d3 into minikube profile 'fraud-detection'
[deploy 16:19:23] terraform init
[deploy 16:19:25] terraform validate
Success! The configuration is valid.
[deploy 16:19:26] terraform apply (image_tag=v1-31ac4d3, model_version=1)
Terraform used the selected providers to generate the following execution
plan. Resource actions are indicated with the following symbols:
 <= read (data resources)
Terraform will perform the following actions:
 <= data "kubernetes_nodes" "all" {
                                    ]
                                ]
Plan: 5 to add, 0 to change, 0 to destroy.
Changes to Outputs:
module.fraud_api.kubernetes_namespace_v1.this: Creating...
module.fraud_api.kubernetes_namespace_v1.this: Creation complete after 0s [id=fraud-detection]
module.fraud_api.kubernetes_config_map_v1.api: Creating...
module.fraud_api.kubernetes_service_v1.api: Creating...
module.fraud_api.kubernetes_config_map_v1.api: Creation complete after 0s [id=fraud-detection/fraud-api-config]
module.fraud_api.kubernetes_service_v1.api: Creation complete after 0s [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_deployment_v1.api: Creating...
module.fraud_api.kubernetes_deployment_v1.api: Still creating... [00m08s elapsed]
module.fraud_api.kubernetes_deployment_v1.api: Creation complete after 14s [id=fraud-detection/fraud-api]
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Creating...
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api: Creation complete after 0s [id=fraud-detection/fraud-api]
data.kubernetes_nodes.all: Reading...
data.kubernetes_nodes.all: Read complete after 0s [id=ec4b120562abdf8d72d3c62a28eacd6db9ac2a8c3dd4b739e378ed6f36189805]
Apply complete! Resources: 5 added, 0 changed, 0 destroyed.
Outputs:
image = "fraud-api:v1-31ac4d3"
image_tag = "v1-31ac4d3"
model_version = "1"
namespace = "fraud-detection"
service_cluster_dns = "http://fraud-api.fraud-detection.svc.cluster.local"
service_node_port = 30080
service_url = "http://192.168.58.2:30080"
[deploy 16:19:42] smoke test http://192.168.58.2:30080/ready
[deploy 16:19:42] ready: {"status":"ready","model_version":"1"}
http://192.168.58.2:30080
(exit code 0)
```

scripts/deploy.sh wall time: 42 s (including minikube image load).

```text
$ kubectl -n fraud-detection get deploy,rs,pods,svc,hpa
NAME                        READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/fraud-api   3/3     3            3           15s

NAME                                   DESIRED   CURRENT   READY   AGE
replicaset.apps/fraud-api-5b4b7db5cf   3         3         3       15s

NAME                             READY   STATUS    RESTARTS   AGE
pod/fraud-api-5b4b7db5cf-jk9zv   1/1     Running   0          15s
pod/fraud-api-5b4b7db5cf-lx79g   1/1     Running   0          15s
pod/fraud-api-5b4b7db5cf-qzdxp   1/1     Running   0          15s

NAME                TYPE       CLUSTER-IP       EXTERNAL-IP   PORT(S)        AGE
service/fraud-api   NodePort   10.107.112.147   <none>        80:30080/TCP   15s

NAME                                            REFERENCE              TARGETS              MINPODS   MAXPODS   REPLICAS   AGE
horizontalpodautoscaler.autoscaling/fraud-api   Deployment/fraud-api   cpu: <unknown>/70%   3         5         3          1s
(exit code 0)
```


## 6. Verification of the final Terraform deployment

`scripts/k8s_verify.sh` (full run) against the deployment recreated in step 5. Full report: [phase5-k8s-verify.md](phase5-k8s-verify.md). It ran on commit 31ac4d3; the only uncommitted files at that time were README.md and these evidence files. Summary:

- Deployment rolled out: 3/3 pods ready
- Smoke test: /health, /ready, /model and 20 real replayed transactions via the Service
- Self-healing: deleted `fraud-api-5b4b7db5cf-jk9zv`; ReplicaSet created a replacement, back to 3/3 ready in 9s
- Rolling update: LOG_LEVEL INFO->WARNING, ReplicaSet `fraud-api-5b4b7db5cf` -> `fraud-api-6566ddc4d6` in 39s; **0 failed out of 5,247 requests** sent during the rollout
- Full test set (554,082 transactions) through the Service: confusion matrix identical to Phase 1 (88 FP, 4 FN)
- HPA: scaled 3 -> 5 pods under load (max 5), back to 3 after the load stopped

Full test set through the Service, standalone run (must equal Phase 1: precision 0.9490, recall 0.9976, 88 FP, 4 FN):

```text
$ kubectl -n fraud-detection get pods -o wide --no-headers | awk '{print $1, $2, $3}'
fraud-api-5f444c944-97448 1/1 Running
fraud-api-5f444c944-bq2xp 1/1 Running
fraud-api-5f444c944-d6r7f 1/1 Running
(exit code 0)
```

```text
$ .venv/bin/python scripts/evaluate_api.py --url $(terraform -chdir=infra/terraform output -raw service_url) --check-against model_artifacts/model_info.json
API http://192.168.58.2:30080: {'status': 'ready', 'model_version': '1'}
Scored 554,082 transactions via /predict/batch in 36.9s (15,011 tx/s)
  test_precision   0.9490
  test_recall      0.9976
  test_f1          0.9727
  test_pr_auc      0.9981
  test_roc_auc     0.9987
  test_tn          552,351
  test_fp          88
  test_fn          4
  test_tp          1,639
CHECK PASSED: confusion matrix identical to offline test results in model_artifacts/model_info.json
/predict latency over 200 sequential requests: p50=30.7 ms  p95=41.4 ms  p99=54.2 ms
(exit code 0)
```


## 7. No drift after the verification

k8s_verify.sh changed the cluster with kubectl (pod delete, ConfigMap patch + rollout restart, HPA scaling) and restored the ConfigMap. Terraform still sees no difference: the HPA-owned replica count and the restartedAt annotation are ignored, and everything else matches the code.

```text
$ terraform -chdir=infra/terraform plan -no-color -input=false -detailed-exitcode -var image_tag=v1-31ac4d3 -var model_version=1 | tail -4
No changes. Your infrastructure matches the configuration.

Terraform has compared your real infrastructure against your configuration
and found no differences, so no changes are needed.
(exit code 0)
```

```text
$ terraform -chdir=infra/terraform state list
data.kubernetes_nodes.all
module.fraud_api.kubernetes_config_map_v1.api
module.fraud_api.kubernetes_deployment_v1.api
module.fraud_api.kubernetes_horizontal_pod_autoscaler_v2.api
module.fraud_api.kubernetes_namespace_v1.this
module.fraud_api.kubernetes_service_v1.api
(exit code 0)
```

```text
$ terraform -chdir=infra/terraform output
image = "fraud-api:v1-31ac4d3"
image_tag = "v1-31ac4d3"
model_version = "1"
namespace = "fraud-detection"
service_cluster_dns = "http://fraud-api.fraud-detection.svc.cluster.local"
service_node_port = 30080
service_url = "http://192.168.58.2:30080"
(exit code 0)
```

