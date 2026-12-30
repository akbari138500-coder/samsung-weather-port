# Samsung Weather port (1.7.40.31, One UI 9.5 beta era)
Port for non-Samsung arm64 Android 16 (CMF Phone 1). No newer beta/leaked
build found 2026-12-30; 1.7.40.31 (targetSdk 37) is the newest Samsung-signed
build. Galaxy Store stub API serves only 1.7.05.11 (sdk35) and nothing for
sdk36/37. Mirror file hash-verified in CI. Patches: targetSdk 34 / minSdk 28,
Samsung uses-library/feature optional, generated stubs with contract-safe
defaults, sem* methods/fields neutralised, SEM=160000, extractNativeLibs +
legacy storage, launcher activity enabled. Emulator smoke gate in CI.
Public repo: CI signing key is effectively public.
