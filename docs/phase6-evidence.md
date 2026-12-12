# Phase 6 evidence: CI/CD with Jenkins

All output below is copied from the real Jenkins console logs (`/job/fraud-detection/<n>/consoleText`)
and `kubectl` on 2026-12-12. Times are UTC; `[deploy hh:mm:ss]` lines from `scripts/deploy.sh` are local time (UTC+5).

| Item | Value |
|---|---|
| Jenkins | 2.580.2, native systemd service at http://localhost:8080, runs as user `reeba`, heap `-Xmx1g` |
| Job | `fraud-detection`, Pipeline from SCM, created from [ci/jenkins/fraud-detection.xml](../ci/jenkins/fraud-detection.xml) by [scripts/jenkins_job.sh](../scripts/jenkins_job.sh) |
| Source | https://github.com/areeba428/fraud-detection.git, branch `main`, [Jenkinsfile](../Jenkinsfile) |
| Trigger | `pollSCM('H/2 * * * *')`: Jenkins asks GitHub for new commits every 2 minutes |
| Cluster | Minikube profile `fraud-detection`, namespace `fraud-detection`, NodePort 30080 |

## Builds

| # | Started (UTC) | Trigger | Commit | Result | Duration | Deployed |
|---|---|---|---|---|---|---|
| 1 | 05:52:17 | manual (`jenkins_job.sh --build`) | `428986e` Phase 6: Jenkins CI/CD pipeline | FAILURE in Deploy (see below) | 5.3 min | nothing (`v1-31ac4d3` kept serving) |
| 2 | 05:59:01 | **SCM change** | `12c97b6` Jenkinsfile: pass WSL_DISTRO_NAME ... | SUCCESS | 8.4 min | `v1-12c97b6` |
| 3 | 06:11:02 | **SCM change** | `e668e9e` API: add X-Model-Version response header | SUCCESS | 3.7 min | `v1-e668e9e` |
| 4 | 06:16:34 | **SCM change** | `ce0dbe7` DEMO (intentionally broken): hour uses step % 23 | FAILURE in Unit tests | 0.5 min | nothing (`v1-e668e9e` kept serving) |
| 5 | 06:18:19 | **SCM change** | `2ab81cb` Revert the broken commit | SUCCESS | 3.6 min | `v1-2ab81cb` |

Build 2 took longer than 3 and 5 because its Verify stage scored the full test set while a
fresh rollout was still warming up; build 1 created the cached venv (about 4.5 min, once).

### Build 1: a real CI bug, found and fixed

Stages 1 to 7 passed. Deploy stopped before changing anything:

```
[deploy 10:57:26] ERROR: minikube profile 'fraud-detection' is not running (minikube start -p fraud-detection)
...
Currently serving: fraud-api:v1-31ac4d3 (3/3 ready)
```

Cause: on WSL2 minikube reads `WSL_DISTRO_NAME` to decide how to reach the API server
(Docker's `127.0.0.1` port-forward, which `~/.kube/config` uses). systemd services do not
inherit that variable, so under Jenkins `minikube status` reported `kubeconfig: Misconfigured`
(exit 4). Reproduced with Jenkins' exact environment, fixed by setting the variable in the
Jenkinsfile (commit `12c97b6`). `minikube update-context` was deliberately **not** used: it would
rewrite the kubeconfig to the container IP and break kubectl in the terminal.

## Demo 1: a small real change goes to production by itself

Change: every API response carries `X-Model-Version` (`app/main.py`), asserted in the
real-row `/predict` tests. Pushed at **06:08:38**; nobody touched Jenkins.

```
Started by an SCM change
[2026-12-12T06:11:06.308Z] Commit message: "API: add X-Model-Version response header"
```

Stage start times (build 3), all green:

```
06:11:05 Checkout
06:11:07 Install deps          (cached venv reused)
06:11:08 Static checks         ruff: All checks passed!  terraform: Success! The configuration is valid.
06:11:11 Export model          models:/fraud-detector@champion -> model_artifacts/
06:11:13 Unit tests            23 passed
06:11:26 Build image           fraud-api:v1-e668e9e
06:11:39 Container smoke test  20,000 stratified rows, CHECK PASSED: PR-AUC 1.0000 >= 0.95
06:11:58 Deploy
06:13:19 Verify
06:14:40 Post actions          SUCCESS
```

Deploy: Terraform changes only the image (and its version label), an in-place update that
Kubernetes turns into a rolling update (maxUnavailable 0, maxSurge 1):

```
[2026-12-12T06:11:58.204Z] Serving before deploy: fraud-api:v1-12c97b6
~ "app.kubernetes.io/version"   = "v1-12c97b6" -> "v1-e668e9e"
~ image                      = "fraud-api:v1-12c97b6" -> "fraud-api:v1-e668e9e"
Apply complete! Resources: 0 added, 1 changed, 0 destroyed.
```

One client sent real `test.csv` transactions during the whole rollout (new connection per
request, so traffic follows the Service endpoints as pods change), with `--fail-on-error`:

```
== load during rollout ==
concurrency=1 keepalive=False duration=87.0s requests=2,181 errors=0 throughput=25.1 req/s
latency ms: p50=34.0 p95=75.0 p99=105.4 max=203.1

deployment.apps/fraud-api   3/3     3            3           18h   fraud-api    fraud-api:v1-e668e9e
replicaset.apps/fraud-api-674f97fcf8   3         3         3       47s   fraud-api    fraud-api:v1-e668e9e
replicaset.apps/fraud-api-7768f8cc8b   0         0         0       11m   fraud-api    fraud-api:v1-12c97b6
pod/fraud-api-674f97fcf8-chfvl   1/1     Running       0          34s
pod/fraud-api-674f97fcf8-m99q8   1/1     Running       0          19s
pod/fraud-api-674f97fcf8-q45nc   1/1     Running       0          47s
pod/fraud-api-7768f8cc8b-88d99   1/1     Terminating   0          11m
```

**0 failed out of 2,181 requests.** Verify then ran `scripts/k8s_verify.sh --quick` and the
gate, the full test set through the Service compared with the reference in `CLAUDE.md`:

```
Scored 554,082 transactions via /predict/batch in 31.3s (17,701 tx/s)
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
CHECK PASSED: 6 metrics identical to the reference in CLAUDE.md
SUCCESS: fraud-api:v1-e668e9e is deployed to Minikube profile fraud-detection and reproduces the reference metrics.
```

The new code is live:

```
$ curl -si -X POST http://192.168.58.2:30080/predict -H 'Content-Type: application/json' \
    -d '{"step":1,"type":"TRANSFER","amount":181.0,"oldbalanceOrg":181.0,"newbalanceOrig":0.0,"oldbalanceDest":0.0,"newbalanceDest":0.0}'
HTTP/1.1 200 OK
x-model-version: 1
{"prediction":"Fraudulent","fraud_probability":0.999999729114747,"model_version":"1","latency_ms":21.644}
```

## Demo 2: a broken commit is stopped before deploy

Change (commit `ce0dbe7`): in `fraud_detection/features.py`, `hour = step % 24` became
`step % 23`, a plausible bug that would silently skew every prediction. Pushed at **06:15:35**.
While build 4 ran, a client sent real transactions to the live Service.

```
Started by an SCM change
[2026-12-12T06:16:36.058Z] Commit message: "DEMO (intentionally broken): hour feature uses step % 23"
[2026-12-12T06:17:01.782Z] tests/test_features.py::test_values_are_computed_correctly FAILED        [ 82%]
[2026-12-12T06:17:01.782Z] FAILED tests/test_features.py::test_values_are_computed_correctly - assert np.float32(18.0) == (409 % 24)
[2026-12-12T06:17:01.782Z] =================== 1 failed, 22 passed, 1 warning in 14.98s ===================
Stage "Build image" skipped due to earlier failure(s)
Stage "Container smoke test" skipped due to earlier failure(s)
Stage "Deploy" skipped due to earlier failure(s)
Stage "Verify" skipped due to earlier failure(s)
[2026-12-12T06:17:03.483Z] Currently serving: fraud-api:v1-e668e9e (3/3 ready)
[2026-12-12T06:17:05.310Z] FAILED in stage 'Unit tests', BEFORE Deploy: nothing was deployed; the version already in the cluster is still serving.
Finished: FAILURE
```

The test failed with a real transaction from `test.csv` (step 409 should be hour 1; the bug gave 18).
Live traffic during the failed build, and the cluster afterwards:

```
concurrency=1 keepalive=False duration=104.8s requests=3,478 errors=0 throughput=33.2 req/s
serving after: fraud-api:v1-e668e9e 3/3
leftover smoke-test containers (docker ps -a --filter name=fraud-ci): 0
```

The JUnit report (`reports/junit.xml`) is archived with the failed build, so the failing test
shows in Jenkins' Test Result view.

### Revert: green again

`git revert` (commit `2ab81cb`), pushed at 06:17:27:

```
Started by an SCM change
[2026-12-12T06:18:22.560Z] Commit message: "Revert "DEMO (intentionally broken): hour feature uses step % 23""
[2026-12-12T06:18:38.564Z] ======================== 23 passed, 1 warning in 10.87s ========================
[2026-12-12T06:19:10.432Z] CHECK PASSED: PR-AUC 1.0000 >= 0.95
[2026-12-12T06:20:27.277Z] Apply complete! Resources: 0 added, 1 changed, 0 destroyed.
[2026-12-12T06:20:32.726Z] concurrency=1 keepalive=False duration=84.9s requests=2,423 errors=0 throughput=28.5 req/s
[2026-12-12T06:21:17.655Z] ALL CHECKS PASSED
[2026-12-12T06:21:53.589Z] CHECK PASSED: 6 metrics identical to the reference in CLAUDE.md
[2026-12-12T06:21:54.392Z] SUCCESS: fraud-api:v1-2ab81cb is deployed to Minikube profile fraud-detection and reproduces the reference metrics.
Finished: SUCCESS
```

## Archived per build

`reports/commit.txt`, `reports/junit.xml`, `reports/build.log`, `reports/smoke-evaluation.txt`,
`reports/rollout-load.txt`, `reports/after-deploy.txt`, `reports/k8s-verify.md`,
`reports/evaluation.txt`, `model_artifacts/model_info.json` (a failed build archives what it
produced before failing: build 4 has the commit, the JUnit report and the model info).

## Known limitations

- Polling, not a webhook: up to about 2 minutes from push to build. A GitHub webhook would need
  Jenkins reachable from the internet (a tunnel), which a laptop setup should not expose.
- No image registry yet: images go into Minikube with `minikube image load`. Old `fraud-api:*`
  images stay in the local Docker cache and in the node; prune them occasionally
  (`docker image prune`, `minikube -p fraud-detection image rm <old tag>`).
- Every commit to `main` (even docs-only) produces a new tag and a rollout. That keeps
  "commit = deployed artifact" simple; a path filter could skip docs-only commits.
