#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h}"
cd "$project_dir"

version="3.0.0_Preview31"
app="dist/月面模型.app"
dmg="dist/LunarForm_${version}_arm64.dmg"
identity="${DEVELOPER_ID_APPLICATION:-}"
notary_profile="${NOTARYTOOL_PROFILE:-LunarForm-Notary}"
logs="dist/notarization-${version}"

# Fail before rebuilding the current test app if release credentials are absent.
if [[ "$identity" != 'Developer ID Application:'* ]]; then
  print -u2 "Set DEVELOPER_ID_APPLICATION to a Developer ID Application identity."
  print -u2 "Example: DEVELOPER_ID_APPLICATION='Developer ID Application: Your Name (TEAMID)' ./release_macos.sh"
  exit 2
fi
available_identities="$(/usr/bin/security find-identity -v -p codesigning)"
if ! /usr/bin/grep -F -- "\"$identity\"" <<< "$available_identities" >/dev/null; then
  print -u2 "The signing identity and its private key are not available: $identity"
  exit 2
fi
xcrun notarytool history --keychain-profile "$notary_profile" --output-format json >/dev/null
mkdir -p "$logs"

# PyInstaller signs the embedded executables/libraries and the app with the same
# identity, Hardened Runtime and secure timestamps; do not only re-sign the shell.
export DEVELOPER_ID_APPLICATION="$identity"
# Keep successfully signed binary caches when resuming a failed release.
export PYINSTALLER_CLEAN="${PYINSTALLER_CLEAN:-0}"
./build_macos_app.sh
codesign --verify --deep --strict --verbose=2 "$app"

notarize() {
  local artifact="$1"
  local label="$2"
  local record="$logs/${label}-submission.json"
  if ! xcrun notarytool submit "$artifact" --keychain-profile "$notary_profile" --wait --output-format json >"$record"; then
    print -u2 "Notarization submission failed; inspect $record"
    return 1
  fi
  local submission_id="$(plutil -extract id raw -o - "$record")"
  local submission_status="$(plutil -extract status raw -o - "$record")"
  # The submission status is authoritative. Log retrieval is diagnostic and
  # must not stop stapling after Apple already accepted the artifact.
  local log_record="$logs/${label}-log.json"
  if xcrun notarytool log "$submission_id" --keychain-profile "$notary_profile" >"${log_record}.tmp"; then
    mv "${log_record}.tmp" "$log_record"
  else
    print -u2 "Warning: could not download the diagnostic log for $submission_id. Status: $submission_status"
  fi
  if [[ "$submission_status" != "Accepted" ]]; then
    print -u2 "Notarization status: $submission_status. Submission: $submission_id. See $log_record"
    return 1
  fi
}

# Staple the app before placing it in the DMG, so the copied app has its own
# offline ticket. Notarize the final disk image separately after packaging.
archive="$logs/LunarForm-notarization.zip"
ditto -c -k --keepParent "$app" "$archive"
notarize "$archive" app
xcrun stapler staple "$app"
xcrun stapler validate "$app"
spctl --assess --type execute --verbose=2 "$app"
./package_macos_dmg.sh "$app" "$dmg"
codesign --force --timestamp --sign "$identity" "$dmg"
notarize "$dmg" dmg
xcrun stapler staple "$dmg"
xcrun stapler validate "$dmg"
codesign --verify --deep --strict "$app"
spctl --assess --type open --context context:primary-signature --verbose=2 "$dmg"
hdiutil verify "$dmg"
shasum -a 256 "$dmg"
print "Ready for distribution: $dmg"
print "Notarization records: $logs"
