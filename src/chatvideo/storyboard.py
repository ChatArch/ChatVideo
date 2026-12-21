"""Storyboard: plan clip jobs from shots, chain shots, and compose the final film.

Two ways to make the clips of a project:

- ``keyframes`` (default): every shot is generated independently from its own
  keyframes. A shot with a first and a last frame becomes a first-last-frame
  job; when ``link_next`` is on and the next shot has a first frame, that frame
  is used as this shot's last frame, so neighbouring clips meet exactly (the
  three-images-two-segments blueprint).
- ``chain``: shots run one after another; when a clip finishes, its last frame
  becomes the next shot's first frame. Slower, but motion carries over.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from chatvideo import media
from chatvideo.jobs import JobError, JobRunner, register_file
from chatvideo.store import new_id
from chatvideo.tts import ChatVoiceTTS, TTSError

log = logging.getLogger("chatvideo.storyboard")


def plan_shot(store, project: dict[str, Any], shots: list[dict[str, Any]], index: int) -> tuple[str, list[dict[str, str]]]:
    shot = shots[index]
    inputs: list[dict[str, str]] = []
    first = shot.get("first_asset")
    last = shot.get("last_asset")
    if not last and shot.get("link_next") and index + 1 < len(shots):
        last = shots[index + 1].get("first_asset")
    if first:
        inputs.append({"asset_id": first, "role": "first_frame"})
    if first and last and last != first:
        inputs.append({"asset_id": last, "role": "last_frame"})
        return "flf2v", inputs
    if first:
        return "i2v", inputs
    return "t2v", inputs


class Storyboard:
    def __init__(self, settings, store, runner: JobRunner) -> None:
        self.settings = settings
        self.store = store
        self.runner = runner
        self.tts = ChatVoiceTTS(settings.chatvoice_url, settings.chatvoice_key)
        self._watch_lock = threading.Lock()
        self._chains: dict[str, dict[str, Any]] = {}  # project id -> chain state
        original = runner._after_success

        def hook(job, assets):
            original(job, assets)
            try:
                self._on_clip(job, assets)
            except Exception:
                log.exception("chain hook failed")

        runner._after_success = hook  # type: ignore[method-assign]

    # --------------------------------------------------------------- clips
    def generate(self, project_id: str, *, owner: str, role: str, channel: str | None = None, mode: str = "keyframes", only: list[str] | None = None, params: dict[str, Any] | None = None, redo: bool = False) -> list[dict[str, Any]]:
        project = self.store.get_project(project_id)
        if project is None:
            raise JobError("项目不存在", 404)
        shots = self.store.list_shots(project_id)
        if not shots:
            raise JobError("故事板还没有镜头")
        base = {"ratio": project["ratio"], **(params or {})}
        group = new_id("grp")
        targets = [index for index, shot in enumerate(shots) if (only is None or shot["id"] in only) and (redo or not shot.get("clip_asset"))]
        if not targets:
            raise JobError("所有镜头都已有片段；勾选“重新生成”可覆盖")
        # Check the entire board before clearing any previously selected clips.
        total = 0.0
        for step, index in enumerate(targets):
            shot = shots[index]
            capability, inputs = plan_shot(self.store, project, shots, index)
            if step and mode == "chain":
                # Its new first frame does not exist yet. Check channel support now,
                # validate the actual extracted frame when the previous shot finishes.
                has_end = shot.get("last_asset") or (shot.get("link_next") and index+1 < len(shots) and shots[index+1].get("first_asset"))
                capability = "flf2v" if has_end else "i2v"
                spec, clean = self.runner.resolve(role, capability, self._shot_params(base, project, shot), channel)
                total += spec.estimate(capability, clean)
            else:
                _, _, cost = self.runner.plan(owner=owner, role=role, capability=capability,
                    params=self._shot_params(base, project, shot), inputs=inputs, channel=channel)
                total += cost
        self.runner.check_budget(owner, total)
        if redo:
            for index in targets:
                self.store.update_shot(shots[index]["id"], clip_asset=None)
        if mode == "chain":
            self._chains[project_id] = {"owner": owner, "role": role, "channel": channel, "params": base, "group": group, "remaining": [shots[i]["id"] for i in targets]}
            return [self._start_chain_step(project_id)]
        jobs = []
        for index in targets:
            jobs.append(self._enqueue_shot(project, shots, index, owner=owner, role=role, channel=channel, base=base, group=group))
        return jobs

    @staticmethod
    def _shot_params(base, project, shot):
        prompt = " ".join(part for part in (shot.get("prompt"), project.get("style")) if part)
        return {**base, "prompt": prompt, "duration": shot.get("duration") or base.get("duration") or 5}

    def _enqueue_shot(self, project, shots, index, *, owner, role, channel, base, group) -> dict[str, Any]:
        shot = shots[index]
        capability, inputs = plan_shot(self.store, project, shots, index)
        return self.runner.enqueue(owner=owner, role=role, capability=capability,
            params=self._shot_params(base, project, shot), inputs=inputs, channel=channel,
            project_id=project["id"], shot_id=shot["id"], group_id=group)

    def _start_chain_step(self, project_id: str) -> dict[str, Any]:
        state = self._chains[project_id]
        project = self.store.get_project(project_id)
        shots = self.store.list_shots(project_id)
        shot_id = state["remaining"][0]
        index = next(i for i, shot in enumerate(shots) if shot["id"] == shot_id)
        job = self._enqueue_shot(project, shots, index, owner=state["owner"], role=state["role"], channel=state["channel"], base=state["params"], group=state["group"])
        state["current"] = job["id"]
        return job

    def _on_clip(self, job: dict[str, Any], assets: list[dict[str, Any]]) -> None:
        project_id = job.get("project_id")
        state = self._chains.get(project_id or "")
        if not state or state.get("current") != job["id"]:
            return
        clip = assets[0]
        state["remaining"].pop(0)
        if not state["remaining"]:
            self._chains.pop(project_id, None)
            return
        next_id = state["remaining"][0]
        frame_path = (self.settings.data_dir / clip["path"]).with_name("last-frame.png")
        media.last_frame(self.settings.data_dir / clip["path"], frame_path, self.settings.ffmpeg)
        frame = register_file(self.store, self.settings, frame_path, owner=job["owner"], project_id=project_id, job_id=job["id"], inputs=[clip["id"]], label="上一镜尾帧")
        self.store.update_shot(next_id, first_asset=frame["id"])
        self._start_chain_step(project_id)

    def chain_state(self, project_id: str) -> dict[str, Any] | None:
        state = self._chains.get(project_id)
        return {"remaining": list(state["remaining"]), "current": state.get("current")} if state else None

    # ------------------------------------------------------------- compose
    def compose(self, project_id: str, *, owner: str, transition: str = "fade", narration: bool = True, subtitles: bool = True, voice: str | None = None, music_asset: str | None = None) -> dict[str, Any]:
        project = self.store.get_project(project_id)
        if project is None:
            raise JobError("项目不存在", 404)
        shots = [shot for shot in self.store.list_shots(project_id) if shot.get("clip_asset")]
        if not shots:
            raise JobError("还没有选定的片段")
        params = {"transition": transition, "narration": narration, "subtitles": subtitles, "voice": voice, "music_asset": music_asset, "prompt": f"成片：{project['name']}"}
        inputs = [{"asset_id": shot["clip_asset"], "role": "video"} for shot in shots]
        job = self.store.create_job(owner=owner, capability="compose", channel="local:ffmpeg", params=params, inputs=inputs, project_id=project_id, status="running", started_at=time.time(), upstream_id="inline")
        self.runner.events.bump()
        threading.Thread(target=self._compose_job, args=(job, project, shots), daemon=True, name=f"compose-{job['id']}").start()
        return job

    def _compose_job(self, job: dict[str, Any], project: dict[str, Any], shots: list[dict[str, Any]]) -> None:
        params = job["params"]
        ff = self.settings.ffmpeg
        stamp = datetime.now().strftime("%Y-%m")
        out_dir = self.settings.data_dir / job["owner"] / stamp / job["id"]
        work = out_dir / "work"
        work.mkdir(parents=True, exist_ok=True)
        notes: list[str] = []

        def progress(value: float) -> None:
            self.store.update_job(job["id"], progress=value)
            self.runner.events.bump()

        try:
            clips = [self.settings.data_dir / self.store.get_asset(shot["clip_asset"])["path"] for shot in shots]
            durations = [media.probe(path, ff)["duration"] or float(shot.get("duration") or 5) for path, shot in zip(clips, shots)]
            joined = media.concat(clips, work / "joined.mp4", ratio=project["ratio"], transition=params.get("transition") or "cut", workdir=work, ffmpeg=ff)
            progress(0.5)
            fade = 0.5 if params.get("transition") == "fade" and media.has_filter("xfade", ff) else 0.0
            starts, cursor = [], 0.0
            for duration in durations:
                starts.append(cursor)
                cursor += duration - fade
            current = joined
            tracks: list[tuple[Path, float]] = []
            if params.get("narration") and any(shot.get("narration") for shot in shots):
                if self.tts.configured:
                    voice = params.get("voice") or "default"
                    for index, shot in enumerate(shots):
                        if shot.get("narration"):
                            try:
                                tracks.append((self.tts.synthesize(shot["narration"], voice, work / f"vo{index:02d}.mp3"), starts[index] + 0.2))
                            except TTSError as exc:
                                notes.append(f"第 {index + 1} 镜配音失败：{exc}")
                                break
                else:
                    notes.append("ChatVoice 配音未配置，跳过配音")
            if params.get("music_asset"):
                music = self.store.get_asset(params["music_asset"])
                if music:
                    tracks.append((self.settings.data_dir / music["path"], 0.0))
            if tracks:
                current = media.mix_audio(current, tracks, work / "mixed.mp4", ffmpeg=ff)
            progress(0.75)
            if params.get("subtitles") and any(shot.get("narration") for shot in shots):
                cues = [(starts[i] + 0.2, starts[i] + durations[i] - 0.2, shot["narration"]) for i, shot in enumerate(shots) if shot.get("narration")]
                srt = media.write_srt(cues, out_dir / "subtitles.srt")
                current, how = media.add_subtitles(current, srt, work / "subbed.mp4", ff)
                if how == "soft":
                    notes.append("字幕为软字幕轨（当前 ffmpeg 不能烧录）")
            final = out_dir / f"{project['name'][:40] or 'final'}.mp4".replace("/", "_")
            shutil.move(str(current), final)
            shutil.rmtree(work, ignore_errors=True)
            asset = register_file(self.store, self.settings, final, owner=job["owner"], project_id=project["id"], job_id=job["id"], inputs=[shot["clip_asset"] for shot in shots], label=f"成片 · {project['name']}", kind="final")
            self.store.update_job(job["id"], status="succeeded", progress=1.0, outputs=[asset["id"]], finished_at=time.time(), error=("；".join(notes) or None))
        except Exception as exc:
            log.exception("compose failed")
            self.store.update_job(job["id"], status="failed", error=f"[compose] {exc}"[:1000], finished_at=time.time())
        self.runner.events.bump()
