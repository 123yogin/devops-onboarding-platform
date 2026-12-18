// portal-app: started by the deploy portal with parameters. Same gates as app-<name>, but the source is any
// public Git repo. Only touches apps it created (label managed-by=devops-portal).
def REG_PUSH = '172.18.0.1:8082'
def REG_PULL = '127.0.0.1:8082'
def SONAR_URL = 'http://172.18.0.1:9000'
def SCANNER = '8.5.0.16571'
def SEL = 'app.kubernetes.io/managed-by=devops-portal'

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
  options { timestamps(); disableConcurrentBuilds(); timeout(time: 30, unit: 'MINUTES'); buildDiscarder(logRotator(numToKeepStr: '50')) }
  stages {
    stage('Validate') {
      steps {
        script {
          // Parameters reach the shell only as environment variables, and only after these checks.
          def must = { name, value, re -> if (!(value ==~ re)) error("parameter ${name} is not valid") }
          must('ACTION', params.ACTION, /deploy|rollback|remove/)
          must('APP', params.APP, /[a-z][a-z0-9-]{1,28}[a-z0-9]/)
          if (params.ACTION == 'deploy') {
            must('REPO', params.REPO, /https:\/\/(github\.com|gitlab\.com|bitbucket\.org)\/[A-Za-z0-9._\/-]+/)
            must('BRANCH', params.BRANCH, /[A-Za-z0-9._\/-]{1,80}/)
            must('SUBDIR', params.SUBDIR, /[A-Za-z0-9._\/-]{1,120}/)
            if (params.SUBDIR.contains('..') || params.SUBDIR.startsWith('/')) error('parameter SUBDIR is not valid')
            must('PORT', params.PORT, /[0-9]{4,5}/)
            must('HEALTH', params.HEALTH, /\/[A-Za-z0-9._\/-]{0,80}/)
            must('REPLICAS', params.REPLICAS, /[1-3]/)
            must('OWNER', params.OWNER, /[a-z][a-z0-9-]{1,30}/)
            must('TEAM', params.TEAM, /[a-z][a-z0-9-]{1,30}/)
          }
          if (params.ACTION == 'rollback') must('REVISION', params.REVISION, /[0-9]{1,6}/)
          currentBuild.displayName = "#${env.BUILD_NUMBER} ${params.ACTION} ${params.APP}"
        }
        container('kubectl') {
          sh '''
            # never touch an app that the pull-request flow (or anyone else) owns
            owner=$(kubectl get deployment "$APP" -o jsonpath='{.metadata.labels.app\\.kubernetes\\.io/managed-by}' 2>/dev/null || true)
            if [ -n "$owner" ] && [ "$owner" != "devops-portal" ]; then echo "app $APP is managed by $owner, not by the portal"; exit 1; fi
            if [ "$ACTION" != "deploy" ] && [ -z "$owner" ]; then echo "app $APP does not exist"; exit 1; fi
          '''
        }
      }
    }
    stage('App file') {
      when { expression { params.ACTION == 'deploy' } }
      steps {
        container('py') {
          sh '''
            pip install --quiet --disable-pip-version-check --root-user-action=ignore pyyaml
            mkdir -p "gen/$APP"
            python3 onboard/portal_appfile.py > "gen/$APP/app.yaml"
            python3 onboard/validate_app.py "gen/$APP/app.yaml" --users access/users.yaml
          '''
        }
      }
    }
    stage('Fetch source') {
      when { expression { params.ACTION == 'deploy' } }
      steps {
        sh '''
          rm -rf src
          GIT_TERMINAL_PROMPT=0 git clone --quiet --depth 1 --branch "$BRANCH" -- "$REPO" src
          [ -f "src/$SUBDIR/Dockerfile" ] || { echo "no Dockerfile in $SUBDIR"; exit 1; }
        '''
        script {
          env.SRC_COMMIT = sh(script: 'git -C src rev-parse HEAD', returnStdout: true).trim()
          env.TAG = "${env.SRC_COMMIT.take(8)}-p${env.BUILD_NUMBER}"
        }
        echo "app=${params.APP} tag=${env.TAG}"
      }
    }
    stage('Code quality') {
      when { expression { params.ACTION == 'deploy' } }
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
              -Dsonar.projectKey="portal-\$APP" -Dsonar.projectName="\$APP (portal)" -Dsonar.projectVersion="\$TAG" \\
              -Dsonar.projectBaseDir="src/\$SUBDIR" -Dsonar.sources=. -Dsonar.scm.disabled=true \\
              -Dsonar.qualitygate.wait=true -Dsonar.qualitygate.timeout=300
          """
        }
      }
    }
    stage('Build + push image') {
      when { expression { params.ACTION == 'deploy' } }
      steps {
        container('kaniko') {
          sh """
            /kaniko/executor --context "dir://\$WORKSPACE/src/\$SUBDIR" --dockerfile Dockerfile \\
              --destination "${REG_PUSH}/apps/\$APP:\$TAG" --insecure --cache=false \\
              --label "org.opencontainers.image.revision=\$SRC_COMMIT"
          """
        }
      }
    }
    stage('Image scan') {
      when { expression { params.ACTION == 'deploy' } }
      steps {
        container('trivy') {
          sh """
            trivy image --insecure --no-progress --ignore-unfixed --scanners vuln \\
              --severity HIGH,CRITICAL --exit-code 0 "${REG_PUSH}/apps/\$APP:\$TAG"
            trivy image --insecure --no-progress --ignore-unfixed --scanners vuln --skip-db-update \\
              --severity CRITICAL --exit-code 1 "${REG_PUSH}/apps/\$APP:\$TAG"
          """
        }
      }
    }
    stage('Deploy') {
      when { expression { params.ACTION == 'deploy' } }
      steps {
        container('py') {
          sh """
            python3 onboard/render.py "gen/\$APP/app.yaml" --image "${REG_PULL}/apps/\$APP:\$TAG" \\
              --managed-by devops-portal --source "\$REPO|\$BRANCH|\$SUBDIR" > rendered.yaml
          """
        }
        container('kubectl') {
          script { env.DEPLOY_STARTED = 'true' }
          sh '''
            kubectl apply -f rendered.yaml
            kubectl annotate "deployment/$APP" kubernetes.io/change-cause="$TAG by $BUILD_TAG" --overwrite
            kubectl rollout status "deployment/$APP" --timeout=180s
          '''
        }
      }
    }
    stage('Smoke test') {
      when { expression { params.ACTION == 'deploy' } }
      steps {
        container('kubectl') {
          sh '''
            for i in 1 2 3 4 5; do curl -fsS -m 5 "http://$APP:$PORT$HEALTH" && exit 0; sleep 3; done
            echo "smoke test failed"; exit 1
          '''
        }
      }
    }
    stage('Roll back') {
      when { expression { params.ACTION == 'rollback' } }
      steps {
        container('kubectl') {
          sh '''
            kubectl rollout undo "deployment/$APP" --to-revision="$REVISION"
            kubectl rollout status "deployment/$APP" --timeout=120s
            kubectl annotate "deployment/$APP" kubernetes.io/change-cause="rollback to revision $REVISION by $BUILD_TAG" --overwrite
          '''
        }
      }
    }
    stage('Remove') {
      when { expression { params.ACTION == 'remove' } }
      steps {
        container('kubectl') {
          sh "kubectl delete deploy,svc,servicemonitor -l '${SEL},app='\"\$APP\" --ignore-not-found"
        }
      }
    }
  }
  post {
    failure {
      script {
        if (env.DEPLOY_STARTED != 'true') {
          echo "failed before deploy: live version of ${params.APP} not touched"
          return
        }
        container('kubectl') {
          sh '''
            revs=$(kubectl rollout history "deployment/$APP" 2>/dev/null | grep -cE '^[0-9]+ ' || true)
            if [ "$revs" -ge 2 ]; then
              echo "rolling back $APP"
              kubectl rollout undo "deployment/$APP"
              kubectl rollout status "deployment/$APP" --timeout=120s
              kubectl annotate "deployment/$APP" kubernetes.io/change-cause="rollback after $BUILD_TAG" --overwrite
            else
              echo "first deploy of $APP failed: removing it"
              kubectl delete deploy,svc,servicemonitor -l "app.kubernetes.io/managed-by=devops-portal,app=$APP" --ignore-not-found
            fi
          '''
        }
      }
    }
  }
}
