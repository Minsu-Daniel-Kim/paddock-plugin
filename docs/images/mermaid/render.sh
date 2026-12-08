#!/bin/sh
# Renders the Mermaid sources in this folder to light and dark SVGs in docs/images/ (GitHub's mobile app does not
# render ```mermaid blocks, so the docs show these files through <picture>).
#   sh docs/images/mermaid/render.sh
# Needs Node and a Chrome or Chromium: set PUPPETEER_EXECUTABLE_PATH to it (a Playwright Chromium works).
# Labels are plain SVG text (htmlLabels false), so the pictures read the same when GitHub serves them in <img>.
# themeCSS makes the edge-label background opaque, so lines do not run through the words. Edge-label line breaks,
# node order and the one invisible link (~~~) only shape the layout (top to bottom, narrow enough for a phone); the
# words are the same as in the documents.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
for src in "$here"/*.mmd; do
  name=$(basename "$src" .mmd)
  for theme in light dark; do
    npx -y @mermaid-js/mermaid-cli@11.4.2 -q -i "$src" -o "$here/../$name-en-$theme.svg" \
      -c "$here/theme-$theme.json" -b transparent
  done
done
