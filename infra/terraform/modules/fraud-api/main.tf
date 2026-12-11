# Native Terraform version of k8s/00..04 (Phase 4), same settings and labels.

locals {
  # Labels shared by all objects of the app (identical to k8s/).
  labels = {
    "app.kubernetes.io/name"      = var.app_name
    "app.kubernetes.io/component" = "api"
    "app.kubernetes.io/part-of"   = "fraud-detection"
  }
  selector = { "app.kubernetes.io/name" = var.app_name }

  pod_labels = merge(local.labels, {
    "app.kubernetes.io/version" = var.image_tag
    "fraud.model/version"       = var.model_version
  })

  prometheus_annotations = {
    "prometheus.io/scrape" = "true"
    "prometheus.io/port"   = tostring(var.container_port)
    "prometheus.io/path"   = "/metrics"
  }

  # Pods read env vars only at start. Putting a hash of the config into the pod
  # template means any config change alters the template -> rolling update.
  config_checksum = sha256(jsonencode(var.env))

  # "512Mi" -> 512 (MiB), for the memory budget check below.
  mem_limit_mib = tonumber(regex("^([0-9]+)", var.memory_limit)[0]) * lookup(
    { Ki = 1 / 1024, Mi = 1, Gi = 1024 }, regex("(Ki|Mi|Gi)$", var.memory_limit)[0]
  )

  image = "${var.image_name}:${var.image_tag}"
}

resource "kubernetes_namespace_v1" "this" {
  metadata {
    name   = var.namespace
    labels = { "app.kubernetes.io/part-of" = "fraud-detection" }
  }
}

resource "kubernetes_config_map_v1" "api" {
  metadata {
    name      = "${var.app_name}-config"
    namespace = kubernetes_namespace_v1.this.metadata[0].name
    labels = {
      "app.kubernetes.io/name"    = var.app_name
      "app.kubernetes.io/part-of" = "fraud-detection"
    }
  }
  data = var.env
}

resource "kubernetes_deployment_v1" "api" {
  metadata {
    name      = var.app_name
    namespace = kubernetes_namespace_v1.this.metadata[0].name
    labels    = local.labels
  }

  # terraform apply waits until the rollout has finished (or fails after the timeout).
  wait_for_rollout = true
  timeouts {
    create = "5m"
    update = "5m"
  }

  spec {
    replicas                  = var.min_replicas # initial count; afterwards the HPA owns it
    revision_history_limit    = 5                # old ReplicaSets kept for rollback
    min_ready_seconds         = 5
    progress_deadline_seconds = 300

    selector {
      match_labels = local.selector
    }

    strategy {
      type = "RollingUpdate"
      rolling_update {
        max_unavailable = "0" # never below the desired count during an update
        max_surge       = "1" # replace pods one at a time
      }
    }

    template {
      metadata {
        labels = local.pod_labels
        annotations = merge(local.prometheus_annotations, {
          "checksum/config" = local.config_checksum
        })
      }

      spec {
        termination_grace_period_seconds = 30

        security_context {
          run_as_non_root = true
          run_as_user     = 10001 # matches USER 10001 in docker/Dockerfile
          run_as_group    = 10001
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        container {
          name              = var.app_name
          image             = local.image
          image_pull_policy = "IfNotPresent" # loaded into Minikube, no registry yet

          port {
            name           = "http"
            container_port = var.container_port
            protocol       = "TCP"
          }

          env_from {
            config_map_ref {
              name = kubernetes_config_map_v1.api.metadata[0].name
            }
          }

          resources {
            requests = {
              cpu    = var.cpu_request
              memory = var.memory_request
            }
            limits = {
              cpu    = var.cpu_limit
              memory = var.memory_limit
            }
          }

          startup_probe { # measured startup 7-10 s; allow 60 s on a busy node
            http_get {
              path = "/ready"
              port = "http"
            }
            period_seconds    = 2
            timeout_seconds   = 2
            failure_threshold = 30
          }

          readiness_probe { # traffic only once the model is loaded
            http_get {
              path = "/ready"
              port = "http"
            }
            period_seconds    = 5
            timeout_seconds   = 3
            failure_threshold = 3
          }

          liveness_probe { # restart if the process stops answering
            http_get {
              path = "/health"
              port = "http"
            }
            period_seconds    = 10
            timeout_seconds   = 3
            failure_threshold = 3
          }

          lifecycle {
            pre_stop { # keep serving while the pod is removed from the Service endpoints
              exec {
                command = ["sleep", "5"]
              }
            }
          }

          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          volume_mount {
            name       = "tmp"
            mount_path = "/tmp"
          }
        }

        volume {
          name = "tmp" # writable scratch space; the root filesystem is read-only
          empty_dir {
            size_limit = "64Mi"
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      # The HPA changes the replica count; Terraform must not reset it on every apply.
      spec[0].replicas,
      # Set by `kubectl rollout restart` (used by scripts/k8s_verify.sh); not drift we care about.
      spec[0].template[0].metadata[0].annotations["kubectl.kubernetes.io/restartedAt"],
    ]

    precondition {
      condition     = startswith(var.image_tag, "v${var.model_version}-")
      error_message = "image_tag ${var.image_tag} does not contain model version ${var.model_version} (expected prefix v${var.model_version}-)."
    }
  }
}

resource "kubernetes_service_v1" "api" {
  metadata {
    name        = var.app_name
    namespace   = kubernetes_namespace_v1.this.metadata[0].name
    labels      = local.labels
    annotations = local.prometheus_annotations
  }

  spec {
    type     = "NodePort"
    selector = local.selector
    port {
      name        = "http" # named port for a Prometheus ServiceMonitor (Phase 7)
      port        = 80
      target_port = "http"
      node_port   = var.node_port
      protocol    = "TCP"
    }
  }
}

resource "kubernetes_horizontal_pod_autoscaler_v2" "api" {
  metadata {
    name      = var.app_name
    namespace = kubernetes_namespace_v1.this.metadata[0].name
    labels = {
      "app.kubernetes.io/name"    = var.app_name
      "app.kubernetes.io/part-of" = "fraud-detection"
    }
  }

  spec {
    min_replicas = var.min_replicas
    max_replicas = var.max_replicas

    scale_target_ref {
      api_version = "apps/v1"
      kind        = "Deployment"
      name        = kubernetes_deployment_v1.api.metadata[0].name
    }

    metric {
      type = "Resource"
      resource {
        name = "cpu"
        target {
          type                = "Utilization"
          average_utilization = var.hpa_cpu_target
        }
      }
    }

    behavior {
      scale_up {
        stabilization_window_seconds = 0 # react to load immediately
        select_policy                = "Max"
        policy {
          type           = "Pods"
          value          = 2
          period_seconds = 30
        }
      }
      scale_down {
        stabilization_window_seconds = 120 # 2 min of low load before removing pods
        select_policy                = "Max"
        policy {
          type           = "Pods"
          value          = 1
          period_seconds = 30
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.max_replicas * local.mem_limit_mib <= var.memory_budget_mib
      error_message = "max_replicas (${var.max_replicas}) x memory_limit (${local.mem_limit_mib} MiB) exceeds memory_budget_mib (${var.memory_budget_mib})."
    }
  }
}
