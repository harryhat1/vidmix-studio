"""Lập kế hoạch batch: tên file, thời lượng, trình tự clip ngẫu nhiên."""
from __future__ import annotations

import os
import random
import re
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from . import config, effects
from .ffmpeg_tools import MediaInfo
from .util import sanitize_filename, unique_in_set


class PlanError(Exception):
    """Lỗi khi lập kế hoạch batch (hiển thị trực tiếp cho người dùng)."""


@dataclass
class Segment:
    clip: MediaInfo
    duration: float


@dataclass
class JobSpec:
    name: str
    out_path: str
    duration: float
    music_path: str | None
    music_duration: float
    loop_music: bool
    version_index: int = 1


@dataclass
class MixJob:
    spec: JobSpec
    segments: list[Segment]
    # Trạng thái khi chạy hàng đợi
    status: str = "pending"      # pending / running / done / error / cancelled
    error: str = ""
    method_used: str = ""
    elapsed: float = 0.0
    started_at: float = 0.0
    finished_at: float = 0.0
    work_total: float = 1.0
    work_done: float = 0.0
    effects: dict = field(default_factory=effects.default_effects)   # bộ hiệu ứng riêng của video này
    motion: str = ""             # chuyển động ảnh riêng (config.VIDEO_MOTIONS); rỗng = theo cài đặt chung

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def out_path(self) -> str:
        return self.spec.out_path

    @property
    def duration(self) -> float:
        return self.spec.duration


@dataclass
class PlannedBatch:
    jobs: list[MixJob]
    usage_delta: dict[str, int] = field(default_factory=dict)


def custom_seconds(settings: dict) -> int:
    try:
        h = int(settings.get("custom_h", 0) or 0)
        m = int(settings.get("custom_m", 0) or 0)
        s = int(settings.get("custom_s", 0) or 0)
    except (TypeError, ValueError):
        raise PlanError("Thời lượng tùy chỉnh không hợp lệ.")
    return h * 3600 + m * 60 + s


def music_enabled(settings: dict) -> bool:
    return bool(settings.get("use_music", True))


def existing_stems(output_dir: str) -> set[str]:
    """Tên file (không phần mở rộng, chữ thường) đã tồn tại trong thư mục xuất."""
    out: set[str] = set()
    if output_dir and os.path.isdir(output_dir):
        try:
            for entry in os.scandir(output_dir):
                if entry.is_file():
                    stem, _ext = os.path.splitext(entry.name)
                    out.add(stem.lower())
        except OSError:
            pass
    return out


def parse_name_list(text: str) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def build_job_specs(
    settings: dict,
    tracks: list[MediaInfo],
    output_dir: str,
    reserved: set[str] | None = None,
) -> list[JobSpec]:
    """Tạo danh sách JobSpec (tên, đường dẫn xuất, thời lượng, nhạc) từ cài đặt hiện tại."""
    with_music = music_enabled(settings)
    if with_music and not tracks:
        raise PlanError("Đã bật nhạc nền nhưng chưa chọn bài nhạc nào.")
    if not output_dir:
        raise PlanError("Chưa chọn thư mục lưu video.")
    dur_mode = settings.get("duration_mode", "music") if with_music else "custom"
    custom = custom_seconds(settings)
    if dur_mode == "custom" and not (1 <= custom <= 86400):
        raise PlanError("Thời lượng tùy chỉnh phải từ 1 giây đến 24 giờ.")
    short_mode = settings.get("custom_short", "loop")
    naming = settings.get("naming_mode", "number")
    if naming == "music" and not with_music:
        raise PlanError("Cách đặt tên 'Theo tên file nhạc' cần bật nhạc nền. Hãy chọn cách đặt tên khác.")
    if naming not in config.NAMING_MODES:
        naming = "number"
    try:
        versions = int(settings.get("versions", 1) or 1)
        no_music_count = int(settings.get("no_music_count", 1) or 1)
    except (TypeError, ValueError):
        raise PlanError("Số phiên bản / số video không hợp lệ.")
    if with_music and naming != "list" and not (1 <= versions <= 100):
        raise PlanError("Số phiên bản mỗi bài phải từ 1 đến 100.")
    if not with_music and naming != "list" and not (1 <= no_music_count <= 5000):
        raise PlanError("Số video cần xuất phải từ 1 đến 5000.")

    prefix = str(settings.get("prefix", "") or "")
    suffix = str(settings.get("suffix", "") or "")
    used_lower = set(reserved or set())
    names_list = parse_name_list(settings.get("name_list", ""))

    def final_name(base: str) -> str:
        base = sanitize_filename(prefix + base + suffix)
        return unique_in_set(base, used_lower)

    def out_path(name: str) -> str:
        return os.path.join(output_dir, name + ".mp4")

    specs: list[JobSpec] = []

    def add_with_music(track: MediaInfo, base: str, version_index: int) -> None:
        if dur_mode == "music":
            duration = float(track.duration)
            loop_music = False
        else:
            duration = float(custom)
            loop_music = short_mode == "loop" and float(track.duration) < duration - 0.05
            if float(track.duration) >= duration - 0.05:
                duration = float(custom)
        name = final_name(base)
        specs.append(JobSpec(
            name=name, out_path=out_path(name), duration=round(duration, 3),
            music_path=track.path, music_duration=float(track.duration),
            loop_music=loop_music, version_index=version_index,
        ))

    def add_no_music(base: str, index: int) -> None:
        duration = float(custom)
        name = final_name(base)
        specs.append(JobSpec(
            name=name, out_path=out_path(name), duration=duration,
            music_path=None, music_duration=0.0, loop_music=False, version_index=index,
        ))

    if naming == "list":
        if not names_list:
            raise PlanError("Danh sách tên đang trống. Hãy nhập mỗi dòng một tên.")
        if with_music:
            if len(names_list) != len(tracks):
                raise PlanError(
                    f"Nhập danh sách tên: cần đúng {len(tracks)} tên cho {len(tracks)} bài nhạc đã chọn "
                    f"(hiện có {len(names_list)} dòng)."
                )
            for track, base in zip(tracks, names_list):
                add_with_music(track, base, 1)
        else:
            if len(names_list) > 5000:
                raise PlanError("Danh sách tên quá dài (tối đa 5000 dòng).")
            for i, base in enumerate(names_list, start=1):
                add_no_music(base, i)
        return specs

    if with_music:
        if naming == "music":
            for track in tracks:
                stem = Path(track.path).stem
                for v in range(1, versions + 1):
                    base = f"{stem}_{v:02d}" if versions > 1 else stem
                    add_with_music(track, base, v)
        else:  # number
            i = 0
            for track in tracks:
                for v in range(1, versions + 1):
                    i += 1
                    add_with_music(track, f"Video_{i:03d}", v)
    else:
        for i in range(1, no_music_count + 1):
            add_no_music(f"Video_{i:03d}", i)
    if len(specs) > 10000:
        raise PlanError("Batch quá lớn (tối đa 10000 video). Hãy giảm số lượng.")
    return specs


class _SequencePlanner:
    """Sinh trình tự clip cho từng video theo chế độ Normal / Smart / Unique."""

    def __init__(self, clips: list[MediaInfo], mode: str, loop: bool, avoid_adjacent: bool,
                 global_usage: dict[str, int] | None, rng: random.Random | None = None,
                 image_duration: float = config.IMAGE_DURATION_DEFAULT):
        self.clips = clips
        self.n = len(clips)
        self.mode = mode if mode in config.RANDOM_MODES else "normal"
        self.loop = loop
        self.avoid = avoid_adjacent
        self.rng = rng or random.Random()
        self.image_duration = float(image_duration)
        self.global_usage = {k: int(v) for k, v in (global_usage or {}).items()}
        self.delta: dict[str, int] = {}
        self.last: int | None = None
        # Normal: vòng xáo trộn riêng cho từng video
        self._normal_cycle: list[int] = []
        self._normal_pos = 0
        # Unique: vòng dùng cả kho trong batch
        self._unique_cycle: list[int] = []
        self._unique_pos = 0
        # Smart
        self._job_counts: dict[int, int] = {}

    # ---- tiện ích ----
    def _usage(self, idx: int) -> int:
        path = self.clips[idx].path
        return self.global_usage.get(path, 0) + self.delta.get(path, 0)

    def _mark(self, idx: int) -> None:
        path = self.clips[idx].path
        self.delta[path] = self.delta.get(path, 0) + 1
        self._job_counts[idx] = self._job_counts.get(idx, 0) + 1
        self.last = idx

    def _draw_cycle(self, cycle: list[int], pos: int) -> tuple[int, int]:
        """Rút 1 clip từ vòng đã xáo trộn, tránh lặp liền kề nếu có thể."""
        idx = cycle[pos]
        pos += 1
        if self.avoid and self.last is not None and idx == self.last and pos < len(cycle):
            cycle[pos], cycle[pos - 1] = cycle[pos - 1], cycle[pos]
            idx = cycle[pos - 1]
        elif self.avoid and self.last is not None and idx == self.last and len(cycle) > 1:
            # Đang ở cuối vòng: đổi chỗ với một phần tử khác trong phần còn lại
            j = next((k for k in range(len(cycle)) if cycle[k] != self.last), None)
            if j is not None:
                cycle[pos - 1], cycle[j] = cycle[j], cycle[pos - 1]
                idx = cycle[pos - 1]
        return idx, pos

    def _new_cycle(self) -> list[int]:
        cyc = list(range(self.n))
        self.rng.shuffle(cyc)
        if self.avoid and self.last is not None and len(cyc) > 1 and cyc[0] == self.last:
            j = next(k for k in range(1, len(cyc)) if cyc[k] != self.last)
            cyc[0], cyc[j] = cyc[j], cyc[0]
        return cyc

    # ---- chọn clip ----
    def _pick(self) -> int | None:
        if self.n == 0:
            return None
        if self.mode == "normal":
            if self._normal_pos >= len(self._normal_cycle):
                if self._normal_cycle and not self.loop:
                    return None
                self._normal_cycle = self._new_cycle()
                self._normal_pos = 0
            idx, self._normal_pos = self._draw_cycle(self._normal_cycle, self._normal_pos)
            self._mark(idx)
            return idx

        if self.mode == "unique":
            if self._unique_pos >= len(self._unique_cycle):
                if self._unique_cycle and not self.loop:
                    return None
                self._unique_cycle = self._new_cycle()
                self._unique_pos = 0
            idx, self._unique_pos = self._draw_cycle(self._unique_cycle, self._unique_pos)
            self._mark(idx)
            return idx

        # smart: không lặp -> mỗi clip chỉ dùng tối đa 1 lần trong cả batch
        if self.loop:
            eligible = list(range(self.n))
        else:
            eligible = [i for i in range(self.n) if self.delta.get(self.clips[i].path, 0) == 0]
        if not eligible:
            return None
        pool = eligible
        if self.avoid and self.last is not None:
            others = [i for i in eligible if i != self.last]
            if others:
                pool = others
        min_usage = min(self._usage(i) for i in pool)
        best = [i for i in pool if self._usage(i) == min_usage]
        idx = self.rng.choice(best)
        self._mark(idx)
        return idx

    def new_job(self) -> None:
        self._job_counts = {}
        self._normal_cycle = []
        self._normal_pos = 0

    def clip_length(self, clip: MediaInfo) -> float:
        """Thời lượng một lượt dùng clip: clip video = độ dài gốc; ảnh tĩnh = thời lượng mỗi ảnh."""
        if clip.is_image:
            return max(0.05, self.image_duration)
        return float(clip.duration)

    def plan_sequence(self, duration: float, label: str) -> list[Segment]:
        segments: list[Segment] = []
        remaining = float(duration)
        guard = 0
        max_segments = 20000
        while remaining > 0.01:
            idx = self._pick()
            if idx is None:
                raise PlanError(
                    f"Kho có {self.n} clip, không đủ thời lượng cho video '{label}' "
                    f"(còn thiếu {remaining:.1f} giây) khi tắt 'Lặp khi dùng hết kho'. "
                    "Hãy bật lặp, thêm clip hoặc giảm thời lượng."
                )
            clip = self.clips[idx]
            used = min(self.clip_length(clip), remaining)
            if used <= 0.001:
                continue
            segments.append(Segment(clip=clip, duration=used))
            remaining -= used
            guard += 1
            if guard > max_segments:
                raise PlanError(
                    f"Video '{label}' cần quá nhiều đoạn ({max_segments}+). "
                    "Hãy dùng clip dài hơn hoặc giảm thời lượng."
                )
        return segments


def pair_mode(settings: dict) -> bool:
    """Chế độ 1 nguồn + 1 bài nhạc (chỉ có nghĩa khi dùng nhạc nền)."""
    return settings.get("build_mode") == "pair" and music_enabled(settings)


def natural_key(path: str) -> list:
    """Sắp theo tên như người đọc: anh2 đứng trước anh10."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p)
            for p in re.split(r"([0-9]+)", os.path.basename(path).lower()) if p]


def in_request_order(items: list[MediaInfo], paths: list[str]) -> list[MediaInfo]:
    """File được đọc song song nên trả về lộn xộn: xếp lại đúng thứ tự người dùng thêm; trong thư mục thì theo tên."""
    norm = [os.path.normcase(os.path.abspath(p)) for p in paths]
    index = {p: i for i, p in reversed(list(enumerate(norm)))}

    def key(m: MediaInfo):
        p = os.path.normcase(os.path.abspath(m.path))
        if p in index:
            return index[p], [], []
        for i, d in enumerate(norm):
            if p.startswith(d.rstrip("\\/") + os.sep):
                return i, natural_key(os.path.dirname(p)), natural_key(p)
        return len(norm), [], natural_key(p)
    return sorted(items, key=key)


def _stem(path: str) -> str:
    return Path(path).stem.strip().lower()


def new_pair_row() -> dict:
    """motion/overlay/opacity rỗng = không chọn riêng: chuyển động lấy ngẫu nhiên, lớp phủ theo hiệu ứng chung."""
    return {"image": "", "music": "", "name": "", "motion": "", "overlay": "", "opacity": ""}


def row_motion(row: dict, settings: dict) -> tuple[str, str]:
    """(kiểu chuyển động thực tế, ghi chú) của một dòng.

    Không chọn riêng: theo kiểu chung nếu kiểu đó cụ thể, còn lại lấy ngẫu nhiên (cố định theo ảnh để
    hình xem thử, hàng đợi và video xuất ra luôn khớp nhau).
    """
    if row["motion"]:
        return row["motion"], ""
    common = settings.get("image_motion")
    if common in config.IMAGE_MOTION_KINDS:
        return common, "theo chung"
    pool = config.motion_pool(settings)
    return pool[zlib.crc32(row["image"].encode("utf-8", "replace")) % len(pool)], "ngẫu nhiên"


def row_effects(row: dict, common) -> dict:
    """Hiệu ứng chung + lớp phủ và độ đậm riêng của dòng."""
    f = effects.normalize_effects(common)
    own = row["overlay"]
    if own.startswith("file:"):
        f["overlay"], f["overlay_file"] = "custom", own[len("file:"):]
    elif own:
        f["overlay"] = own
    if row["opacity"]:
        f["overlay_opacity"] = int(row["opacity"])
    return effects.normalize_effects(f)


def spread_motions(count: int, pool: list[str], rng: random.Random | None = None) -> list[str]:
    """Chia ngẫu nhiên nhưng đều các kiểu cho count video, hai dòng liền nhau không trùng kiểu nếu có thể."""
    rng = rng or random.Random()
    out: list[str] = []
    bag: list[str] = []
    while pool and len(out) < count:
        if not bag:
            bag = rng.sample(pool, len(pool))
            if out and len(bag) > 1 and bag[-1] == out[-1]:
                bag[0], bag[-1] = bag[-1], bag[0]
        out.append(bag.pop())
    return out


def sync_pair_rows(rows: list[dict], images: list[str], music: list[str],
                   stash: dict[str, str] | None = None) -> list[dict]:
    """Cập nhật bảng cặp theo danh sách ảnh và nhạc hiện có, giữ nguyên vị trí các dòng đã xếp.

    - Nguồn bị bỏ: ô đó thành trống. Bỏ nhạc thì tên video của dòng cũng bỏ (tên thuộc về bài đó) nhưng
      được cất vào stash, thêm/tích lại đúng bài thì tên trở lại.
    - Nguồn mới: vào dòng có ảnh/nhạc trùng tên file trước, còn lại điền lần lượt từ trên xuống.
    """
    stash = stash if stash is not None else {}
    have = {"image": set(images), "music": set(music)}
    used: dict[str, set[str]] = {"image": set(), "music": set()}
    out: list[dict] = []
    for r in rows:
        row = {k: r.get(k, "") for k in new_pair_row()}
        for key in ("image", "music"):
            path = row[key]
            if path and (path not in have[key] or path in used[key]):
                if key == "music":
                    if row["name"]:
                        stash[path] = row["name"]
                    row["name"] = ""
                row[key] = ""
            elif path:
                used[key].add(path)
        if row["image"] or row["music"] or row["name"]:
            out.append(row)
    for key, other, paths in (("image", "music", images), ("music", "image", music)):
        fresh = [p for p in paths if p not in used[key]]
        by_stem = {_stem(r[other]): r for r in reversed(out) if r[other] and not r[key]}
        rest = []
        for path in fresh:
            row = by_stem.pop(_stem(path), None)
            if row is None:
                rest.append(path)
            else:
                row[key] = path
        empty = iter([r for r in out if not r[key]])
        for path in rest:
            row = next(empty, None)
            if row is None:
                row = new_pair_row()
                out.append(row)
            row[key] = path
    for row in out:
        if row["music"] in stash:
            name = stash.pop(row["music"])
            row["name"] = row["name"] or name
    return out


def name_key(text: str) -> str:
    """Chuẩn hóa tên để so khớp: bỏ đuôi file, khác biệt hoa/thường, dấu cách thừa, '_' và ký tự Windows cấm."""
    t = unicodedata.normalize("NFC", str(text))
    stem, ext = os.path.splitext(t)
    if ext.lower() in config.IMAGE_EXTS | config.VIDEO_EXTS | config.AUDIO_EXTS:
        t = stem
    return " ".join(re.sub(r'[_<>:"/\\|?*]+', " ", t).split()).casefold().rstrip(". ")


def sort_pair_rows(rows: list[dict], touched: bool) -> list[dict]:
    """Xếp bảng theo tên ảnh (1, 2, 10…).

    Chưa ai sửa gì trong bảng: ghép lại từ đầu, ảnh theo tên và nhạc theo tên, trùng tên đi với nhau.
    Đã đổi cặp, đặt tên hoặc chọn riêng: chỉ dời nguyên cả dòng để không làm lệch những gì đã chọn.
    """
    own = touched or any(r["name"] or r["motion"] or r["overlay"] or r["opacity"] for r in rows)
    if not own:
        rows = sync_pair_rows([], sorted((r["image"] for r in rows if r["image"]), key=natural_key),
                              sorted((r["music"] for r in rows if r["music"]), key=natural_key))
    return sorted(rows, key=lambda r: (not (r["image"] or r["music"]), natural_key(r["image"] or r["music"])))


def assign_names(rows: list[dict], names: list[str]) -> tuple[list[dict], int, list[str]]:
    """Đưa từng tên vào dòng có ảnh hoặc nhạc trùng tên; trả về (bảng mới, số tên khớp, các tên không khớp)."""
    rows = [dict(r) for r in rows]
    by_key: dict[str, list[dict]] = {}
    for field_name in ("image", "music"):
        for r in rows:
            if r[field_name]:
                by_key.setdefault(name_key(os.path.basename(r[field_name])), []).append(r)
    done: set[int] = set()
    left: list[str] = []
    for name in names:
        if not name:
            continue
        row = next((r for r in by_key.get(name_key(name), []) if id(r) not in done), None)
        if row is None:
            left.append(name)
        else:
            row["name"] = name
            done.add(id(row))
    return rows, len(done), left


def move_rows(rows: list[dict], picked: list[int], target: int) -> tuple[list[dict], int]:
    """Chuyển các dòng picked tới trước vị trí target; trả về (bảng mới, vị trí dòng đầu tiên sau khi chuyển)."""
    chosen = [rows[i] for i in picked]
    marks = set(picked)
    before = [r for i, r in enumerate(rows) if i < target and i not in marks]
    after = [r for i, r in enumerate(rows) if i >= target and i not in marks]
    return before + chosen + after, len(before)


def pair_name_problems(rows: list[dict]) -> dict[int, str]:
    """Dòng có tên cần xem lại: {vị trí: lý do}. Chưa đặt tên nào thì không tính là lỗi (dùng tên nhạc)."""
    active = [i for i, r in enumerate(rows) if r["image"] and r["music"]]
    out: dict[int, str] = {}
    if not any(r["name"] for r in rows):
        return out
    seen: dict[str, int] = {}
    for i in active:
        name = rows[i]["name"]
        if not name:
            out[i] = "Dòng này chưa có tên"
            continue
        key = sanitize_filename(name).lower()
        if key in seen:
            out[i] = f"Trùng tên với dòng {seen[key] + 1}"
            out.setdefault(seen[key], f"Trùng tên với dòng {i + 1}")
        else:
            seen[key] = i
    return out


def plan_pairs(specs: list[JobSpec], pairs: list[tuple[MediaInfo, MediaInfo]], settings: dict) -> PlannedBatch:
    """Mỗi video chỉ dùng một nguồn: ảnh hiện suốt bài, clip ngắn hơn bài thì tự lặp lại."""
    if len(specs) != len(pairs):
        raise PlanError("Số video và số cặp ảnh – nhạc không khớp. Hãy lập lại hàng đợi.")
    jobs: list[MixJob] = []
    usage: dict[str, int] = {}
    for spec, (clip, _track) in zip(specs, pairs):
        segments: list[Segment] = []
        remaining = float(spec.duration)
        if clip.is_image:
            segments.append(Segment(clip=clip, duration=remaining))
        else:
            if clip.duration < 0.1 or remaining / clip.duration > 20000:
                raise PlanError(f"Clip '{os.path.basename(clip.path)}' quá ngắn để lặp hết video '{spec.name}'.")
            while remaining > 0.01:
                used = min(float(clip.duration), remaining)
                segments.append(Segment(clip=clip, duration=used))
                remaining -= used
        usage[clip.path] = usage.get(clip.path, 0) + len(segments)
        jobs.append(MixJob(spec=spec, segments=segments, work_total=max(spec.duration, 0.001),
                           effects=effects.normalize_effects(settings.get("effects"))))
    return PlannedBatch(jobs=jobs, usage_delta=usage)


def plan_batch(
    specs: list[JobSpec],
    clips: list[MediaInfo],
    settings: dict,
    usage_counts: dict[str, int] | None = None,
    rng: random.Random | None = None,
) -> PlannedBatch:
    """Lập trình tự clip cho từng JobSpec."""
    if not clips:
        raise PlanError("Chưa có clip nguồn hợp lệ. Hãy thêm video vào kho.")
    if not specs:
        raise PlanError("Không có video nào để xuất.")
    mode = settings.get("random_mode", "normal")
    loop = bool(settings.get("loop_when_empty", True))
    avoid = bool(settings.get("avoid_adjacent", True))
    try:
        img_dur = float(settings.get("image_duration", config.IMAGE_DURATION_DEFAULT))
    except (TypeError, ValueError):
        img_dur = config.IMAGE_DURATION_DEFAULT
    if img_dur != img_dur:
        img_dur = config.IMAGE_DURATION_DEFAULT
    img_dur = max(config.IMAGE_DURATION_MIN, min(config.IMAGE_DURATION_MAX, img_dur))
    fx = effects.normalize_effects(settings.get("effects"))
    seq = _SequencePlanner(clips, mode, loop, avoid, usage_counts if settings.get("save_usage") else None, rng,
                           image_duration=img_dur)
    jobs: list[MixJob] = []
    for spec in specs:
        seq.new_job()
        try:
            segments = seq.plan_sequence(spec.duration, spec.name)
        except PlanError as e:
            raise PlanError(str(e))
        work = sum(s.duration for s in segments)
        jobs.append(MixJob(spec=spec, segments=segments, work_total=max(work, 0.001),
                           effects=effects.normalize_effects(fx)))
    return PlannedBatch(jobs=jobs, usage_delta=seq.delta)
