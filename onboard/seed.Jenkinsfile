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
  }
}
