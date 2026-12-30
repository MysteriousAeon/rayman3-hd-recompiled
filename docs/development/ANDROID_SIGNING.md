# The signing key of the Android app

Android installs an update only when it has the same signature. The public app (`r3hd.port`) therefore has one permanent key (D-571). Do not make another one.

- Public certificate, SHA-256: `9d1d9b8141eb6c9b5e5e7423ff0342ffbb995b905bfe4c5f6ddaa49921aed2e6` (`config/release/android_signing.json`)
- Key: `%USERPROFILE%\.r3hd-signing`. Second copy: `D:\R3HD-signing-backup`, on another drive. Both folders are open to the maintainer's Windows account only.
- RSA 4096, valid for 100 years. The password has 40 random characters. Beside the key it is encrypted by Windows (DPAPI) for this account on this computer.
- Never in Git, release files, logs or reports. `signing.py` refuses a folder inside a repository.

## Maintainer, once, before the first publication

Without this step the key is lost when this Windows installation is lost, because only it can read the stored password.

1. `python tools/portability/android/signing.py copy-password`. The password is on the clipboard for 60 seconds and is not shown. Save it in your password manager.
2. Copy `D:\R3HD-signing-backup` to a USB drive that you keep somewhere else. The copy is useless without the password.

`python tools/portability/android/signing.py status` checks key, password and second copy.

## Recovery

1. Get `rayman3hd-android-release.p12` from the second copy or the USB drive.
2. `python tools/portability/android/signing.py restore FOLDER`. It asks for the password without showing it, compares the certificate with the public one and stores both again.
3. `python tools/portability/android/signing.py status`.

If key or password are lost for good, no update can reach installed apps. Players would have to save their saved games in the app, remove it and install a new one.
If the key may have been seen by others, stop publishing and decide first; Android can change a key with the old one's consent (`apksigner rotate`).

## Signing a release

`build_app.py … --sign release` signs and then checks the certificate. `tools/g6p340_rc_assemble.py` does this for a candidate. The default, `--sign test`, is a key for private tests.
Private packages with the permanent signature must have a name that begins with `ACCEPTANCE-ONLY-`; the tool refuses anything else. They show MIGRATION or DIAGNOSTIC in their name on the device.

Raise `android:versionCode` for each published version; Android refuses a lower one.

## From a test version to the permanent key

The test versions of 2026 had a test key. `--sign migrate` makes a package that carries Android's proof of a changed key. It installs over a test version, and the release over it. Game, saves and settings stay.
Only for the maintainer's own devices: a published package must not name the test key. `emu_migrate.py` tests the way in the emulator.
