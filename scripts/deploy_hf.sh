#!/usr/bin/env bash
# Push the current commit to the Hugging Face Space as one fresh commit.
# Sample pictures and photos are left out: the app does not need them, and the Space
# would refuse plain binary files. Git asks for your Hugging Face user name and token.
set -euo pipefail
SPACE="${1:-NinOptimize/kiroween-verification-skeleton}"
ROOT="$(git rev-parse --show-toplevel)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

git -C "$ROOT" archive HEAD | tar -x -C "$WORK"
find "$WORK" -type f \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.webp' \) -delete

{
  printf -- '---\ntitle: Verification Skeleton\nemoji: 👻\ncolorFrom: purple\ncolorTo: yellow\nsdk: docker\napp_port: 7860\npinned: false\nlicense: mit\n---\n\n'
  cat "$WORK/README.md"
} > "$WORK/README.space.md"
mv "$WORK/README.space.md" "$WORK/README.md"

if [ "${DRY_RUN:-}" = "1" ]; then
  echo "Dry run: $(find "$WORK" -type f | wc -l) files, $(find "$WORK" -type f \( -iname '*.png' -o -iname '*.jpg' \) | wc -l) images"
  head -9 "$WORK/README.md"
  exit 0
fi
cd "$WORK"
git init -q -b main
git add -A
git -c user.name="$(git -C "$ROOT" config user.name || echo deploy)" -c user.email="$(git -C "$ROOT" config user.email || echo deploy@localhost)" \
  commit -q -m "Deploy $(git -C "$ROOT" rev-parse --short HEAD)"
git push --force "https://huggingface.co/spaces/$SPACE" main
echo "Pushed. The Space rebuilds now: https://huggingface.co/spaces/$SPACE"
