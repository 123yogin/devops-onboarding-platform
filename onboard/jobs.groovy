// Job DSL, run by onboard-seed. "apps" and "repoUrl" come from the seed pipeline.
apps.each { name ->
  pipelineJob("app-${name}") {
    description("Build, scan, push and deploy apps/${name}. Generated from apps/${name}/app.yaml - do not edit here.")
    properties { disableConcurrentBuilds() }
    logRotator { numToKeep(20) }
    triggers { scm('H/5 * * * *') }
    definition {
      cpsScm {
        scm {
          git {
            remote { url(repoUrl) }
            branch('*/main')
            extensions {
              // only commits that touch this app or the shared pipeline trigger a build
              pathRestriction {
                includedRegions("apps/${name}/.*\nonboard/.*")
                excludedRegions('')
              }
            }
          }
        }
        scriptPath('onboard/app.Jenkinsfile')
        lightweight(false)
      }
    }
  }
}
