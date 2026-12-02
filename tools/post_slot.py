"""Post one slot of today's Instagram queue for @base_architecture_ via the Instagram Graph API.

Runs in GitHub Actions (.github/workflows/autopost.yml). No third-party packages.

  python tools/post_slot.py --slot 3            # post slot 3 of today's queue (Kuwait date)
  python tools/post_slot.py --check             # only verify the token / account, post nothing

Rules (same as the PC tasks it replaces):
  * only TODAY's queue (Kuwait time); a missed earlier day is never posted late
  * a slot already in posted/<date>.json is never posted again
  * captions and files come only from queue/<date>/slots.json — nothing is improvised
Env: IG_TOKEN (secret), IG_USER_ID (default 17841475547226260)
"""
import argparse, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

GRAPH = "https://graph.facebook.com/v21.0"
BASEURL = "https://jellox9991.github.io/base-ig-media/queue"
ROOT = Path(__file__).resolve().parents[1]
KUWAIT = timezone(timedelta(hours=3))
TOKEN = os.environ.get("IG_TOKEN", "")
IG = os.environ.get("IG_USER_ID") or "17841475547226260"


def api(method, path, **params):
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    url = f"{GRAPH}/{path}"
    req = urllib.request.Request(url + ("?" + data.decode() if method == "GET" else ""),
                                 data=None if method == "GET" else data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise SystemExit(f"Graph API error {e.code} on {path}: {body[:500]}")


def wait_ready(container, label):
    """Poll a media container until Instagram has fetched/processed it."""
    for _ in range(60):                       # up to ~10 min (videos)
        st = api("GET", container, fields="status_code,status").get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise SystemExit(f"{label}: container {container} status {st}")
        time.sleep(10)
    raise SystemExit(f"{label}: container {container} not ready after 10 min")


def publish(slot, day):
    urls = [f"{BASEURL}/{day}/{f}" for f in slot["files"]]
    for u in urls:                            # media must be live before Instagram fetches it
        with urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=60) as r:
            if r.status != 200:
                raise SystemExit(f"media not live: {u} ({r.status})")
    if slot["type"] == "reel":
        c = api("POST", f"{IG}/media", media_type="REELS", video_url=urls[0],
                caption=slot["caption"], share_to_feed="true")["id"]
        wait_ready(c, "reel")
    elif slot["type"] == "carousel":
        kids = []
        for u in urls:
            k = api("POST", f"{IG}/media", image_url=u, is_carousel_item="true")["id"]
            wait_ready(k, "carousel item")
            kids.append(k)
        c = api("POST", f"{IG}/media", media_type="CAROUSEL", children=",".join(kids), caption=slot["caption"])["id"]
        wait_ready(c, "carousel")
    else:
        raise SystemExit(f"unknown slot type {slot['type']}")
    return api("POST", f"{IG}/media_publish", creation_id=c)["id"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", type=int)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if not TOKEN:
        print("IG_TOKEN secret is not set - nothing to do."); return
    me = api("GET", IG, fields="username")
    print("account:", me.get("username"))
    if a.check:
        return
    day = datetime.now(KUWAIT).date().isoformat()
    qf = ROOT / "queue" / day / "slots.json"
    if not qf.exists():
        raise SystemExit(f"no queue for {day} - run build_queue.py and push it")
    slot = next((s for s in json.loads(qf.read_text(encoding="utf-8"))["slots"] if s["slot"] == a.slot), None)
    if not slot:
        raise SystemExit(f"slot {a.slot} not in {qf}")
    log = ROOT / "posted" / f"{day}.json"
    done = json.loads(log.read_text(encoding="utf-8")) if log.exists() else {}
    if str(a.slot) in done:
        print(f"slot {a.slot} of {day} already posted: {done[str(a.slot)]}"); return
    mid = publish(slot, day)
    done[str(a.slot)] = {"media_id": mid, "time": datetime.now(KUWAIT).strftime("%H:%M"), "files": slot["files"]}
    log.parent.mkdir(exist_ok=True)
    log.write_text(json.dumps(done, indent=1), encoding="utf-8")
    print(f"posted slot {a.slot} of {day}: {mid}")
    left = sorted(p.name for p in (ROOT / "queue").iterdir() if p.name > day and (p / "slots.json").exists())
    print(f"queue: {len(left)} days left after today")
    if len(left) <= 2:
        print(f"::warning::Instagram queue running low ({len(left)} days left) - ask Claude to build the next batch")


if __name__ == "__main__":
    main()
