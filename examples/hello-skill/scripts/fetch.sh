#!/usr/bin/env bash
# Runs inside the sandbox. CC_SECRET_WEATHER_API_TOKEN is injected by the platform
# (the user fills it in the skill settings); WEATHER_API_BASE comes from the skill's
# public sandbox.env in publish.json.
set -euo pipefail
city="${1:?usage: fetch.sh <city>}"
curl -sf -H "Authorization: Bearer $CC_SECRET_WEATHER_API_TOKEN" "$WEATHER_API_BASE/current?city=$city"
