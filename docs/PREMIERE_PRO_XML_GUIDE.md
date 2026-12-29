# Premiere Pro FCP7 XML Import Guide

CutSense AI exports frame-accurate **Final Cut Pro 7 XML (`<!DOCTYPE xmeml>`, `<xmeml version="4">`)** sequences verified with **Adobe Premiere Pro 26.0**.

## Step-by-Step Import Workflow

1. Finish reviewing your cuts in the CutSense AI **Timeline Editor** and click **Save Decisions** (if you have unsaved edits).
2. Click **Export** in the editor header to open the Export screen.
3. Click **Export Premiere Pro XML (.xml)**, then click **Download .xml** (files are also saved locally inside `exports/<project_id>/<project_name>_cutsense.xml`).
4. In **Adobe Premiere Pro**:
   - Open your project (or create a new one).
   - Go to **File → Import...** (`Ctrl+I`).
   - Select the downloaded `*_cutsense.xml` file.
   - Open the newly imported sequence in your Project Bin.

> **Tip:** CutSense AI references your local copied source video inside `projects/<project_id>/source/`. Do **not** delete or move that folder until you finish editing or relink media in Premiere Pro.

## How Cut Decisions Map to Premiere Pro

| CutSense Decision | Exported XML Behavior |
| --- | --- |
| `KEEP` | Included on the timeline in chronological order with linked video and audio clips. |
| `DELETE` | Removed from the exported sequence completely (zero gap left behind). |
| `REVIEW` | Included on the timeline **and** marked with both a **sequence-level `<marker>`** and a **clip-level `<marker>`** containing `REVIEW: <reason>` and the transcript/note so you can jump straight to uncertain moments. |

## Technical Details of the Generated XML

- **Contiguous integer frame math:** Uses integer `start`, `end`, `in`, and `out` frame indices (`seq_end = seq_start + (out - in)`) to prevent floating-point drift across many cuts.
- **Frame-rate mapping:**
  - NTSC rates: `23.976` → `timebase=24, ntsc=TRUE`, `29.97` → `timebase=30, ntsc=TRUE`, `59.94` → `timebase=60, ntsc=TRUE`.
  - Integer rates: `24`, `25`, `30`, `50`, `60` → matching integer `timebase`, `ntsc=FALSE`.
  - Non-standard rates fall back to rounded integer `timebase` (`ntsc=FALSE`) with an export warning.
- **Single master clip (`<file id="file-1">`):** Defines the full `<file id="file-1">` block **once** on the first video `<clipitem>` and references `<file id="file-1"/>` on every subsequent video and audio clip. This prevents duplicate master clips in your Premiere Pro Project Bin.
- **Locked video & audio links:** Every clip emits `<link>` elements connecting Video Track 1 with Audio Track 1 (mono) or Audio Tracks 1 & 2 (stereo; >2 channels are clamped to 2 stereo tracks with a warning).
- **Windows path encoding:** Paths such as `C:\Users\Name\CutSense AI\projects\...\My Clip.mp4` are encoded as `file://localhost/C%3a/Users/Name/CutSense%20AI/projects/.../My%20Clip.mp4` with forward slashes and URL-encoded spaces/special characters.

## Variable Frame Rate (VFR) Footage

Phone and screen-recorded videos often use **Variable Frame Rate (VFR)**. When FFprobe detects a noticeable difference (`> 0.5 fps`) between `r_frame_rate` and `avg_frame_rate`, CutSense AI displays a VFR warning on both the Home and Export screens.

- Premiere Pro can drift in audio/video sync on VFR sources after XML cut assembly.
- **Recommendation:** If you see sync drift on a VFR recording, convert the source video to Constant Frame Rate (CFR) before uploading to CutSense AI, or verify sync using CutSense AI's re-encoded MP4 export option.

## Common Import Tips

- **Review markers:** Open **Window → Markers** in Premiere Pro to step through every `REVIEW:` segment quickly and trim or delete as needed.
- **Media offline dialog:** If you moved the `CutSense AI` folder after exporting XML, choose **Locate...** in Premiere Pro and point it to the video inside `projects/<project_id>/source/`.
- **All segments deleted:** CutSense AI blocks XML export (HTTP `400`) if every segment is marked `DELETE` — switch at least one segment back to `KEEP` or `REVIEW` first.
- **Keep original untouched:** XML editing is non-destructive; neither your original video nor the copied file in `projects/` is modified.
