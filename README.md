# MiniMax-H3 video with its own soundtrack, ComfyUI on RunPod — longform fork

Fork of [Hearmeman24/comfyui-minimax](https://github.com/Hearmeman24/comfyui-minimax)
by HearmemanAI, with four ARN additions (three longform generators plus an RTX upscale utility): **ARN - MiniMax - R2V - Auto Prompt - Context
Windows 60s**, the reference-to-video workflow with a
`MiniMaxH3ContextWindows` node (362-frame windows, 56-frame overlap,
pyramid fusion, freenoise on, `split_conds_to_windows` on with five
auto-split prompt bands) between the
sigma shift and the guider, and duration preset to 60 seconds (1450
frames), from a video reference or multiple image references. That
samples a long take in overlapping windows instead of one
pass past H3's 15-second trained range, which otherwise comes out as
garbled blocks. Raise DURATION for longer takes, up to about 149
seconds (the R2V node's 3600-frame cap); write one continuous scene,
because timed cut lists do not line up across windows. Resolution is preset to **9:16 portrait, 0.98 MP, multiple 32 =
exactly 768x1344** on the ResolutionSelector (1.0 MP would give
1376x768); Motion Context Story uses the same preset and Nexus is
already fixed at 768x1344 in its panel. The live preview is 640px,
248 frames at 10fps, so the preview decoder does not try to decode
the whole take at full size. Decode is chunked (**VAEDecodeTiled**,
tile 1024/64, temporal 64/8) instead of one full-minute VAE decode,
and the sampled AV latent plus a prompt+seed `.txt` sidecar are saved
to disk — seed in every filename, shared prefix — by leaf branches
off the sampler (Motion Context AV saver; stock SaveLatent crashes
on H3's nested audio+video latent), so a decode/combine freeze
never loses the take and a leaf save failure cannot block the video
(re-decode the `.safetensors` latent instead of re-sampling). There is
deliberately **no VHS meta-batch in the Context graph**: meta batch
needs a Load Video/Images input to slice frames and auto-requeue,
which a generated nested audio+video sampler latent does not have
(VHS latent-input combine iterates a frame batch, not a nested
temporal latent, and meta-batch on the combine alone would requeue
and re-sample the whole graph). Queueing therefore stays native:
Run, change refs/direction, Run again, each film snapshotting its
own seed/settings with no auto-requeue. Meta-batch streaming lives
in the ARN RTX Upscale utility, where the input really is a file.

**Reference size / speed:** ARN Context and Motion Context Story preset `ref_image_size=match` on every ReferenceToVideo node. A pod run with 9 image references (no video) hit 191.79s/step on an RTX PRO 6000 WK under the old `max` preset combined with ReferencePack `max_reference_edge=2048` — up to 9 references at a 2048px short edge is a huge reference-token count per context window. `match` sizes references to the output frame and should cut step time drastically (verify from the first step's s/it; no step time is quoted until measured). The tradeoff is identity detail: `match` can soften small faces, text and fine detail, so reserve `max` for hero/final renders with few references (1-3) and change it on all ReferenceToVideo nodes together (7 in Context). `max_reference_edge` stays 2048 so `max` remains available; lowering it is a further lever with many refs. SageAttention is already enabled in the template (`"sage": true`) — if steps stay slow, check the ComfyUI startup log that SageAttention actually engaged instead of falling back.

Second addition: **ARN - MiniMax - Nexus Story 60s**, the H3 Motion
Context pack's all-in-one Nexus panel preset to the same recipe (Reference
mode, Story prompts written 2 ahead like Motion Context Story, 5 clips
x 328 frames, Pika turbo 8 steps) with
auto-upscale on Approve (1.5x latent upscale + refine), 48fps RIFE
smoothing, sharpen 0.35, an optional long audio track sliced per clip, and
Create movie instead of manual concatenation. The Nexus preset names the
int8 model file directly, so on fp8/nvfp4/bf16 pods pick the downloaded
model in its Model section. Everything happens in the
single panel; follow its START HERE note. Upscaling uses
Comfyui-MMH3-UltimateUpscale (bbaudio-2025, MIT, cloned into the image at
build time) and the provisioned latent upscaler + RIFE models.

Third addition: **ARN - MiniMax - R2V - Motion Context Story 60s**, the Motion
Context chain with the pack's Story node writing the prompts. Write one
story idea for the whole minute in the Story panel and its LLM plans the
film and writes each clip's prompt in turn, instead of Auto Prompt
compressing the whole story into clip 1. References still load through the
reference manager (its prompt output is unused; leave its key box blank),
and because they don't come from Load Image nodes the Story LLM may not see
them — add a ref note per reference in the Story panel. Set the Story
panel's LLM to Online service / OpenRouter with a vision-capable model;
that key is separate from the reference manager's. Story resolution
is preset to the same 16:9 768x1344 selector, decode is chunked
VAEDecodeTiled (temporal 64/8) and the live preview matches Context
(640px, 248 frames at 10fps, temporal taeh3); each clip video
filename carries its seed with a prompt+seed `.txt` sidecar beside
it, and the chain already saves each clip latent (with prompt).
Nexus needs no selector: its panel is already fixed at 768x1344
(verified in the preset), and its latent/seed/sidecar handling is
panel-internal, so no graph nodes were added there.

Both chained ARN workflows (Nexus Story and Motion Context Story) carry the
**Anti-Burn LoRA** (`h3_antiburn_universal_v1.safetensors`, Imagineer13,
~310 MB, provisioned with the H3 models) preset **OFF at strength 0.5**. It
counters saturation/contrast 'burn' building up across continuation clips,
so clip 1 must render without it: flip it on BEFORE approving clip 1 (Approve queues clip 2 immediately), leave
it on for clips 2-5, and turn it off again when resetting for a new film
(in Nexus this means clip-by-clip Approve rather than hands-off Chain).
A/B at 0.4 / 0.5 / 0.6. The live preview's tiny VAE (`taeh3.safetensors`)
is madebyollin's temporal build (22.7 MB), not the 9.8 MB 2D build upstream
provisioned; the registry floor (`min_size_mb: 20`) makes existing pods
re-download the correct file on next boot.

## Batch queueing many films

- **ARN Context Windows 60s queues natively**: press Run, change
  references/direction, press Run again. Each queued run snapshots its
  settings, like stock workflows. Best for many one-take films. Its Auto Prompt is auto-split into five time-band prompts written in ONE extra LLM call with ===BAND n=== split points and split in-graph, full delimited text shown in one BAND PROMPTS display with an editable override box that wins when filled (one per context window at 60s, references repeated per band, each band's effective prompt visible read-only in the graph; missing/empty band sections fall back to the full prompt); PROMPT BANDS toggle off restores single-prompt behaviour and the band writer does not run. The band writer is told the DURATION node's seconds in-graph and
  writes five equal fifths (300s timeout; no fallback-on-error on
  the node — Stop/Cancel aborts a hung call, then requeue, fill the
  red OVERRIDE box, or toggle bands OFF; the OVERRIDE STATUS display
  shows AUTO vs OVERRIDE ACTIVE after each Run; the BANDS STATUS
  display counts missing band sections — 0 OK, 5 = BANDS FAILED,
  all bands fell back to the identical full-film prompt, usually
  writer refusal/truncation/format drift; check raw BAND PROMPTS/
  sidecar, requeue, change only the writer model, override, or OFF). Five bands still
  fit best near 60s/five windows — toggle off at very different
  durations. Bands on means 6 ReferenceToVideo conditioning encodes per queue by default (7 with upscale enabled), expensive with a video reference. Its 1.5x
  face-safe latent upscale group is OFF by default (bypassed, native
  resolution); select the group and Ctrl+B to enable it for finals
  (audio is untouched either way).
- **ARN Nexus Story 60s does not queue that way**: Chain is driven by the
  panel clip-by-clip, so changing refs/idea/chain name mid-chain corrupts
  later clips. Instead duplicate the Nexus node — one node per film, each
  with its own chain name, references and idea — and press Chain on each.
  Each panel drives its own chain.
- **ARN RTX Upscale Video** (utility, fourth ARN workflow): load a
  finished minute-plus MP4, RTX Super Resolution 1.5x (scale widget,
  ULTRA), source audio carried over (re-encoded), CRF12. Meta Batch Manager streams
  240-frame chunks and auto-requeues, so wait for one film to finish
  before changing the input and running the next. Fast pixel-space
  upscale, faces not redrawn; RTX nodes untested on this fork's pod.
- **ARN Motion Context Story 60s does not queue**: shared chain state
  (latent files, Story plan) across the graph. One film at a time.
- **Unattended batch script** `tools/arn_batch.py` (stdlib only, untested
  on pod, `--dry-run` prints payloads): jobs JSON lists name, references
  (files already in ComfyUI input), ref notes, idea, clips and optional
  audio_track; see `tools/arn_batch_jobs.example.json`. It submits each
  Nexus clip/upscale/movie sequentially via the ComfyUI API, one chain
  folder per job, skips completed jobs on re-run. Configure the Nexus
  panel LLM once in the UI first. On the pod:
  `python3 arn_batch.py jobs.json --workflow "<ARN Nexus workflow json>"`

Deploying this fork: build a Docker image from this repo's `Dockerfile`
(the `build-image.yml` GitHub Actions workflow pushes
`ghcr.io/aaronbond/comfyui-minimax:latest`) and point your
RunPod template at that image. Do not reuse the upstream template/image:
the entrypoint syncs the template repo at boot, and this fork's
`src/start_script.sh` / `template.json` point at
`aaronbond/comfyui-minimax` (master) so a pod boots with
these workflows instead of overwriting them with upstream's. The base
image ships ComfyUI 0.48.0, above the 0.44.0 floor
`MiniMaxH3ContextWindows` needs.

MiniMax-H3 generates the picture and a 32 kHz stereo soundtrack in one pass. Dialogue, room tone,
footsteps and score come out of the same generation, so there is no separate TTS or lip-sync step.
Clips are 768p, 4 to 15 seconds, at 24 fps (longer with the Context
Windows and Motion Context R2V workflows above).

## Before you deploy

Set all of this on the template before you click Deploy, not after.

Click Edit Template and open the environment variables tab. `download_minimax_h3` defaults to true in the template itself, so you don't need to set it.
Only set it to false if you want a pod without the MiniMax H3 models and workflows. The full list is in the next section.

Match Hearmeman's published template sizing: **250 GB container disk** and a
**250 GB volume** mounted at `/workspace`. The container disk is a RunPod
template field, not something this repo can set — edit it on your template
before deploying. (The models alone need at least 110 GB of volume for the
default quantized set, 200 GB or more for full bf16, so do not shrink the
volume below that.)

If you want your own CivitAI LoRAs or checkpoints on the pod, set `civitai_token` and the ID
variables below. The steps are
[written up on my Discord](https://discord.com/channels/1359855405613715495/1536707221788950708),
and in
[this article](https://civitai.red/articles/12333/how-to-use-hearmemans-civitai-downloader-when-deploying-a-runpod-template).

Then deploy. The first boot takes 10 to 30 minutes. ComfyUI comes up while the models are still
downloading, so you can look around before it finishes. Later deploys on the same network volume
are much faster.

FYI: this template is built for CUDA 13.0 and above.

## Environment variables

| Variable | Default | What it does |
|---|---|---|
| `download_minimax_h3` | true | Downloads the models and installs the eighteen MiniMax H3 workflows: ten video workflows (including ARN R2V Context Windows 60s, ARN Nexus Story 60s, ARN R2V Motion Context Story 60s and the ARN RTX Upscale Video utility), three under `RefMod Studio` and five under `Upscaling`. Leave it on. |
| `download_minimax_image` | false | Downloads MiniMax H3 Image and installs two workflows for it, text to image and image edit, under `MiniMax H3 Image`. Follows `minimax_quant`. Works independently of `download_minimax_h3`. |
| `download_p_h3_image` | false | Downloads P-H3 Image and installs two workflows for it, text to image and image editing, under `P-H3 Image`. Works independently of `download_minimax_h3`. |
| `download_viggle_animate` | false | Downloads the pruned BF16 Viggle-Animate model, original full DMD LoRA, frozen conditioning, video VAE and RIFE 4.26 interpolation weights (`models/frame_interpolation`). No workflows ship for it, and this template does not install the Viggle node pack. Works independently of `download_minimax_h3`. |
| `minimax_quant` | int8 | Which build to download: int8, fp8, nvfp4, or bf16 (also accepted as false) for the full base. You can leave this alone. |
| `LLM_KEY` | empty | Optional fallback when the OpenRouter API Key box is blank. I2V/T2V use OpenRouter Simple: box value, then `OPENROUTER_API_KEY`, then `LLM_KEY`. R2V keeps its Reference Pack key box. |
| `civitai_token` | empty | Your CivitAI API token |
| `CIVITAI_LORAS` | empty | Comma-separated CivitAI version IDs. They go to `models/loras`. |
| `CIVITAI_CHECKPOINTS` | empty | Comma-separated CivitAI version IDs. They go to `models/checkpoints`. |
| `HF_TOKEN` | empty | Optional. Raises your Hugging Face rate limit, which makes a first boot less likely to stall. |

About `minimax_quant`: the default int8 runs natively on every GPU RunPod rents and the workflows
are already set up for it. fp8 is native on 4090, L40, H100, H200 and RTX 50xx cards and emulated
on anything older, which makes it slower there. nvfp4 downloads the same files as fp8 and only
accelerates on RTX 50xx. Set `minimax_quant` to `bf16` (or the existing `false` value) to download
the full `minimax_h3_fl2va_bf16.safetensors` and `minimax_h3_ref2va_bf16.safetensors` diffusion models
instead. The text encoder, VAEs, and bundled Turbo LoRAs stay the same. Only the profile you ask for is downloaded and the workflows are pointed
at those files for you, so you never touch a dropdown.

The template also installs the
[MiniMax H3 Latent Upscaler nodes](https://github.com/LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler),
[RES4LYF](https://github.com/ClownsharkBatwing/RES4LYF), and the
[ComfyUI Nvidia VFX nodes](https://github.com/Comfy-Org/ComfyUI_Nvidia_VFX_Nodes)
(the pack previously published as Nvidia RTX Nodes). None of the shipped workflows use RES4LYF
or the Latent Upscaler nodes until you add them yourself (the upscaler's 3D fp16 weight is still
downloaded to `models/latent_upscale_models`). Five upscaling workflows are installed under
`MiniMax H3/Upscaling`. They enlarge the draft to 2K with RTX Super Resolution, refine it with the
Pika, Sharp and IC LoRAs using the draft as the reference, then finish with 1.5x RTX Super
Resolution and 2x RTX Frame Interpolation.

The same download also fetches Comfy-Org's int8 Sol video decoder,
`minimax_h3_sol_vae_int8_convrot.safetensors` (about 1.85 GB), into `models/vae`. The bundled
workflows stay on `minimax_h3_video_vae_fp16.safetensors`, because image-to-video and RefMod still
encode with that VAE. Select the Sol file in the VAE dropdown when you want the faster decoder.
The default turbo LoRAs are the Pika 8-step HD builds: FL2VA for T2V and I2V, Ref2VA for R2V. The
latest LightX2V 8-step builds (FL2V v1.2 and Ref2V v1.1) are also downloaded as manual options.

## MiniMax H3 Image

Set `download_minimax_image` to true to add MiniMax H3 Image, the still-image model in the H3
family. One checkpoint does both text to image and image editing. Two workflows land under
`MiniMax H3 Image` in the Workflows tab, Text to Image and Image Edit, laid out like the video ones.
Both include ComfyUI's optional local prompt enhancer (Qwen3.5 9B) that needs no API key; turn it off
with the Prompt Enhancer (on/off) switch. The edit workflow uses the MiniMax Image References Manager node: add
the picture you want to change first, it becomes `<Picture 1>`, and up to eight more pictures can
ride along as references. Both start at 4 megapixels, the low end of what this model handles well.

It follows `minimax_quant`. int8, fp8 and nvfp4 all download
`minimax_h3_image_pruned_int8_convrot.safetensors` (about 21 GB), since there is no fp8 or nvfp4
build of this model. bf16 (or false) downloads the full `minimax_h3_image_pruned_bf16.safetensors`
(about 40 GB) instead. The text encoder is the same int8 Qwen3-VL file the video workflows use, so
it is downloaded once if you turn on both. The VAE is ostris's
`ostris_h3_image_vae_fp16.safetensors` (about 1.2 GB). On its own, the image download is about 57 GB
on int8 and 76 GB on bf16. With `download_minimax_h3` also on, add about 30 GB to the video sizes
above (about 49 GB on bf16).

MiniMax H3 Image has its own license, which is different from MiniMax H3's: if your annual revenue
is above 1 million USD, or you offer it as a hosted service to others, you need written permission
from MiniMax first. Read the
[license](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE) before you use it
commercially.

## Workflows on hearmemanai.com

Each stock workflow has its own page on hearmemanai.com (the four ARN additions are repo/template-only for now, not yet on the website) with setup steps, the workflow download and the
models it needs.

**MiniMax H3 video**

- [MiniMax H3 image to video · Auto Prompt](https://hearmemanai.com/comfyui-workflows/minimax-h3-image-to-video-auto-prompt/)
- [MiniMax H3 image to video](https://hearmemanai.com/comfyui-workflows/minimax-h3-image-to-video/)
- [MiniMax H3 reference to video · Auto Prompt](https://hearmemanai.com/comfyui-workflows/minimax-h3-reference-to-video-auto-prompt/)
- [MiniMax H3 text to video · Auto Prompt](https://hearmemanai.com/comfyui-workflows/minimax-h3-text-to-video-auto-prompt/)
- [MiniMax H3 text to video](https://hearmemanai.com/comfyui-workflows/minimax-h3-text-to-video/)
- [MiniMax H3 image to video · Auto Prompt + upscale](https://hearmemanai.com/comfyui-workflows/minimax-h3-image-to-video-auto-prompt-upscale/)
- [MiniMax H3 image to video + upscale](https://hearmemanai.com/comfyui-workflows/minimax-h3-image-to-video-upscale/)
- [MiniMax H3 reference to video · Auto Prompt + upscale](https://hearmemanai.com/comfyui-workflows/minimax-h3-reference-to-video-auto-prompt-upscale/)
- [MiniMax H3 text to video · Auto Prompt + upscale](https://hearmemanai.com/comfyui-workflows/minimax-h3-text-to-video-auto-prompt-upscale/)
- [MiniMax H3 text to video + upscale](https://hearmemanai.com/comfyui-workflows/minimax-h3-text-to-video-upscale/)

**MiniMax H3 RefMod and reference packs**

- [MiniMax H3 RefMod](https://hearmemanai.com/comfyui-workflows/minimax-h3-refmod/)
- [MiniMax H3 audio reference pack](https://hearmemanai.com/comfyui-workflows/minimax-h3-refmod-audio-pack/)
- [MiniMax H3 image reference pack](https://hearmemanai.com/comfyui-workflows/minimax-h3-refmod-image-pack/)
- [MiniMax H3 video reference pack](https://hearmemanai.com/comfyui-workflows/minimax-h3-refmod-video-pack/)

**MiniMax H3 Image** (set `download_minimax_image` to true to install these two)

- [MiniMax H3 Image text to image](https://hearmemanai.com/comfyui-workflows/minimax-h3-image-text-to-image/)
- [MiniMax H3 Image editing](https://hearmemanai.com/comfyui-workflows/minimax-h3-image-editing/)

**P-H3 Image** (set `download_p_h3_image` to true to install these two)

- [P-H3 Image text to image](https://hearmemanai.com/comfyui-workflows/p-h3-image-text-to-image/)
- [P-H3 Image editing with reference](https://hearmemanai.com/comfyui-workflows/p-h3-image-editing/)

## Once it is up

Click Connect, then open port 8188 for ComfyUI or port 8888 for JupyterLab. The boot log is at
`/workspace/comfyui.log`.

Open the Workflows tab in ComfyUI. Every workflow carries notes in the graph telling you what it
does and which settings matter, which is a better place to read than this page. The pod also writes
three notes into the top of that same list on first boot: Welcome, Adding Models, and
Troubleshooting. The Welcome note covers writing a prompt H3 responds to, which is most of the
difference between MiniMax's demo reels and a clip that comes out near-silent.

Six workflows can also run from BlockFlow Studio's Remote ComfyUI block, with the default int8
models: T2V Custom Prompt, I2V Custom Prompt, R2V Auto Prompt, and the Upscaling version of each.
Studio runs the versions built into the template, not edits you make in ComfyUI. Their labels live
in `.blockflow/`, not in the workflow files.

[My other templates](https://docs.google.com/spreadsheets/d/1NfbfZLzE9GIAD5B_y6xjK1IdW95c14oS1JuIG9QihL8/edit)

[All HearmemanAI RunPod templates](https://hearmemanai.com/runpod-templates/)

---

<p align="center">If this template saves you time, a ⭐ helps other people find it.</p>
