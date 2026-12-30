# Samsung Weather port (1.7.40.31, One UI 9.5 beta era)
Port for non-Samsung arm64 Android 16 (CMF Phone 1). No newer beta/leaked
build found 2026-12-30; 1.7.40.31 (targetSdk 37) is the newest Samsung-signed
build. Galaxy Store stub API serves only 1.7.05.11 (sdk35) and nothing for
sdk36/37. Mirror file hash-verified in CI. Patches: targetSdk 34 / minSdk 28,
Samsung uses-library/feature optional, generated stubs with contract-safe
defaults, sem* methods/fields neutralised, SEM=160000, extractNativeLibs +
legacy storage, launcher activity enabled. Emulator smoke gate in CI.
Public repo: CI signing key is effectively public.

Optimization 2026-12-30: locale shrink to fa/en (+default/non-locale
qualifiers; 155 res dirs dropped, resources.arsc 8.84->~3.6 MiB),
extractNativeLibs=false (2 tiny arm64 .so, zipalign -P 16),
useEmbeddedDex=true, profileable shell=true, v1 signing off (minSdk 28,
v2/v3 only). Already arm64-only. Shipped baseline.prof checksums match
Samsung's original dex, not the apktool-rebuilt dex, so ART likely
ignores it; regeneration needs a 2-stage profile capture (profgen) and
was not feasible in this pass. Room schema assets kept (runtime DB
creation reads them). Startup measured in CI smoke (am start -W).
