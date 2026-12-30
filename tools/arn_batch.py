#!/usr/bin/env python3
"""ARN batch queue: many 1-minute Nexus Story films, unattended.

UNTESTED ON POD (shipped with --dry-run; first real run is the test).

Each job in the jobs JSON becomes one Nexus chain (its own chain folder,
so latents/story never collide): clips are submitted one at a time through
ComfyUI's /prompt API, each followed by its upscale, then Create movie.
The script waits for each submission to finish before sending the next, so
chains never queue on top of each other. Completed jobs are recorded in a
state file beside the jobs file and skipped on re-run (--force redoes;
a job interrupted mid-chain is redone from clip 1 in the same chain
folder). The Anti-Burn LoRA stays OFF for the whole batch: there is no
clip-1 Approve moment to flip it on, same as hands-off Nexus Chain.

Prerequisites on the pod:
  * ComfyUI running (default http://127.0.0.1:8188).
  * The Nexus panel LLM configured ONCE in the UI (Online service /
    OpenRouter, vision model, key). It is stored server-side in Nexus
    prefs; this script does not carry keys.
  * Reference files (and optional audio track) already in ComfyUI's
    input folder. Jobs name them by filename only.
  * The ARN Nexus workflow JSON to take preset state from (--workflow).

Usage:
  python3 arn_batch.py jobs.json --dry-run
  python3 arn_batch.py jobs.json
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}


def http_json(url, payload=None, timeout=30):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def load_base_state(workflow_path):
    doc = json.load(open(workflow_path))
    for node in doc.get("nodes", []):
        if node.get("type") == "MiniMaxH3MotionContextNexus":
            ui = json.loads(node["widgets_values"][0])
            return ui["execState"]
    raise SystemExit(f"no Nexus node in {workflow_path}")


def classify(refs, notes):
    images, videos, audios = [], [], []
    for i, name in enumerate(refs):
        ext = os.path.splitext(name)[1].lower()
        row = {"name": name, "enabled": True}
        note = None
        if isinstance(notes, dict):
            note = notes.get(name)
        elif isinstance(notes, list) and i < len(notes):
            note = notes[i]
        if note:
            row["note"] = note
        if ext in IMAGE_EXT:
            images.append(row)
        elif ext in VIDEO_EXT:
            row["use_audio"] = True
            videos.append(row)
        elif ext in AUDIO_EXT:
            audios.append(row)
        else:
            raise SystemExit(f"unknown reference type: {name}")
    if len(images) > 9 or len(videos) > 3 or len(audios) > 3:
        raise SystemExit("reference caps: 9 images, 3 videos, 3 audios")
    return images, videos, audios


def job_state(base, job):
    st = json.loads(json.dumps(base))  # deep copy
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", job["name"]).strip("_")
    if not name:
        raise SystemExit("job needs a name")
    clips = int(job.get("clips", 5))
    if clips < 1:
        raise SystemExit(f"job {job.get('name')}: clips must be >= 1")
    images, videos, audios = classify(job.get("references", []),
                                       job.get("ref_notes"))
    st.update({
        "chain_folder": f"arn_{name}",
        "token_budget": int(job.get("token_budget", 74752)),
        "clip_index": 1,
        "segments": clips,
        "ref_images": images,
        "ref_videos": videos,
        "ref_audios": audios,
        "song": job.get("audio_track", "") or "",
        "song_start": float(job.get("audio_start", 0) or 0),
        "song_end": 0,
        "user_prompt": "",
    })
    story = dict(st.get("story") or {})
    story.update({"idea": job["idea"], "dialogue": job.get("dialogue", ""),
                  "clips": clips})
    st["story"] = story
    if job.get("frames"):
        st["frames"] = int(job["frames"])
    return st, clips


def payload(state, kind, clip=None):
    job = {"kind": kind}
    if clip is not None:
        job["clip"] = clip
    ui = {"version": 1, "io_id": "", "job": job, "queued_by": None,
          "execState": state}
    return {"prompt": {"2": {"class_type": "MiniMaxH3MotionContextNexus",
                             "inputs": {"nexus_ui": json.dumps(ui)}}},
            "client_id": "arn-batch"}


def submit_and_wait(server, body, label, poll=10):
    res = http_json(server + "/prompt", body)
    pid = res.get("prompt_id")
    if not pid:
        raise SystemExit(f"{label}: no prompt_id in {res}")
    print(f"  {label}: queued {pid}", flush=True)
    while True:
        time.sleep(poll)
        hist = http_json(f"{server}/history/{pid}")
        if pid in hist:
            status = hist[pid].get("status", {})
            if status.get("status_str") == "error":
                raise SystemExit(f"{label}: ComfyUI error {status}")
            print(f"  {label}: done", flush=True)
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs")
    ap.add_argument("--server", default="http://127.0.0.1:8188")
    ap.add_argument("--workflow", default=None,
                    help="ARN Nexus workflow JSON for preset state")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="redo jobs already marked complete")
    ap.add_argument("--no-upscale", action="store_true",
                    help="skip per-clip upscale and movie (clips only)")
    args = ap.parse_args()

    workflow = args.workflow
    if not workflow:
        for cand in (
            "workflows/MiniMax H3/ARN - MiniMax - Nexus Story 60s.json",
            "/workspace/ComfyUI/user/default/workflows/MiniMax H3/ARN - MiniMax - Nexus Story 60s.json",
            "/workspace/ComfyUI/user/default/workflows/ARN - MiniMax - Nexus Story 60s.json",
            os.path.expanduser("~/ARN - MiniMax - Nexus Story 60s.json"),
        ):
            if os.path.exists(cand):
                workflow = cand
                break
    if not workflow or not os.path.exists(workflow):
        raise SystemExit("pass --workflow <ARN Nexus workflow json>")
    base = load_base_state(workflow)

    jobs = json.load(open(args.jobs))
    if isinstance(jobs, dict):
        jobs = jobs.get("jobs", [])
    state_path = os.path.splitext(args.jobs)[0] + ".state.json"
    done = {}
    if os.path.exists(state_path):
        done = json.load(open(state_path))

    seen = set()
    for job in jobs:
        name = job["name"]
        key = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
        if key in seen:
            raise SystemExit(f"duplicate/colliding job name: {name}")
        seen.add(key)
        if done.get(name) == "complete" and not args.force:
            print(f"skip {name} (complete; --force redoes)")
            continue
        state, clips = job_state(base, job)
        print(f"job {name}: {clips} clips, chain {state['chain_folder']}, "
              f"refs {len(state['ref_images'])}i/{len(state['ref_videos'])}v/"
              f"{len(state['ref_audios'])}a, audio_track={state['song'] or '-'}")
        steps = []
        for i in range(1, clips + 1):
            steps.append(("clip", i))
            if not args.no_upscale:
                steps.append(("upscale", i))
        if not args.no_upscale:
            steps.append(("movie", None))
        for kind, clip in steps:
            st = json.loads(json.dumps(state))
            if clip:
                st["clip_index"] = clip
            body = payload(st, kind, clip)
            label = f"{name} {kind}" + (f" {clip}" if clip else "")
            if args.dry_run:
                ui = json.loads(body["prompt"]["2"]["inputs"]["nexus_ui"])
                print(f"  DRY {label}: job={ui['job']} "
                      f"chain={ui['execState']['chain_folder']} "
                      f"story_clips={ui['execState']['story']['clips']} "
                      f"idea={ui['execState']['story']['idea'][:60]!r}")
            else:
                submit_and_wait(args.server, body, label)
        if not args.dry_run:
            done[name] = "complete"
            json.dump(done, open(state_path, "w"), indent=2)
            print(f"job {name}: complete, movie in output/Nexus/{state['chain_folder']}/")
    print("all jobs done" if not args.dry_run else "dry run only, nothing submitted")


if __name__ == "__main__":
    main()
