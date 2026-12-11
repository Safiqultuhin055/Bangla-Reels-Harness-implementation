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
| 3. Clips | Per scene: the still image is scaled and cropped to 1.5× the output size, then a **Ken Burns** move is applied with `zoompan`. `camera_direction` keywords choose the move: *zoom in*, *zoom out*, *pan left/right*, *tilt up*, *static*. Encoded with libx264 at high quality. |
| 4. Compose | `xfade` transitions (from scene `transition`: fade, dissolve, fadeblack, slideleft/right, wipeup; default 0.5 s, and clips are lengthened so the total stays exact). Then `ass` burns in the subtitles. Optional music is looped, trimmed, faded and **side-chain ducked** under the narration, then passed through `alimiter`. Output is H.264 High yuv420p plus AAC 48 kHz with `+faststart`. |
| 5. Validate | Final Video QA: ffprobe checks codecs, resolution, 9:16, duration, and audio presence and loudness; a full decode looks for errors; scene order and subtitle cues are checked. |

To avoid escaping problems with Windows drive letters in filter graphs, FFmpeg runs with its working directory set to the render's work folder, and the subtitle file is referenced by a relative name.

## Quality presets

| Preset | Resolution | FPS | x264 | Measured on target PC |
|---|---|---|---|---|
| `preview` | 540×960 | 24 | veryfast, CRF 28, AAC 128k | ~15–18 s render for 60 s of video (clips ~5 s, compose ~10 s) |
| `final` | 1080×1920 | 30 | medium, CRF 20, AAC 192k | ~78–92 s render (clips ~28–39 s, compose ~49–51 s); ~17 MB output |

The render's own stage timings (narration mix, each scene clip, final compose) are stored with every render; see **Overview → Time breakdown** or `GET /projects/{id}/timings`.

Choose the default in **Settings → Default render quality**, or per render in the UI or API (`{"quality": "preview"}`).

## Manual smoke test

```powershell
ffmpeg -f lavfi -i "color=c=orange:s=1080x1920:d=3" -f lavfi -i "sine=f=440:d=3" -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest test.mp4
ffprobe -v error -show_entries stream=codec_name,width,height -of compact test.mp4
```
