# Monitoring for the fraud API: Prometheus (+ kube-state-metrics) and Grafana, as two
# pinned Helm releases in their own namespace. Everything (scrape jobs, alert rules,
# datasource, dashboard) is defined here and in rules/ + dashboards/, so the whole stack
# is recreated by `terraform apply`.

locals {
  prometheus_release = "prometheus"
  # Service names the charts derive from the release names.
  prometheus_service = "${local.prometheus_release}-server"
  ksm_service        = "${local.prometheus_release}-kube-state-metrics"

  # ---- memory budget: ~384 MiB requests / ~1 GiB limits for the whole stack ----
  # Measured after the first deploy (kubectl top): prometheus-server 74Mi with ~1,340 series
  # (scrape jobs filtered to what we chart), config reloader 17Mi, kube-state-metrics 24Mi
  # (3 collectors, 2 namespaces), Grafana 245Mi and still starting. Requests ~ steady-state
  # use (what the scheduler reserves); limits leave headroom for queries and Grafana start-up.
  resources = {
    prometheus = { requests = { cpu = "100m", memory = "128Mi" }, limits = { cpu = "500m", memory = "384Mi" } }
    reloader   = { requests = { cpu = "5m", memory = "16Mi" }, limits = { cpu = "50m", memory = "32Mi" } }
    ksm        = { requests = { cpu = "10m", memory = "48Mi" }, limits = { cpu = "100m", memory = "96Mi" } }
    # Grafana 13 needs ~250Mi; limit 512Mi. CPU limit 1 (not reserved: the request is 50m)
    # because a fresh pod migrates its SQLite database at start; at 500m that took > 2.5 min
    # and the liveness probe killed it.
    grafana = { requests = { cpu = "50m", memory = "192Mi" }, limits = { cpu = "1", memory = "512Mi" } }
  }

  rule_vars = {
    app_namespace = var.app_namespace
    app_name      = var.app_name
  }

  prometheus_values = {
    # Only what we use: no Alertmanager (alerts are evaluated and shown by Prometheus
    # itself; routing to email/Slack would need Alertmanager), no Pushgateway (nothing
    # pushes), no node-exporter (host metrics; pod CPU/memory come from cAdvisor).
    alertmanager             = { enabled = false }
    prometheus-pushgateway   = { enabled = false }
    prometheus-node-exporter = { enabled = false }

    kube-state-metrics = {
      enabled = true
      # Only the object kinds and namespaces we chart/alert on: a fraction of the default
      # series count and memory.
      collectors       = ["deployments", "pods", "horizontalpodautoscalers"]
      namespaces       = "${var.app_namespace},${var.namespace}"
      prometheusScrape = false # scraped by the explicit job below, not via annotations
      resources        = local.resources.ksm
    }

    configmapReload = { prometheus = { resources = local.resources.reloader } }

    server = {
      global = {
        scrape_interval     = var.scrape_interval
        evaluation_interval = var.scrape_interval
        scrape_timeout      = "10s"
      }
      retention        = var.retention
      retentionSize    = var.retention_size
      persistentVolume = { enabled = true, size = var.prometheus_storage_size }
      resources        = local.resources.prometheus
      service          = { type = "NodePort", nodePort = var.prometheus_node_port }
    }

    # ---- scrape jobs ----
    # The chart's defaults scrape everything annotated in the cluster plus the API server
    # and kubelet. We keep two of them and add two explicit jobs: fewer series, less
    # memory, and the API pods are scraped exactly once (both the pods and the Service
    # carry prometheus.io annotations, so the default pod + endpoint jobs would scrape twice).
    scrapeConfigs = {
      kubernetes-api-servers            = { enabled = false }
      kubernetes-nodes                  = { enabled = false }
      kubernetes-service-endpoints      = { enabled = false }
      kubernetes-service-endpoints-slow = { enabled = false }
      prometheus-pushgateway            = { enabled = false }
      kubernetes-services               = { enabled = false }
      kubernetes-pods                   = { enabled = false }
      kubernetes-pods-slow              = { enabled = false }

      # Container CPU/memory from the kubelet's built-in cAdvisor; keep only the series
      # the dashboard and budget checks use.
      kubernetes-nodes-cadvisor = {
        metric_relabel_configs = [{
          source_labels = ["__name__"]
          action        = "keep"
          regex         = "container_cpu_usage_seconds_total|container_memory_working_set_bytes|container_cpu_cfs_(throttled_)?periods_total"
        }]
      }

      # Every API pod, found through the Kubernetes API (role: pod), so new pods from
      # a rollout or the HPA are scraped automatically and deleted ones disappear.
      # LABELS choose WHICH pods (app identity, the same selector the Deployment uses);
      # ANNOTATIONS say HOW to scrape them (prometheus.io/scrape, port, path set by the
      # fraud-api module). Labels are for selecting objects; annotations are free-form
      # metadata that tools read and nothing selects on.
      fraud-api = {
        job_name = "fraud-api"
        kubernetes_sd_configs = [{
          role       = "pod"
          namespaces = { names = [var.app_namespace] }
        }]
        relabel_configs = [
          { source_labels = ["__meta_kubernetes_pod_label_app_kubernetes_io_name"], action = "keep", regex = var.app_name },
          { source_labels = ["__meta_kubernetes_pod_annotation_prometheus_io_scrape"], action = "keep", regex = "true" },
          { source_labels = ["__meta_kubernetes_pod_phase"], action = "keep", regex = "Running" },
          # role: pod yields one target per container port; keep the API's named port.
          { source_labels = ["__meta_kubernetes_pod_container_port_name"], action = "keep", regex = "http" },
          { source_labels = ["__meta_kubernetes_pod_annotation_prometheus_io_path"], action = "replace", regex = "(.+)", target_label = "__metrics_path__" },
          {
            source_labels = ["__meta_kubernetes_pod_ip", "__meta_kubernetes_pod_annotation_prometheus_io_port"]
            action        = "replace"
            regex         = "(.+);(\\d+)"
            replacement   = "$1:$2"
            target_label  = "__address__"
          },
          { source_labels = ["__meta_kubernetes_namespace"], target_label = "namespace" },
          { source_labels = ["__meta_kubernetes_pod_name"], target_label = "pod" },
          { source_labels = ["__meta_kubernetes_pod_label_app_kubernetes_io_version"], target_label = "image_tag" },
        ]
      }

      # Object state (ready replicas, restarts, HPA, resource limits).
      kube-state-metrics = {
        job_name       = "kube-state-metrics"
        honor_labels   = true # keep the namespace/pod labels of the objects described
        static_configs = [{ targets = ["${local.ksm_service}.${var.namespace}.svc:8080"] }]
        metric_relabel_configs = [{
          source_labels = ["__name__"]
          action        = "keep"
          regex         = "kube_deployment_(spec_replicas|status_replicas.*)|kube_pod_status_ready|kube_pod_container_status_restarts_total|kube_pod_container_resource_(requests|limits)|kube_horizontalpodautoscaler_(spec|status)_.*"
        }]
      }
    }

    serverFiles = {
      "recording_rules.yml" = yamldecode(templatefile("${path.module}/rules/recording_rules.yml", local.rule_vars))
      "alerting_rules.yml"  = yamldecode(templatefile("${path.module}/rules/alerting_rules.yml", local.rule_vars))
    }
  }

  grafana_values = {
    admin = {
      existingSecret = kubernetes_secret_v1.grafana_admin.metadata[0].name
      userKey        = "admin-user"
      passwordKey    = "admin-password"
    }
    # Restart Grafana when the password changes (it reads it only at start). A hash, not
    # the password, ends up in the Helm values; nonsensitive() keeps the plan diff of the
    # Grafana values readable (a SHA-256 of a 32-char random password reveals nothing).
    podAnnotations = { "checksum/admin-secret" = nonsensitive(sha256(var.grafana_admin_password)) }

    service = { type = "NodePort", nodePort = var.grafana_node_port }
    # No persistent volume: the datasource and dashboard are provisioned from code at
    # every start, so there is nothing to keep (and no PVC to manage).
    persistence   = { enabled = false }
    initChownData = { enabled = false }
    testFramework = { enabled = false }
    resources     = local.resources.grafana
    # No persistence -> every new pod initialises its database first. The startup probe gives
    # it up to 5 min; liveness/readiness only start after it succeeds (same idea as the API).
    startupProbe = {
      httpGet          = { path = "/healthz", port = "grafana" }
      periodSeconds    = 10
      failureThreshold = 30
    }

    "grafana.ini" = {
      analytics        = { check_for_updates = false, check_for_plugin_updates = false, reporting_enabled = false }
      users            = { allow_sign_up = false }
      "auth.anonymous" = { enabled = false }
    }

    datasources = {
      "datasources.yaml" = {
        apiVersion = 1
        datasources = [{
          name      = "Prometheus"
          uid       = "prometheus" # the dashboard JSON refers to this uid
          type      = "prometheus"
          access    = "proxy"
          url       = "http://${local.prometheus_service}.${var.namespace}.svc"
          isDefault = true
          editable  = false
          jsonData  = { timeInterval = var.scrape_interval }
        }]
      }
    }

    dashboardProviders = {
      "dashboardproviders.yaml" = {
        apiVersion = 1
        providers = [{
          name            = "fraud-detection"
          orgId           = 1
          folder          = "Fraud Detection"
          type            = "file"
          disableDeletion = true
          editable        = false # the committed JSON is the source of truth
          options         = { path = "/var/lib/grafana/dashboards/fraud-detection" }
        }]
      }
    }
    dashboards = {
      fraud-detection = {
        fraud-api          = { json = file("${path.module}/dashboards/fraud-api.json") }
        fraud-api-overview = { json = file("${path.module}/dashboards/fraud-api-overview.json") }
      }
    }
  }
}

resource "kubernetes_namespace_v1" "monitoring" {
  metadata {
    name   = var.namespace
    labels = { "app.kubernetes.io/part-of" = "fraud-detection" }
  }
}

# Grafana reads the admin credentials from this Secret (admin.existingSecret), so the
# password never appears in the Helm values or the rendered ConfigMaps.
resource "kubernetes_secret_v1" "grafana_admin" {
  metadata {
    name      = "grafana-admin"
    namespace = kubernetes_namespace_v1.monitoring.metadata[0].name
  }
  data = {
    admin-user     = "admin"
    admin-password = var.grafana_admin_password
  }
}

resource "helm_release" "prometheus" {
  name        = local.prometheus_release
  repository  = "https://prometheus-community.github.io/helm-charts"
  chart       = "prometheus"
  version     = var.prometheus_chart_version
  namespace   = kubernetes_namespace_v1.monitoring.metadata[0].name
  values      = [yamlencode(local.prometheus_values)]
  wait        = true
  timeout     = 600
  max_history = 5
}

resource "helm_release" "grafana" {
  name        = "grafana"
  repository  = "https://grafana-community.github.io/helm-charts"
  chart       = "grafana"
  version     = var.grafana_chart_version
  namespace   = kubernetes_namespace_v1.monitoring.metadata[0].name
  values      = [yamlencode(local.grafana_values)]
  wait        = true
  timeout     = 600
  max_history = 5

  depends_on = [helm_release.prometheus] # datasource target exists first
}
