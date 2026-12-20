# autoshorts: your automated YouTube Shorts studio

Type a topic, get a finished 1080x1920 Short with an AI voiceover, animated system-design
diagrams and word-by-word captions, then schedule it on YouTube. Built for a faceless
tech / system-design explainer channel.

```
topic ──► script (Claude) ──► AI voice ──► animated scenes + captions ──► mp4 ──► you approve ──► YouTube (scheduled)
         spec.json            kokoro/edge/      8 templates, karaoke          loudness-         review step      publish slots
         (editable)           openai/elevenlabs captions, music ducking       normalised
```

## What you get

| Part | What it does |
| --- | --- |
| **Script writer** | Claude writes a hook-first, 40-50 second script and picks the visuals for every scene, as a `spec.json` you can edit. |
| **AI voice** | Free offline voice (Kokoro) by default. Switch to Edge (free, online), OpenAI or ElevenLabs (paid, most human) with one line. |
| **Scene templates** | `title`, `chat` (interviewer question), `flow` (animated boxes, arrows, requests moving, overload, server down, round robin), `stat` (count-up number), `list`, `versus`, `code`, `outro`. |
| **Captions** | Big captions under the diagram, the spoken word highlighted in yellow, *key words* in yellow. |
| **Audio** | Voice normalised to YouTube loudness, optional background music that ducks under the voice. |
| **Review + publish** | Nothing goes to YouTube until you approve it. Approved videos are scheduled into your daily publish slots, so your computer doesn't need to be on at posting time. |
| **Automatic mode** | `run` takes the next topics from `topics.yaml`. Put it on a daily timer and set `review: false` if you want it fully hands-off. |

---

## 1. Install (one time, about 10 minutes)

You need **Python 3.10+** and **ffmpeg**.

- **Windows**: install Python from python.org (tick "Add python to PATH"), then in PowerShell: `winget install Gyan.FFmpeg`
- **Mac**: `brew install python ffmpeg`
- **Linux**: `sudo apt install python3 python3-venv ffmpeg`

Then, inside this `autoshorts` folder:

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate        Mac/Linux:  source .venv/bin/activate
pip install -r requirements.txt
python -m autoshorts setup-voice          # downloads the free AI voice (~120 MB)
```

Check it works by rendering the included example (no API key needed):

```bash
python -m autoshorts render examples/load-balancer.json
```

## Local Studio UI

Launch the browser dashboard at <http://127.0.0.1:5050>:

```bash
python -m autoshorts ui
```

The Studio shows the render queue, generated thumbnails and videos, review state, and can create, render, approve, reject, run, and publish Shorts. It listens only on localhost by default.

Your video appears in `output/001-how-load-balancers-work/`.

## 2. Connect Claude (for writing scripts)

Easiest: install the Anthropic CLI and run `ant auth login` once (browser sign-in to a Claude Console account).
Or create an API key at console.anthropic.com, copy `.env.example` to `.env` and paste it after `ANTHROPIC_API_KEY=`.
One script costs a few cents.

> Never paste keys into a chat or commit `.env` anywhere. `.gitignore` already excludes it.

## 3. Make Shorts

```bash
python -m autoshorts make "How database indexes work" --next "SQL vs NoSQL"
```

That writes the script, voices it and renders the video. The other everyday commands:

| Command | What it does |
| --- | --- |
| `write "topic"` | Only write the script, so you can edit `output/<name>/spec.json` first |
| `preview <name>` | Quick still images of each scene (seconds, no voice), to check layouts after editing |
| `render <name>` | Voice + render (again) after you edit the spec |
| `list` | All Shorts and their status: draft, rendered, approved, uploaded |
| `approve <name>` / `reject <name>` | Your review step |
| `run --count 3` | Make the next 3 unused topics from `topics.yaml` |
| `voices` | List voices for the current voice provider |

`<name>` can be the number (`002`) or part of the folder name (`indexes`).

**Change the voice:** in `config.yaml` set `tts.provider` and the voice. Try a few Kokoro voices
(`am_michael`, `am_adam`, `am_onyx`, `bm_george`, `af_heart`) with `render <name> --tts kokoro` after each change.
For the most human voice use ElevenLabs: put `ELEVENLABS_API_KEY` in `.env`, run
`python -m autoshorts voices --tts elevenlabs`, and paste a voice id into `tts.elevenlabs.voice_id`.

## 4. Connect YouTube (one time)

1. Go to console.cloud.google.com, create a project, and enable **YouTube Data API v3**.
2. **OAuth consent screen**: External. If the app is in Testing mode, add every Gmail account that will connect as a Test user. An account not listed as a test user will show `Error 403: access_denied`.
3. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON,
   rename it `client_secret.json` and put it in this folder.
4. Run `python -m autoshorts youtube-login`, sign in with the account that owns the channel, and allow access. For a channel on another Gmail account, create its separate channel profile first, upload that Gmail's Google OAuth JSON, then connect it.

Set `youtube.timezone` and `youtube.publish_times` in `config.yaml`. Then:

```bash
python -m autoshorts approve 002
python -m autoshorts publish        # uploads every approved Short into the next free slots
```

`upload <name> --at "2026-12-20 18:00"` picks a time yourself; `--now` uploads with the `privacy` from config.

Good to know:
- The free API quota is 10,000 units a day and an upload is one of the most expensive calls, so expect only a
  handful of uploads per day. Current costs: developers.google.com/youtube/v3/determine_quota_cost
- Videos uploaded through an API project that Google hasn't audited may be locked to private.
  If that happens, request an audit via the "YouTube API Services audit" form, or keep `privacy: private`
  and press Publish in YouTube Studio.
- The pinned comment is posted when possible, but YouTube's API can't pin it: pin it in Studio.
- In YouTube Studio, turn on the "altered or synthetic content" label if a video ever shows realistic
  AI-made people or events. An AI narrator over diagrams normally doesn't need it, but check YouTube's current rules.

## 5. Run it on autopilot

Add topics to `topics.yaml`, then schedule `run` once a day:

- **Windows Task Scheduler**: Create Basic Task → Daily → Start a program:
  `C:\path\to\autoshorts\.venv\Scripts\python.exe`, arguments `-m autoshorts run --count 1`,
  "Start in" `C:\path\to\autoshorts`.
- **Mac/Linux cron** (`crontab -e`): `0 9 * * * cd /path/to/autoshorts && .venv/bin/python -m autoshorts run --count 1`

With `review: true` (recommended at first) you get new videos each morning to approve.
With `review: false` they are also uploaded and scheduled automatically.

## Keeping videos original (monetization-safe)

YouTube demonetizes template-made, near-identical videos ("inauthentic content"). This studio helps you avoid that:

- **Formats** - every script is written in a different structure: `lesson`, `song`, `story`, `quiz`, `counting`, `action`.
  `writer.format: auto` rotates to the least-used one; force one with `--format song` or `format: quiz` on a topic in topics.yaml.
- **Check before you publish** - `python -m autoshorts check <name>` flags narration too similar to earlier videos, duplicate titles,
  samey visuals, and (via your writer model) wrong facts or words the voice may mispronounce. Failed videos are skipped by `publish`.
- **Pacing** - `automation.max_per_day` (default 2) caps uploads per day.
- **Your own voice** - record narration yourself and set `voice.file` in spec.json; a human voice is the strongest originality signal.
- **Original music** - `python -m autoshorts music` composes royalty-free tracks you own (assets/music/original-*.mp3).
- **Free resources** - `python tools/fetch_assets.py` downloads CC0/public-domain music, sound effects, backgrounds and
  OFL kid-friendly fonts (Fredoka, Baloo 2, Nunito, Quicksand). Licenses are logged in assets/CREDITS.json.
  Set `video.font` in config.yaml to pick the caption font.
- Kids content must be uploaded as **Made for Kids** (set `youtube.made_for_kids: true`).

## How it is built

```
autoshorts/
  cli.py            commands
  writer.py         Claude API, structured output -> ShortSpec
  spec.py           the spec format (also the JSON schema Claude must follow)
  pipeline.py       voice -> timeline -> frames -> mux, status tracking
  tts/              kokoro.py, edge.py, openai_tts.py, elevenlabs.py (add your own: subclass TTSProvider)
  render/
    draw.py         theme colours, fonts, boxes, arrows
    scenes.py       the 8 animated templates
    captions.py     word-timed captions
    video.py        frame loop + ffmpeg encoder
  youtube.py        OAuth, upload, scheduling
examples/           hand-written specs (also used to teach Claude the house style)
assets/fonts        Inter + DejaVu Sans Mono (free licences)
assets/music        put royalty-free music here
output/<nnn-name>/  spec.json, voice.wav, final .mp4, thumbnail.jpg, metadata.json, status.json
```

**Change the look**: colours and fonts in `render/draw.py`, caption size and position in `render/captions.py`.
**New scene type**: add a `draw_<name>` function to `render/scenes.py`, register it in `TEMPLATES`, and add the
name to `VisualType` in `spec.py` so Claude can use it.

**Caption timing**: Edge and ElevenLabs return exact word timings. Kokoro and OpenAI don't, so the timings
are estimated from word length; they're close, and each scene is voiced separately so drift never builds up.
