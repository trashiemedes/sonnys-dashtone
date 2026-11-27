# Releasing the GIMP plug-in

The plug-in lives in `sonnys-dashtone/`. Two workflows in `.github/workflows/` take care
of it:

- `plugin-tests.yml` runs the tests on every push or pull request that changes
  `sonnys-dashtone/` or `CHANGELOG.md`.
- `plugin-release.yml` runs when a tag starting with `v` is pushed. It tests the plug-in,
  checks that the tag matches the plug-in's version, builds the zip and publishes it as a
  GitHub release, with the matching `CHANGELOG.md` section as release notes.

## Making a release

1. Set the new version in `sonnys-dashtone/plug-in/sonnys-dashtone/sonnys-dashtone.py`
   (`VERSION = "1.0.1"`).
2. Add a `## [1.0.1] - <date>` section at the top of `CHANGELOG.md`. Its text becomes
   the release notes.
3. Commit, then tag and push the tag:

   ```
   git commit -am "Plug-in 1.0.1"
   git tag v1.0.1
   git push origin main v1.0.1
   ```

4. The **Plug-in release** workflow builds `sonnys-dashtone-1.0.1.zip` and publishes it.
   The README's download link always points to the latest release.

For the first release, version 1.0.0 is already set up: only step 3 is needed, with the
tag `v1.0.0`.

## Building the zip locally

From the `sonnys-dashtone/` folder, run `python tools/build_release.py`. It writes
`dist/sonnys-dashtone-<version>.zip` and `dist/RELEASE_NOTES.md`.
