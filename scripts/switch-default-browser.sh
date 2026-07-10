#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE'
Switch the macOS default browser without changing any project settings.

Usage:
  scripts/switch-default-browser.sh <browser>
  scripts/switch-default-browser.sh list

Browsers:
  chrome, safari, firefox, edge, brave, arc, chromium, chrome-canary,
  opera, vivaldi, orion

Examples:
  scripts/switch-default-browser.sh chrome
  scripts/switch-default-browser.sh safari

Notes:
  - This script prefers the Homebrew "defaultbrowser" CLI when installed.
  - If "defaultbrowser" is unavailable, it falls back to "duti".
  - Install one of them with:
      brew install defaultbrowser
      brew install duti
USAGE
}

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

require_macos() {
  [[ "$(uname -s)" == "Darwin" ]] || die "this script only works on macOS."
}

browser_record() {
  case "${1:-}" in
    chrome | google-chrome)
      printf '%s|%s|%s|%s\n' "chrome" "Google Chrome" "com.google.Chrome" "Google Chrome"
      ;;
    chrome-canary | canary)
      printf '%s|%s|%s|%s\n' "chrome-canary" "Google Chrome Canary" "com.google.Chrome.canary" "Google Chrome Canary"
      ;;
    safari)
      printf '%s|%s|%s|%s\n' "safari" "Safari" "com.apple.Safari" "Safari"
      ;;
    firefox)
      printf '%s|%s|%s|%s\n' "firefox" "Firefox" "org.mozilla.firefox" "Firefox"
      ;;
    edge | microsoft-edge)
      printf '%s|%s|%s|%s\n' "edge" "Microsoft Edge" "com.microsoft.edgemac" "Microsoft Edge"
      ;;
    brave)
      printf '%s|%s|%s|%s\n' "brave" "Brave Browser" "com.brave.Browser" "Brave Browser"
      ;;
    arc)
      printf '%s|%s|%s|%s\n' "arc" "Arc" "company.thebrowser.Browser" "Arc"
      ;;
    chromium)
      printf '%s|%s|%s|%s\n' "chromium" "Chromium" "org.chromium.Chromium" "Chromium"
      ;;
    opera)
      printf '%s|%s|%s|%s\n' "opera" "Opera" "com.operasoftware.Opera" "Opera"
      ;;
    vivaldi)
      printf '%s|%s|%s|%s\n' "vivaldi" "Vivaldi" "com.vivaldi.Vivaldi" "Vivaldi"
      ;;
    orion)
      printf '%s|%s|%s|%s\n' "orion" "Orion" "com.kagi.kagimacOS" "Orion"
      ;;
    *)
      return 1
      ;;
  esac
}

split_record() {
  IFS='|' read -r browser_key display_name bundle_id app_name <<<"$1"
}

app_is_registered() {
  local bundle_id="$1"

  if command -v mdfind >/dev/null 2>&1; then
    local app_matches
    app_matches="$(mdfind "kMDItemCFBundleIdentifier == '$bundle_id'" 2>/dev/null || true)"
    [[ -n "$app_matches" ]]
    return
  fi

  return 0
}

set_with_defaultbrowser() {
  local browser_key="$1"
  local display_name="$2"

  defaultbrowser "$browser_key" >/dev/null
  printf 'Default browser switched to %s using defaultbrowser.\n' "$display_name"
}

set_with_duti() {
  local display_name="$1"
  local bundle_id="$2"

  duti -s "$bundle_id" http all
  duti -s "$bundle_id" https all

  # Keep local HTML files consistent with link handling.
  duti -s "$bundle_id" public.html all
  duti -s "$bundle_id" public.xhtml all
  duti -s "$bundle_id" .html all
  duti -s "$bundle_id" .htm all

  printf 'Default browser switched to %s using duti.\n' "$display_name"
}

list_state() {
  printf 'Available switching tools:\n'
  if command -v defaultbrowser >/dev/null 2>&1; then
    printf '  defaultbrowser: %s\n' "$(command -v defaultbrowser)"
  else
    printf '  defaultbrowser: not installed\n'
  fi

  if command -v duti >/dev/null 2>&1; then
    printf '  duti: %s\n' "$(command -v duti)"
  else
    printf '  duti: not installed\n'
  fi

  if command -v defaultbrowser >/dev/null 2>&1; then
    printf '\nBrowsers reported by defaultbrowser:\n'
    defaultbrowser || true
  fi
}

main() {
  require_macos

  local requested="${1:-}"
  case "$requested" in
    "" | -h | --help | help)
      usage
      ;;
    list | --list)
      list_state
      ;;
    *)
      local record
      record="$(browser_record "$requested")" || {
        usage >&2
        die "unknown browser '$requested'."
      }

      local browser_key display_name bundle_id app_name
      split_record "$record"

      if ! app_is_registered "$bundle_id"; then
        die "$display_name does not appear to be installed or indexed on this Mac."
      fi

      if command -v defaultbrowser >/dev/null 2>&1; then
        if set_with_defaultbrowser "$browser_key" "$display_name"; then
          exit 0
        fi
        printf 'defaultbrowser could not switch to %s; trying duti...\n' "$display_name" >&2
      fi

      if command -v duti >/dev/null 2>&1; then
        set_with_duti "$display_name" "$bundle_id"
      else
        die "install defaultbrowser or duti first: brew install defaultbrowser"
      fi
      ;;
  esac
}

main "$@"
