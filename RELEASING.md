# Releasing

Releases follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
The version lives in `custom_components/selec_em/manifest.json`; each release is
a git tag `vX.Y.Z` with a GitHub release, which HACS offers as an update.

## Which number to raise

| Change | Example | Raise |
|---|---|---|
| Breaks existing setups | entity removed or renamed, unique ID changed, option dropped, higher minimum Home Assistant, saved settings changed without a migration | major |
| New feature, existing setups keep working | new sensor, new option, new meter model | minor |
| Fix only | wrong scaling, crash, translation typo | patch |

Before 1.0.0 a minor release may also break things. 1.0.0 follows once the
register map is confirmed on real meters.

A config entry's `VERSION` and `MINOR_VERSION` are separate from the release
number: raise them only when the saved settings change, with a migration in
`async_migrate_entry`.

## Betas

A beta is `X.Y.ZbN`, for example `0.2.0b1`, tagged `v0.2.0b1` and published as
a GitHub pre-release. HACS offers it only to users who turn on beta versions
for this integration. The release workflow refuses a beta not marked as a
pre-release, and the other way round.

## The library

The `selec_em_modbus` folder is a copy of
[selec-em-modbus](https://github.com/rgitha/selec-em-modbus), made by
`scripts/vendor`, which records the library version in `_vendored.py`.
Diagnostics show it. A library update ships in a release sized by its effect
here: a library fix is a patch.

## Steps

1. Add each change under **Unreleased** in `CHANGELOG.md` as it is made.
2. Run `scripts/bump X.Y.Z`. It sets the manifest version and turns
   Unreleased into a dated section.
3. Commit and push to `main`; wait for CI to pass.
4. On GitHub, **Draft a new release**: tag `vX.Y.Z` on `main`, title `vX.Y.Z` (the same as the tag),
   notes from the changelog section. Tick **Set as a pre-release** for a beta.
5. Publish. The release workflow checks the tag against the manifest and the
   changelog, then attaches `selec_em.zip`, which HACS installs.
