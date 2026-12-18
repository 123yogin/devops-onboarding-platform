// app-<name>: validate -> SonarQube (quality gate) -> Kaniko build (runs the app tests) + push to Nexus -> Trivy scan
// -> deploy to dp-apps -> smoke test. Runs on a throw-away pod in dp-apps, not on the Jenkins controller.
def APP = env.JOB_NAME.replaceFirst(/^app-/, '')
def REG_PUSH = '172.18.0.1:8082'     // Nexus as seen from pods (devops-net gateway, VM-local)
def REG_PULL = '127.0.0.1:8082'      // the same Nexus as the node (containerd) sees it
def SONAR_URL = 'http://172.18.0.1:9000'
def SCANNER = '8.5.0.16571'

pipeline {
  agent {
    kubernetes {
      cloud 'k3s'
      defaultContainer 'jnlp'
      yaml '''
apiVersion: v1
kind: Pod
spec:
  serviceAccountName: jenkins-deployer
  securityContext: { seccompProfile: { type: RuntimeDefault } }
  containers:
    - name: jnlp
      image: jenkins/inbound-agent:latest-jdk21
      resources: { requests: { cpu: 100m, memory: 256Mi }, limits: { cpu: "1", memory: 768Mi } }
    - name: py
      image: python:3.12-alpine
      command: [sleep]
      args: [infinity]
      resources: { requests: { cpu: 20m, memory: 64Mi }, limits: { cpu: 500m, memory: 256Mi } }
    - name: kaniko
      image: ghcr.io/osscontainertools/kaniko:v1.29.3-debug
      command: [/busybox/sleep]
      args: [infinity]
      resources: { requests: { cpu: 100m, memory: 256Mi }, limits: { cpu: "1", memory: 1Gi } }
      volumeMounts: [{ name: push-config, mountPath: /kaniko/.docker }]
    - name: trivy
      image: aquasec/trivy:0.77.0
      command: [sleep]
      args: [infinity]
      env: [{ name: TRIVY_CACHE_DIR, value: /tmp/trivy }]
      # whole pod stays under the dp-apps quota (4 CPU / 4Gi limits) next to a running app and its surge pod
      resources: { requests: { cpu: 100m, memory: 128Mi }, limits: { cpu: 500m, memory: 1Gi } }
      volumeMounts: [{ name: push-config, mountPath: /root/.docker }]
    - name: kubectl
      image: alpine/k8s:1.37.3
      command: [sleep]
      args: [infinity]
      resources: { requests: { cpu: 20m, memory: 64Mi }, limits: { cpu: 500m, memory: 256Mi } }
  volumes:
    - name: push-config
      secret: { secretName: nexus-push, items: [{ key: .dockerconfigjson, path: config.json }] }
'''
    }
  }
  options { timestamps(); disableConcurrentBuilds(); timeout(time: 30, unit: 'MINUTES'); buildDiscarder(logRotator(numToKeepStr: '20')) }
  stages {
    stage('Validate') {
      steps {
        container('py') {
          sh """
            pip install --quiet --disable-pip-version-check --root-user-action=ignore pyyaml
            python3 onboard/validate_app.py apps/${APP}/app.yaml --users access/users.yaml
          """
        }
        script { env.TAG = "${env.GIT_COMMIT.take(8)}-${env.BUILD_NUMBER}" }
        echo "app=${APP} tag=${env.TAG}"
      }
    }
    stage('Code quality') {
      steps {
        withCredentials([string(credentialsId: 'sonar-token', variable: 'SONAR_TOKEN')]) {
          sh """
            set -e
            if [ ! -x .scanner/bin/sonar-scanner ]; then
              base=https://binaries.sonarsource.com/Distribution/sonar-scanner-cli
              curl -fsSLo scanner.zip \$base/sonar-scanner-cli-${SCANNER}.zip
              echo "\$(curl -fsSL \$base/sonar-scanner-cli-${SCANNER}.zip.sha256)  scanner.zip" | sha256sum -c -
              rm -rf .scanner && mkdir .scanner && cd .scanner && jar xf ../scanner.zip && mv sonar-scanner-*/* . && chmod +x bin/* && cd .. && rm scanner.zip
            fi
            .scanner/bin/sonar-scanner \\
              -Dsonar.host.url=${SONAR_URL} -Dsonar.token=\$SONAR_TOKEN \\
              -Dsonar.projectKey=app-${APP} -Dsonar.projectName=${APP} -Dsonar.projectVersion=${env.TAG} \\
              -Dsonar.sources=apps/${APP} -Dsonar.exclusions='**/*_test.go' \\
              -Dsonar.tests=apps/${APP} -Dsonar.test.inclusions='**/*_test.go' \\
              -Dsonar.qualitygate.wait=true -Dsonar.qualitygate.timeout=300
          """
        }
      }
    }
    stage('Build + push image') {
      steps {
        container('kaniko') {
          sh """
            /kaniko/executor --context dir://\$WORKSPACE/apps/${APP} --dockerfile Dockerfile \\
              --destination ${REG_PUSH}/apps/${APP}:${env.TAG} --insecure --cache=false \\
              --label org.opencontainers.image.revision=${env.GIT_COMMIT}
          """
        }
      }
    }
    stage('Image scan') {
      // Trivy scans the pushed image. CRITICAL vulnerabilities with a fix available stop the deploy;
      // HIGH ones are listed in the log. A failed image stays in Nexus but is never deployed.
      steps {
        container('trivy') {
          sh """
            trivy image --insecure --no-progress --ignore-unfixed --scanners vuln \
              --severity HIGH,CRITICAL --exit-code 0 ${REG_PUSH}/apps/${APP}:${env.TAG}
            trivy image --insecure --no-progress --ignore-unfixed --scanners vuln --skip-db-update \
              --severity CRITICAL --exit-code 1 ${REG_PUSH}/apps/${APP}:${env.TAG}
          """
        }
      }
    }
    stage('Deploy') {
      steps {
        container('py') {
          sh "python3 onboard/render.py apps/${APP}/app.yaml --image ${REG_PULL}/apps/${APP}:${env.TAG} > rendered.yaml"
        }
        container('kubectl') {
          script { env.DEPLOY_STARTED = 'true' }   // from here on, a failure means: roll back
          sh """
            kubectl apply -f rendered.yaml
            kubectl annotate deployment/${APP} kubernetes.io/change-cause="${env.TAG} by ${env.BUILD_TAG}" --overwrite
            kubectl rollout status deployment/${APP} --timeout=180s
          """
        }
      }
    }
    stage('Smoke test') {
      steps {
        container('kubectl') {
          sh """
            port=\$(kubectl get svc ${APP} -o jsonpath='{.spec.ports[0].port}')
            path=\$(grep '^health_path:' apps/${APP}/app.yaml | awk '{print \$2}')
            for i in 1 2 3 4 5; do curl -fsS -m 5 http://${APP}:\$port\$path && exit 0; sleep 3; done
            echo "smoke test failed"; exit 1
          """
        }
      }
    }
  }
  post {
    failure {
      script {
        // Only undo a rollout this build started. A failure before Deploy (tests, quality gate, build)
        // leaves the live version untouched, so undoing would wrongly go back to an older release.
        if (env.DEPLOY_STARTED != 'true') {
          echo "failed before deploy: live version of ${APP} not touched"
          return
        }
        container('kubectl') {
          sh """
            revs=\$(kubectl rollout history deployment/${APP} 2>/dev/null | grep -cE '^[0-9]+ ' || true)
            if [ "\$revs" -ge 2 ]; then
              echo "rolling back ${APP}"
              kubectl rollout undo deployment/${APP}
              kubectl rollout status deployment/${APP} --timeout=120s
              kubectl annotate deployment/${APP} kubernetes.io/change-cause="rollback after ${env.BUILD_TAG}" --overwrite
            else
              echo "first deploy of ${APP} failed: nothing to roll back to"
            fi
          """
        }
      }
    }
  }
}
