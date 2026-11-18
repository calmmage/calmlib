# Deployment

Branch: `main`. Commit scoped changes and push to `origin/main`; verify the remote ref equals the committed HEAD. The README documents installation directly from the Git repository.

Where: PyPI for packaged releases. `.github/workflows/publish.yml` publishes on `v*` tags; `.github/workflows/release.yml` also runs on tags and attempts a GitHub release and PyPI publish. Review the overlapping workflows, version and credentials before making a release tag. A push to main alone is not a package publication.

Check: verify the tag-triggered GitHub Actions runs and the exact package version on PyPI after an authorized release. No tag or package publication is needed for a test-only cleanup.
