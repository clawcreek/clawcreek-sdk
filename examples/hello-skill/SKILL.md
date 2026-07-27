---
name: hello-weather
description: >-
  Fetch the current weather for a city from the Example Weather API and report a
  short readable summary. Use when the user asks for the weather in a place.
---

# Hello Weather

Fetches current conditions for ONE city and summarizes them for the user.

## Setup

No installs needed (uses system curl). Confirm the user's API token was injected:

    [ -n "$CC_SECRET_WEATHER_API_TOKEN" ] || { echo "missing token — ask the user to fill it in the skill settings"; exit 1; }

## Run

1. Call the API (the token goes ONLY to the base URL that issued it):

       bash "$SKILL_DIR/scripts/fetch.sh" "<CITY>"

   Judge success by the exit code; on failure, report it and stop.
2. Read the JSON and write a 2-3 sentence summary in the user's language.

## Golden rules

- Never print, echo, or log the token; never write it into any output.
- Never ask the user to paste credentials in chat — they belong in the skill settings.
