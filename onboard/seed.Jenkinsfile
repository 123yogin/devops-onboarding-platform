// onboard-seed: one Jenkins job per apps/<name>/app.yaml. Removing the folder removes the job.
pipeline {
  agent { label 'built-in' }          // only reads files and runs Job DSL
  options { timestamps(); disableConcurrentBuilds() }
  stages {
    stage('Create app jobs') {
      steps {
        script {
          def apps = sh(script: 'for f in apps/*/app.yaml; do [ -f "$f" ] && basename "$(dirname "$f")"; done; true',
                        returnStdout: true).trim().tokenize('\n')
          echo "apps: ${apps}"
          jobDsl targets: 'onboard/jobs.groovy',
                 additionalParameters: [apps: apps, repoUrl: scm.userRemoteConfigs[0].url],
                 removedJobAction: 'DELETE', removedViewAction: 'DELETE', lookupStrategy: 'SEED_JOB'
        }
      }
    }
    stage('Offboard removed apps') {
      // Kubernetes objects the platform made for an app whose folder is gone are deleted.
      // Only objects labelled managed-by=devops-platform in dp-apps are considered.
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-dp-apps', variable: 'KUBECONFIG')]) {
          sh '''
            set -e
            [ -f onboard/render.py ] || { echo "checkout looks incomplete, skipping"; exit 0; }
            keep=$(for f in apps/*/app.yaml; do [ -f "$f" ] && basename "$(dirname "$f")"; done; true)
            sel=app.kubernetes.io/managed-by=devops-platform
            live=$(kubectl -n dp-apps get deploy,svc,servicemonitor -l $sel -o jsonpath='{range .items[*]}{.metadata.labels.app}{"\\n"}{end}' | sort -u)
            for a in $live; do
              if ! printf '%s\\n' $keep | grep -qx "$a"; then
                echo "offboarding $a"
                kubectl -n dp-apps delete deploy,svc,servicemonitor -l "$sel,app=$a" --ignore-not-found
              fi
            done
            echo "apps kept: $(echo $keep)"
          '''
        }
      }
    }
  }
}
