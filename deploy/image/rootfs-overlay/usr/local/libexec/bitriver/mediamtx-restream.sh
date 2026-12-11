#!/usr/bin/env bash
set -euo pipefail

DESTINATIONS_PATH="${1:?destinations sidecar path is required}"
SOURCE_URL="${2:?source url is required}"

if ! command -v jq >/dev/null 2>&1 || ! command -v ffmpeg >/dev/null 2>&1; then
  echo "jq and ffmpeg are required for media restream" >&2; exit 1
fi
if [[ ! -f "$DESTINATIONS_PATH" ]]; then
  echo "media destinations sidecar missing" >&2; exit 1
fi

# Parse and validate the entire sidecar before assembling any output. A jq
# failure inside process substitution is otherwise invisible to the parent
# shell and can leave a partial list of destinations.
if ! enabled_destinations="$(jq -sc '
  if length != 1 then error("expected exactly one sidecar document") else .[0] end |
  if type != "object" then error("invalid sidecar")
  elif (.publishDestinations | type) != "array" then error("invalid destinations")
  elif any(.publishDestinations[]; type != "object") then error("invalid destination")
  elif any(.publishDestinations[]; (.enabled | type) != "boolean") then error("invalid enabled flag")
  else .publishDestinations[] | select(.enabled == true)
  end' "$DESTINATIONS_PATH" 2>/dev/null)"; then
  echo "media destinations sidecar is invalid" >&2; exit 1
fi

# Managed destinations never reach the legacy FFmpeg tee URL construction.
# The supervisor validates the complete plan and currently allows only
# explicitly enabled local loopback destinations. Mixed plans fail closed.
if jq -e 'any(.publishDestinations[]; .enabled == true and
  (.streamKeyFile != null and .streamKeyFile != ""))' "$DESTINATIONS_PATH" >/dev/null 2>&1; then
  exec /usr/bin/python3 /usr/local/libexec/bitriver/private-publisher-supervisor.py "$DESTINATIONS_PATH" "$SOURCE_URL"
fi

OUTPUTS=()
while IFS= read -r destination; do
  [[ -n "$destination" ]] || continue
  protocol="$(jq -er '.protocol' <<< "$destination")"
  target="$(jq -er '.targetUrl' <<< "$destination")"
  # Never construct a key-bearing publish URL here, including on reload.
  if ! jq -e '.streamKeyFile == null or .streamKeyFile == ""' <<< "$destination" >/dev/null; then
    echo "Managed output cannot use legacy restream worker" >&2; exit 1
  fi
  case "$protocol" in
    rtmp) OUTPUTS+=("[f=flv:onfail=ignore]$target");;
    srt) OUTPUTS+=("[f=mpegts:onfail=ignore]$target");;
  esac
done <<< "$enabled_destinations"

if [[ "${#OUTPUTS[@]}" -eq 0 ]]; then
  exec sleep infinity
fi

TEE_TARGETS="$(printf '%s|' "${OUTPUTS[@]}")"
TEE_TARGETS="${TEE_TARGETS%|}"

# Legacy explicit destinations are unchanged. Their configured target URLs
# still appear in process arguments; this does not provide secret isolation.
exec ffmpeg -nostdin -hide_banner -loglevel warning -fflags +genpts \
  -i "$SOURCE_URL" -map 0:v? -map 0:a? -c copy -f tee "$TEE_TARGETS"
