# FFmpeg Setup and Render Pipeline

## Install (Windows)

```powershell
winget install Gyan.FFmpeg          # "full" build: includes libx264, libass (with HarfBuzz), xfade, zoompan
# open a NEW terminal, then:
ffmpeg -version
ffmpeg -hide_banner -filters | Select-String " ass | xfade | zoompan | sidechaincompress"
ffmpeg -hide_banner -encoders | Select-String "libx264| aac "
```

If FFmpeg is not on `PATH`, set the paths explicitly in `backend\.env`:

```ini
FFMPEG_PATH=C:\ffmpeg\bin\ffmpeg.exe
FFPROBE_PATH=C:\ffmpeg\bin\ffprobe.exe
```

Tested with FFmpeg 8.1.1 (gyan.dev full build). CI also runs the render tests on Ubuntu with the distribution's `ffmpeg` package.

## Bangla subtitles

Subtitles are burned in with libass. The default font is **Nirmala UI** on Windows (it ships with Windows 10 and 11 and includes Bengali glyphs) and **Noto Sans Bengali** on Linux and macOS (on Debian/Ubuntu: `sudo apt install fonts-noto-core`). `SUBTITLE_FONT` in `backend/.env` overrides the default. HarfBuzz shaping renders conjuncts correctly (প্রতিদিন, রান্না, ক্ষ). You can change the font in Settings (`subtitle_font`), but the font must contain Bengali glyphs, for example *Noto Sans Bengali*, *Hind Siliguri* or *Kalpurush*. **Do not** use Bijoy/ANSI fonts such as *TonnyBanglaMJ*: they are not Unicode and will show garbage.

There are two subtitle styles, both in an ASS file at 1080×1920 PlayRes:

- **Caption** (bottom, white with black outline): the narration, split into chunks of ≤ 42 characters. Each chunk is timed proportionally within the measured speech span of its scene.
- **OnScreen** (top, warm yellow): the short emotional on-screen line for each scene. It can be switched off in Settings.

The bottom margin (360 px) keeps captions clear of the Facebook Reels UI. An `.srt` file of the captions is saved next to each render for download.

## Render pipeline (`services/renderer.py`)

| Step | What happens |
|---|---|
| 1. Plan | Each scene's narration is fitted into its slot: 0.25 s lead-in, 0.35 s tail, speed-up of at most 1.25×, and the scene is extended only if the audio still does not fit. |
| 2. Narration | Per scene: `aresample=48000, atempo, adelay, apad, atrim` to the exact length. The scenes are then concatenated into 48 kHz stereo PCM. |
| 3. Clips | Per scene: the still image is scaled and cropped to 1.5× the output size, then a **Ken Burns** move is applied with `zoompan`. `camera_direction` keywords choose the move: *zoom in*, *zoom out*, *pan left/right*, *tilt up*, *static*. Encoded with libx264 at high quality. Each clip is its own file, so several clips can be encoded at the same time (`RENDER_CLIP_WORKERS`, see below) without changing the final order. |
| 4. Compose | `xfade` transitions (from scene `transition`: fade, dissolve, fadeblack, slideleft/right, wipeup; default 0.5 s, and clips are lengthened so the total stays exact). Then `ass` burns in the subtitles. Optional music is looped, trimmed, faded and **side-chain ducked** under the narration, then passed through `alimiter`. Output is H.264 High yuv420p plus AAC 48 kHz with `+faststart`. |
| 5. Validate | Final Video QA: ffprobe checks codecs, resolution, 9:16, duration, and audio presence and loudness; a full decode looks for errors; scene order and subtitle cues are checked. |

To avoid escaping problems with Windows drive letters in filter graphs, FFmpeg runs with its working directory set to the render's work folder, and the subtitle file is referenced by a relative name.

## Quality presets

| Preset | Resolution | FPS | x264 | Measured on target PC |
|---|---|---|---|---|
| `preview` | 540×960 | 24 | veryfast, CRF 28, AAC 128k | ~5.7–6.6 s render for 60 s of video (clips ~1.7–2.6 s, narration mix + compose ~4 s) |
| `final` | 1080×1920 | 30 | medium, CRF 20, AAC 192k | ~36–40 s render (clips ~11–14.5 s, compose ~23–26 s); ~17 MB output |

Measured on 2026-12-12 with the setup described under *Parallel scene clips* below (Intel i7-1355U, FFmpeg 8.1.1, 7 placeholder images); the lower figure is 3 clips at a time (the `auto` choice there), the higher one clip at a time. Expect longer times on a busy or throttled machine.

The render's own stage timings (narration mix, each scene clip, final compose) are stored with every render; see **Overview → Time breakdown** or `GET /projects/{id}/timings`.

Choose the default in **Settings → Default render quality**, or per render in the UI or API (`{"quality": "preview"}`).

## Parallel scene clips

`zoompan` runs on one thread, so encoding the seven scene clips one after another leaves cores idle. `RENDER_CLIP_WORKERS` in `backend/.env` sets how many clips are encoded at the same time:

| Value | Clips at the same time |
|---|---|
| `auto` (default) | logical CPUs ÷ 4, from 1 to 3: 1 below 8 CPUs (as before), 2 with 8–11, 3 with 12 or more |
| `1` | one after another (the previous behaviour) |
| `2`–`8` | that many |

When more than one clip runs, each x264 encoder gets *logical CPUs ÷ clips* threads (`-threads`) instead of its default of about 1.5× all cores, so the parallel encoders do not oversubscribe the CPU. Each clip still writes its own file, and the final video always uses them in scene order. Progress only moves forward. If a clip fails, no further clip is started, running clips finish, and the error of the lowest failed scene is reported. The render's audit entry records `clip_workers`, and `clips_s` in the time breakdown is the wall-clock time of the whole clip stage.

Measured on 2026-12-12 (Intel i7-1355U, 10 cores / 12 logical CPUs, FFmpeg 8.1.1, 7 placeholder images, 60 s timeline). The runs were interleaved in forward and reverse order to even out laptop throttling. Clip stage only, mean seconds:

| Clips at once | x264 threads per clip | `preview` (6 runs) | `final` (4 runs) |
|---|---|---|---|
| 1 | default | 2.56 | 14.47 |
| 2 | default / 6 | 2.01 / 1.94 | 13.01 / 13.01 |
| **3** | default / **4** | 1.86 / **1.70** | 12.47 / **11.00** |
| 4 | default / 3 | 1.79 / 1.76 | 11.77 / 11.84 |
| 6 | default / 2 | 1.73 / 1.72 | 11.36 / 12.61 |

Whole render (narration, clips, compose), 1 clip at a time vs. the `auto` choice here (3 clips, 4 threads each): `preview` 6.55 → 5.72 s, `final` 39.95 → 36.08 s. Video QA passed on every rendered file. The final compose (about 23–26 s for `final`) does not change, so it remains the largest cost.

## Manual smoke test

```powershell
ffmpeg -f lavfi -i "color=c=orange:s=1080x1920:d=3" -f lavfi -i "sine=f=440:d=3" -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest test.mp4
ffprobe -v error -show_entries stream=codec_name,width,height -of compact test.mp4
```
