// CI/CD for the fraud-detection API (Phase 6).
//
// Runs on the native Jenkins on this laptop (systemd service, running as the project
// user so it can use Docker, Minikube profile "fraud-detection", kubectl and MLflow).
// Job definition: ci/jenkins/fraud-detection.xml, created by scripts/jenkins_job.sh.
//
// Order matters: everything that can fail cheaply (lint, tests, a real container) runs
// BEFORE the Deploy stage, so a broken commit never reaches the cluster; the version
// already running keeps serving.

// Every shell step runs in bash with strict mode (Jenkins' default /bin/sh is dash,
// which has no pipefail: "cmd | tee" would hide a failing cmd).
def bash(String script) {
    sh(script: "#!/usr/bin/env bash\nset -euo pipefail\n${script}")
}

// Remembered so the failure message can name the stage and say whether we deployed.
def mark(String stageName) {
    env.CURRENT_STAGE = stageName
}

pipeline {
    agent any

    triggers {
        // Poll GitHub every 2 minutes (no inbound webhook: Jenkins is not reachable from
        // the internet). "H" spreads the poll over the minute to avoid load spikes.
        pollSCM('H/2 * * * *')
    }

    options {
        skipDefaultCheckout()          // done explicitly in the Checkout stage
        disableConcurrentBuilds()      // one deploy at a time to the single cluster
        timestamps()
        timeout(time: 60, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20', artifactNumToKeepStr: '10'))
    }

    environment {
        MINIKUBE_PROFILE       = 'fraud-detection'   // never the default "minikube" profile
        // minikube detects WSL2 from this variable and then reaches the API server through
        // Docker's 127.0.0.1 port-forward (what ~/.kube/config holds). systemd services do
        // not inherit it, so without it `minikube status` reports "kubeconfig: Misconfigured".
        WSL_DISTRO_NAME        = "${env.WSL_DISTRO_NAME ?: 'Ubuntu-24.04'}"
        KUBE_CONTEXT           = 'fraud-detection'
        K8S_NAMESPACE          = 'fraud-detection'
        NODE_PORT              = '30080'
        MLFLOW_TRACKING_URI    = 'http://127.0.0.1:5000'
        MLFLOW_DISABLE_AGENT_HINT = '1'
        // Data is never in Git: tests and evaluation read the real split from the
        // project's data directory (override with a FRAUD_DATA_DIR node/global env var).
        DATA_DIR               = "${env.FRAUD_DATA_DIR ?: '/home/reeba/fraud-detection/data'}"
        // Same Terraform state as a manual scripts/deploy.sh run from the terminal.
        TF_STATE_PATH          = "${env.HOME}/.local/state/fraud-detection/terraform.tfstate"
        TF_PLUGIN_CACHE_DIR    = "${env.JENKINS_HOME}/caches/terraform-plugins"
        TF_IN_AUTOMATION       = '1'
        PYTHONDONTWRITEBYTECODE = '1'
        PIP_DISABLE_PIP_VERSION_CHECK = '1'
        SMOKE_CONTAINER        = "fraud-ci-${env.BUILD_NUMBER}"
    }

    stages {
        stage('Checkout') {
            steps {
                script { mark('Checkout') }
                checkout scm
                bash '''
                    rm -rf reports && mkdir -p reports
                    git log -1 --format='Commit %h by %an: %s' | tee reports/commit.txt
                '''
            }
        }

        stage('Install deps') {
            steps {
                script { mark('Install deps') }
                // Cached venv keyed by the hash of requirements.txt: unchanged requirements
                // reuse the venv (seconds); a changed file builds a new one (minutes).
                // The .complete marker means a half-built venv (killed build) is rebuilt.
                bash '''
                    KEY="$(sha256sum requirements.txt | cut -c1-16)"
                    VENV="$JENKINS_HOME/caches/fraud-detection/venv-$KEY"
                    if [[ ! -f "$VENV/.complete" ]]; then
                      echo "No cached venv for requirements hash $KEY: building $VENV"
                      rm -rf "$VENV"
                      python3 -m venv "$VENV"
                      "$VENV/bin/pip" install --quiet --no-input -r requirements.txt
                      touch "$VENV/.complete"
                    else
                      echo "Reusing cached venv $VENV"
                    fi
                    echo "$VENV" > .ci-venv-path
                    "$VENV/bin/python" --version
                    mkdir -p "$TF_PLUGIN_CACHE_DIR"
                '''
                script {
                    env.VENV = readFile('.ci-venv-path').trim()
                    env.PYTHON = "${env.VENV}/bin/python"   // used by k8s_verify.sh too
                }
            }
        }

        stage('Static checks') {
            steps {
                script { mark('Static checks') }
                bash '''
                    echo "== ruff (lint) =="
                    "$VENV/bin/ruff" check .
                    echo "== bash -n (shell syntax) =="
                    for f in scripts/*.sh; do bash -n "$f"; done && echo "scripts/*.sh OK"
                    echo "== terraform fmt -check =="
                    terraform -chdir=infra/terraform fmt -check -recursive -diff
                    echo "== terraform validate =="
                    terraform -chdir=infra/terraform init -backend=false -input=false -no-color >/dev/null
                    terraform -chdir=infra/terraform validate -no-color
                '''
            }
        }

        stage('Export model') {   // + the UI's test-set sample
            steps {
                script { mark('Export model') }
                // The image ships exactly the model registered as models:/fraud-detector@champion.
                bash '''
                    curl -fsS -m 5 "$MLFLOW_TRACKING_URI/health" >/dev/null \
                      || { echo "MLflow is not reachable at $MLFLOW_TRACKING_URI (start it first)"; exit 1; }
                    "$PYTHON" scripts/export_model.py
                    # The web UI's sample of the real held-out test set (generated, never in Git).
                    "$PYTHON" scripts/make_ui_sample.py
                    "$PYTHON" -c 'import json; d = json.load(open("model_artifacts/model_info.json")); print("Exported", d["name"], "v" + str(d["version"]), "run", d.get("run_id", "?"))'
                '''
            }
        }

        stage('Unit tests') {
            steps {
                script { mark('Unit tests') }
                // Real model + real test rows; no mocks.
                bash '''
                    test -f "$DATA_DIR/test.csv" || { echo "Missing $DATA_DIR/test.csv (data is not in Git)"; exit 1; }
                    "$PYTHON" -m pytest -v --junitxml=reports/junit.xml
                '''
            }
        }

        stage('Build image') {
            steps {
                script { mark('Build image') }
                bash '''
                    scripts/build_image.sh 2>&1 | tee reports/build.log
                    TAG_REF="$(tail -1 reports/build.log)"
                    case "$TAG_REF" in
                      *-dirty) echo "Refusing to ship a -dirty image ($TAG_REF): the workspace differs from the commit"; exit 1 ;;
                      fraud-api:v*) ;;
                      *) echo "Could not read the image tag from build output (got '$TAG_REF')"; exit 1 ;;
                    esac
                    echo "$TAG_REF" > .ci-image
                '''
                script {
                    env.IMAGE = readFile('.ci-image').trim()
                    env.IMAGE_TAG = env.IMAGE.split(':')[1]
                    currentBuild.description = env.IMAGE_TAG
                }
            }
        }

        stage('Container smoke test') {
            steps {
                script { mark('Container smoke test') }
                // Run the image exactly as built (random localhost port, the same memory/CPU
                // limits as the pod), wait for /ready, then score a stratified sample.
                bash '''
                    docker run -d --name "$SMOKE_CONTAINER" -p 127.0.0.1::8000 \
                      --memory 512m --cpus 1 "$IMAGE" >/dev/null
                    PORT="$(docker port "$SMOKE_CONTAINER" 8000/tcp | head -1 | awk -F: '{print $NF}')"
                    URL="http://127.0.0.1:$PORT"
                    echo "Smoke container $SMOKE_CONTAINER at $URL"
                    for i in $(seq 1 60); do
                      curl -fsS -m 2 "$URL/ready" >/dev/null 2>&1 && break
                      [[ "$(docker inspect -f '{{.State.Running}}' "$SMOKE_CONTAINER")" == true ]] \
                        || { docker logs "$SMOKE_CONTAINER"; echo "container exited"; exit 1; }
                      [[ $i == 60 ]] && { docker logs "$SMOKE_CONTAINER"; echo "not ready after 60 s"; exit 1; }
                      sleep 1
                    done
                    curl -fsS "$URL/model"; echo
                    "$PYTHON" scripts/evaluate_api.py --url "$URL" --limit 20000 \
                      --min-pr-auc 0.95 --latency-requests 50 | tee reports/smoke-evaluation.txt
                '''
            }
            post {
                always { bash 'docker rm -f "$SMOKE_CONTAINER" >/dev/null 2>&1 || true' }
            }
        }

        stage('Deploy') {
            steps {
                script { mark('Deploy'); env.DEPLOY_STARTED = 'true' }
                // terraform apply through scripts/deploy.sh. If the API is already serving,
                // one client sends real transactions during the whole rollout (a new
                // connection per request, so traffic follows the Service endpoints) and the
                // stage fails if a single request fails.
                bash '''
                    URL="http://$(minikube -p "$MINIKUBE_PROFILE" ip):$NODE_PORT"
                    LOAD_PID=""
                    rm -f reports/stop-load
                    if curl -fsS -m 3 "$URL/ready" >/dev/null 2>&1; then
                      echo "Serving before deploy: $(kubectl --context "$KUBE_CONTEXT" -n "$K8S_NAMESPACE" get deploy fraud-api -o jsonpath='{.spec.template.spec.containers[0].image}')"
                      "$PYTHON" scripts/load_test.py --url "$URL" -c 1 -d 900 --no-keepalive \
                        --fail-on-error --stop-file reports/stop-load > reports/rollout-load.txt 2>&1 &
                      LOAD_PID=$!
                      sleep 3
                    else
                      echo "API not reachable before deploy (first install?): no rollout load test"
                    fi
                    set +e
                    scripts/deploy.sh "$IMAGE_TAG"
                    DEPLOY_RC=$?
                    set -e
                    if [[ -n "$LOAD_PID" ]]; then
                      sleep 5                      # a few more requests against the new pods
                      touch reports/stop-load
                      set +e; wait "$LOAD_PID"; LOAD_RC=$?; set -e
                      echo "== load during rollout =="; cat reports/rollout-load.txt
                    else
                      LOAD_RC=0
                    fi
                    (( DEPLOY_RC == 0 )) || { echo "scripts/deploy.sh failed (exit $DEPLOY_RC)"; exit 1; }
                    (( LOAD_RC == 0 )) || { echo "Requests FAILED during the rollout"; exit 1; }
                    kubectl --context "$KUBE_CONTEXT" -n "$K8S_NAMESPACE" get deploy,rs,pods -o wide | tee reports/after-deploy.txt
                '''
            }
        }

        stage('Verify') {
            steps {
                script { mark('Verify') }
                bash '''
                    URL="http://$(minikube -p "$MINIKUBE_PROFILE" ip):$NODE_PORT"
                    RUNNING="$(kubectl --context "$KUBE_CONTEXT" -n "$K8S_NAMESPACE" get deploy fraud-api -o jsonpath='{.spec.template.spec.containers[0].image}')"
                    echo "Deployment image: $RUNNING"
                    [[ "$RUNNING" == "$IMAGE" ]] || { echo "Expected $IMAGE in the Deployment"; exit 1; }

                    REPORT_TITLE="Jenkins build #$BUILD_NUMBER: cluster verification ($IMAGE_TAG)" \
                      scripts/k8s_verify.sh --quick --report reports/k8s-verify.md

                    # The gate: the full test set through the Service must reproduce the
                    # reference metrics in CLAUDE.md exactly, or the build fails.
                    "$PYTHON" scripts/evaluate_api.py --url "$URL" \
                      --check-against model_artifacts/model_info.json \
                      --reference CLAUDE.md | tee reports/evaluation.txt
                '''
            }
        }
    }

    post {
        always {
            bash '''
                touch reports/stop-load 2>/dev/null || true          # stop a leftover load client
                docker rm -f "$SMOKE_CONTAINER" >/dev/null 2>&1 || true
            '''
            junit(testResults: 'reports/junit.xml', allowEmptyResults: true)
            archiveArtifacts(artifacts: 'reports/**, model_artifacts/model_info.json, app/static/sample_transactions.json',
                             excludes: 'reports/stop-load',
                             allowEmptyArchive: true, fingerprint: true)
        }
        success {
            echo "SUCCESS: ${env.IMAGE} is deployed to Minikube profile ${env.MINIKUBE_PROFILE} and reproduces the reference metrics."
        }
        failure {
            script {
                def where = env.CURRENT_STAGE ?: 'unknown'
                if (env.DEPLOY_STARTED == 'true') {
                    echo "FAILED in stage '${where}' (after the deploy started). Inspect: kubectl --context fraud-detection -n fraud-detection rollout history deploy/fraud-api"
                } else {
                    echo "FAILED in stage '${where}', BEFORE Deploy: nothing was deployed; the version already in the cluster is still serving."
                }
            }
            bash '''
                kubectl --context "$KUBE_CONTEXT" -n "$K8S_NAMESPACE" get deploy fraud-api \
                  -o jsonpath='Currently serving: {.spec.template.spec.containers[0].image} ({.status.readyReplicas}/{.spec.replicas} ready){"\\n"}' 2>/dev/null \
                  || echo "(could not query the cluster)"
            '''
        }
    }
}
