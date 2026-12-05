#!/usr/bin/env python3
"""The posting queue for the TikTok channel.

Every finished clip has a note in Videos/ whose top block says whether it has
been posted or scheduled. This tool reads and updates those notes so that each
run can ask "what goes up next, and when?" and record the result.

  python3 tools/queue.py list                      what is waiting, and what is scheduled
  python3 tools/queue.py next                      the next clip plus the time slot to schedule it in, as JSON
  python3 tools/queue.py scheduled NOTE URL "YYYY-MM-DD HH:MM"   record a clip scheduled in TikTok
  python3 tools/queue.py posted NOTE URL [STATUS]  record a clip posted straight away
  python3 tools/queue.py skip NOTE REASON          take a clip out of the queue
  python3 tools/queue.py today                     how many are posted or scheduled for today, by streamer
  python3 tools/queue.py plan                      how many more clips the day being filled still needs
  python3 tools/queue.py used LINK [LINK ...]      say for each clip link whether it is free, already used or already rejected
  python3 tools/queue.py reject LINK REASON        remember a clip that failed the screening, so it is not looked at again
"""
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / "Videos"
LOG = ROOT / "Log.md"
REJECTED = ROOT / "rejected.txt"

DAILY_LIMIT = 20
# Streamers posted every day, and how many of each (the user's plan, 2026-11-29).
CAPS = {"N3on": 6, "Jynxzi": 6, "IShowSpeed": 4}
OTHER_CAP = 3       # at most this many a day from any one other streamer
OTHER_TOTAL = 10    # all other streamers together, per day: they fill what the three above
                    # cannot (the user's instruction on 2026-11-30); it was 4 before
# The 20 posting times of a day, 45 minutes apart.
# Overnight times were added on 2026-12-05 (the owner's instruction), so a clip
# made late in the evening does not wait for 8:30 the next morning. The day still
# holds at most DAILY_LIMIT posts; a clip takes the earliest free time.
SLOTS = ["00:15", "01:30", "02:45", "04:00", "05:15", "06:30", "07:30", "08:30", "09:15", "10:00", "10:45", "11:30", "12:15", "13:00", "13:45",
         "14:30", "15:15", "16:00", "16:45", "17:30", "18:15", "19:00", "19:45",
         "20:30", "21:15", "22:00", "22:45", "23:30"]
# Marathon mode (the owner's instruction, 2026-12-05): while marathon.txt exists in
# the repository root, the four streamers of the joint stream come first and
# everyone else only fills what they leave empty. Delete marathon.txt to go back to the normal plan.
# It ends by itself: from MARATHON_END on, the normal plan is back even if the
# file is still there (the owner asked on 2026-12-05 for one week).
MARATHON_END = datetime.date(2026, 12, 12)
if (ROOT / "marathon.txt").exists() and datetime.date.today() < MARATHON_END:
    CAPS = {"Jynxzi": 8, "StableRonaldo": 8, "LosPollosTV": 8, "Joe Bartolozzi": 8}
    # Everyone else (N3on and IShowSpeed included) only fills the slots the
    # marathon leaves empty: up to 3 a day each, 10 a day together.
    OTHER_CAP = 3
    OTHER_TOTAL = 10
LEAD_MINUTES = 25   # TikTok needs a scheduled time at least 15 minutes ahead


def clip_key(link):
    """The part of a clip link that names the clip, whatever form the link has."""
    return str(link).split("?")[0].rstrip("/").split("/")[-1]


def used_by(link):
    """Where this clip was used or rejected before, or an empty string."""
    key = clip_key(link)
    if not key:
        return ""
    for path in sorted(NOTES.glob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("source:") and key in line:
                return path.name
    if REJECTED.exists():
        for line in REJECTED.read_text(encoding="utf-8").splitlines():
            if key in line:
                return "rejected before: " + line.split("|")[-1].strip()
    return ""


def read_note(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    fields = {}
    if match:
        for line in match.group(1).splitlines():
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip().strip('"')
    caption = ""
    section = re.search(r"## TikTok caption\n(.*?)(?:\n## |\Z)", text, re.S)
    if section:
        caption = " ".join(section.group(1).split())
    words = caption.split()
    tags = [w.lstrip("#") for w in words if w.startswith("#")]
    body = " ".join(w for w in words if not w.startswith("#"))
    title = re.search(r"^# (.+)$", text, re.M)
    return {
        "note": str(path),
        "file": str(ROOT / fields.get("file", "")),
        "streamer": fields.get("streamer", ""),
        "source": fields.get("source", ""),
        "status": fields.get("status", ""),
        "posted": fields.get("tiktok_posted", "false") == "true",
        "posted_on": fields.get("posted_on", ""),
        "posted_at": fields.get("posted_at", ""),
        "on_screen_text": title.group(1) if title else "",
        "caption": body,
        "hashtags": tags,
    }


def all_notes():
    return [read_note(p) for p in sorted(NOTES.glob("*.md"), key=lambda p: p.stat().st_mtime)]


def waiting():
    return [n for n in all_notes()
            if not n["posted"] and n["status"] == "ready" and Path(n["file"]).is_file()]


def posted_on(day):
    """Clips posted on, or scheduled for, the given day (a date)."""
    return [n for n in all_notes() if n["posted"] and n["posted_on"] == day.isoformat()]


def last_streamer():
    done = [n for n in all_notes() if n["posted"]]
    if not done:
        return ""
    done.sort(key=lambda n: n["posted_at"] or n["posted_on"])
    return done[-1]["streamer"]


def free_slot():
    """The next posting time that is far enough ahead and not taken yet."""
    now = datetime.datetime.now()
    earliest = now + datetime.timedelta(minutes=LEAD_MINUTES)
    taken = {n["posted_at"] for n in all_notes() if n["posted"]}
    for offset in range(0, 4):
        day = now.date() + datetime.timedelta(days=offset)
        if len(posted_on(day)) >= DAILY_LIMIT:
            continue
        for slot in SLOTS:
            hour, minute = (int(part) for part in slot.split(":"))
            when = datetime.datetime.combine(day, datetime.time(hour, minute))
            if when >= earliest and when.strftime("%Y-%m-%dT%H:%M") not in taken:
                return when
    return None


def counts_for(day):
    counts = {}
    for clip in posted_on(day):
        counts[clip["streamer"]] = counts.get(clip["streamer"], 0) + 1
    return counts


def pick_for(day):
    """Choose which waiting clip should go out on the given day."""
    done = posted_on(day)
    if len(done) >= DAILY_LIMIT:
        return None, f"daily limit of {DAILY_LIMIT} reached for {day}"
    ready = waiting()
    if not ready:
        return None, "nothing is waiting to be posted"
    previous = last_streamer()
    counts = counts_for(day)
    others_done = sum(n for name, n in counts.items() if name not in CAPS)

    def allowed(clip):
        name = clip["streamer"]
        if counts.get(name, 0) >= CAPS.get(name, OTHER_CAP):
            return False
        return name in CAPS or others_done < OTHER_TOTAL

    under = [c for c in ready if allowed(c)]
    # The every-day streamers must get their slots: once the slots left that
    # day are only enough for their waiting clips, post nothing else.
    slots_left = DAILY_LIMIT - len(done)
    core = [c for c in under if c["streamer"] in CAPS]
    core_needed = 0
    for name, cap in CAPS.items():
        have = sum(1 for c in core if c["streamer"] == name)
        core_needed += min(have, cap - counts.get(name, 0))
    if core and slots_left <= core_needed:
        under = core
    # Mix the streamers up: avoid two in a row from the same one when possible.
    for pool in (under, ready):
        for clip in pool:
            if clip["streamer"] != previous:
                return clip, ""
        if pool:
            return pool[0], ""
    return ready[0], ""


def set_fields(path, updates, posted_line=None):
    text = path.read_text(encoding="utf-8")
    head, rest = re.match(r"(---\n.*?\n---\n)(.*)", text, re.S).groups()
    lines = head.strip().splitlines()[1:-1]
    kept = [line for line in lines if line.partition(":")[0].strip() not in updates]
    kept += [f"{key}: {value}" for key, value in updates.items()]
    text = "---\n" + "\n".join(kept) + "\n---\n" + rest
    if posted_line:
        text = text.replace("## Posted\n- [ ] TikTok\n", "## Posted\n" + posted_line + "\n")
    path.write_text(text, encoding="utf-8")


def add_to_log(line):
    today = datetime.date.today().isoformat()
    text = LOG.read_text(encoding="utf-8") if LOG.exists() else "# Log\n"
    heading = f"## {today}"
    if heading not in text:
        text = text.rstrip("\n") + f"\n\n{heading}\n"
    LOG.write_text(text.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")


def record(path, url, when, status, scheduled):
    clip = read_note(path)
    stamp = f"{when:%Y-%m-%d %H:%M}"
    word = "scheduled for" if scheduled else "posted"
    line = f"- [x] TikTok, {word} {stamp}: {url}" + (f"\n  - {status}" if status else "")
    set_fields(path, {
        "status": "scheduled" if scheduled else "posted",
        "tiktok_posted": "true", "tiktok_url": f'"{url}"',
        "posted_on": f"{when:%Y-%m-%d}", "posted_at": f'"{when:%Y-%m-%dT%H:%M}"',
    }, line)
    add_to_log(f"- {word.capitalize()} {stamp} ({clip['streamer']}): {clip['on_screen_text']} {url}"
               + (f" ({status})" if status else ""))


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "list"
    now = datetime.datetime.now()
    if command == "list":
        ready = waiting()
        print(f"{len(ready)} waiting to be scheduled or posted:")
        for clip in ready:
            print(f"- {clip['streamer']}: {clip['on_screen_text']}  ({Path(clip['file']).name})")
        upcoming = sorted((n for n in all_notes() if n["posted"]
                           and n["posted_at"] > now.strftime("%Y-%m-%dT%H:%M")),
                          key=lambda n: n["posted_at"])
        print(f"{len(upcoming)} scheduled and not out yet:")
        for clip in upcoming:
            print(f"- {clip['posted_at'].replace('T', ' ')}  {clip['streamer']}: {clip['on_screen_text']}")
    elif command == "next":
        slot = free_slot()
        if slot is None:
            print(json.dumps({"none": "no free posting time in the next few days"}))
            return
        clip, reason = pick_for(slot.date())
        if not clip:
            print(json.dumps({"none": reason}))
            return
        clip["schedule_date"] = f"{slot:%Y-%m-%d}"
        clip["schedule_time"] = f"{slot:%H:%M}"
        print(json.dumps(clip, ensure_ascii=False, indent=2))
    elif command == "today":
        counts = counts_for(now.date())
        print(json.dumps({"posted_or_scheduled_today": sum(counts.values()),
                          "by_streamer": counts, "waiting": len(waiting())}, ensure_ascii=False))
    elif command == "plan":
        # The day being filled is the day of the next free posting time.
        slot = free_slot()
        day = slot.date() if slot else now.date()
        have = counts_for(day)
        for clip in waiting():
            have[clip["streamer"]] = have.get(clip["streamer"], 0) + 1
        left = max(0, DAILY_LIMIT - sum(have.values()))
        need = {name: min(left, max(0, cap - have.get(name, 0))) for name, cap in CAPS.items()}
        others = sum(n for name, n in have.items() if name not in CAPS)
        need["others (Kai Cenat, Lacy, Marlon and their group, Rakai, Clover Boys, trending)"] = \
            min(left, max(0, OTHER_TOTAL - others))
        print(json.dumps({"day_being_filled": day.isoformat(), "slots_left_that_day": left,
                          "still_needed": need,
                          "have_posted_scheduled_or_waiting": have,
                          "max_per_other_streamer": OTHER_CAP}, ensure_ascii=False, indent=2))
    elif command == "scheduled" and len(sys.argv) >= 5:
        when = datetime.datetime.strptime(sys.argv[4], "%Y-%m-%d %H:%M")
        record(Path(sys.argv[2]), sys.argv[3], when, "", True)
        print("recorded as scheduled")
    elif command == "posted" and len(sys.argv) >= 4:
        record(Path(sys.argv[2]), sys.argv[3], now, sys.argv[4] if len(sys.argv) > 4 else "", False)
        print("recorded")
    elif command == "skip" and len(sys.argv) >= 4:
        path, reason = Path(sys.argv[2]), sys.argv[3]
        clip = read_note(path)
        set_fields(path, {"status": "skipped", "skip_reason": f'"{reason}"'})
        add_to_log(f"- Skipped ({clip['streamer']}): {clip['on_screen_text']}. Reason: {reason}")
        print("skipped")
    elif command == "used" and len(sys.argv) >= 3:
        for link in sys.argv[2:]:
            hit = used_by(link)
            print(("USED  " + link + "  <- " + hit) if hit else ("free  " + link))
    elif command == "reject" and len(sys.argv) >= 4:
        link, reason = sys.argv[2], " ".join(sys.argv[3].split())
        if not used_by(link):
            with REJECTED.open("a", encoding="utf-8") as handle:
                handle.write(f"{now:%Y-%m-%d} | {link} | {reason}\n")
        print("remembered")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
