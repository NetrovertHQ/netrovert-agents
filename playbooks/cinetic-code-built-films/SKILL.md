---
name: cinetic code-built films
description: >-
  Use when making a short code-built launch film, update video, UI walkthrough,
  social ad or type explainer with the cinetic skill (Remotion), not for
  AI-generated or CapCut video.
---
Use when the owner wants a short **code-built** film: launch film, update video ("vX is out"), UI walkthrough, capability reel, camera teaser, prompt-run, social ad, or type explainer. Default engine Remotion (React); HyperFrames (HTML+GSAP) exists but is untested.

Not for live-action edits, CapCut, or AI-generated video (Dreamina/Seedance/xAI). Full films are token-heavy: iterate with `--draft`/`--preview`, render the blurred master only at the end.

Repo (MIT, open source: github.com/Leonxlnx/cinetic) cloned locally. Keep your own notes with every command next to it, and read its skill docs (`skills/cinetic/SKILL.md`, `references/checks.md`, `docs/setup.md`).

## Setup
- Node 24, ffmpeg 7.1 (libx264), Python 3.13 needed. Remotion downloads its own Chrome Headless Shell; don't use desktop Chrome.
- Python venv (for example `~/.venvs/cinetic`) from `skills/cinetic/scripts/requirements.txt`. In every shell: `export PYTHON="<venv>/bin/python"; export PATH="<venv>/bin:$PATH"`.
- earshot 0.4 (licensed music/sound) NOT installed: needs its own venv + CPU PyTorch (see docs/setup.md "Sound from earshot", set `EARSHOT_PYTHON`). Until then skip `npm run kit/audio/sound` and render `--no-audio`.

## Steps
1. Write the script first. Product clear by 3s; each line a real 2-7 word sentence, one claim, no slogans/vague words. Update: "[Name] [version]" then one line per user-visible change. Launch: what it is, 3-5 concrete things, name + CTA.
2. Scaffold: `cd <cinetic-repo> && bash skills/cinetic/scripts/new-film.sh films/<slug> --template update --fps 30 --size 1920x1080 --name "<Product>"` (add `--brand <kit>`). Templates: update 15-23s, ui-walkthrough 25-40s, capability-reel 15-25s, camera-teaser 20-25s, prompt-run 18-20s, social-ad 15s, type-explainer 20-30s.
3. Brand: `python3 scripts/brand.py <kit> --project . --name "<Product>"`. Never invent a brand for a real product.
4. In the film folder: `node scripts/py.mjs scripts/copy-check.py TREATMENT.md` until it passes; replace every `cinetic:placeholder`; `npm run check` (tsc + lint-film + grid-check); `node scripts/precheck.mjs`; `npm run cues`.
5. Render: `bash scripts/render.sh Film out/preview.mp4 --preview --no-audio` (1280x720 11.5s preview took ~47s). Final: `bash scripts/render.sh Film out/film.mp4 --blur --budget 6` after sound. Rerun same command to resume.
6. QA: render.sh runs probe.py (+ check-sync.py with audio); then `npm run gates` / `npm run qa`.
7. Review the output (videoReview) before delivering.

Known wrinkle: the update template's `src/acts/look.tsx` and `scenes.tsx` throw `off-token-color` lint errors out of the box; fix them on a real film.

## Owner branding rules
- Paid/client visuals carry the client's branding plus the owner's logo mark.
- Keep the owner's studio branding on their videos.
- Licensed human-made music only; no generated or copyrighted tracks in posted films.
- Never print API keys, tokens or .env values.
- Confirm prices/copy against the brief before they appear on screen.
