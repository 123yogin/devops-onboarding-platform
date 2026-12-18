// Proves the deploy path: Jenkins -> Kubernetes API -> namespace dp-apps -> image from Nexus.
pipeline {
  agent any
  options { timestamps(); timeout(time: 5, unit: 'MINUTES') }
  environment { APP = 'k8s-smoke' }
  stages {
    stage('access') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-dp-apps', variable: 'KUBECONFIG')]) {
          sh 'kubectl version --client=true | head -1'
          sh 'test "$(kubectl auth can-i create deployments)" = yes'
          sh 'test "$(kubectl auth can-i get pods -n argocd)" = no'
        }
      }
    }
    stage('deploy') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-dp-apps', variable: 'KUBECONFIG')]) {
          sh '''
            kubectl create deployment $APP --image=127.0.0.1:8082/platform/smoke:day4 --dry-run=client -o yaml \
              -- sh -c 'echo ready; sleep 3600' \
            | kubectl patch --local -f - --type=json -o yaml \
                -p='[{"op":"add","path":"/spec/template/spec/imagePullSecrets","value":[{"name":"nexus-pull"}]}]' \
            | kubectl apply -f -
            kubectl rollout status deployment/$APP --timeout=120s
            kubectl get pods -l app=$APP -o wide
          '''
        }
      }
    }
  }
  post {
    always {
      withCredentials([file(credentialsId: 'kubeconfig-dp-apps', variable: 'KUBECONFIG')]) {
        sh 'kubectl delete deployment $APP --ignore-not-found --wait=false'
      }
    }
  }
}
