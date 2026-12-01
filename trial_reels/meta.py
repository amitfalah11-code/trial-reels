"""Meta Graph API: token chain, catalog reads, and the publish path.

Publishing is split on purpose: create_container() does all the work up to a
FINISHED container, publish() is one call. The end-to-end test calls the same
create_container() and stops before publish()."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, store

TOKEN_FILE = "token.enc"


class MetaError(RuntimeError):
    pass


def _request(method, path, params=None, timeout=60):
    params = {k: v for k, v in (params or {}).items() if v is not None}
    url = path if path.startswith("http") else f"{config.GRAPH_BASE}/{path.lstrip('/')}"
    data = None
    if method == "GET":
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params).encode()
    last = None
    for attempt in range(4):
        req = urllib.request.Request(url, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            try:
                err = json.loads(body).get("error", {})
            except ValueError:
                err = {"message": body[:300]}
            last = MetaError(f"{e.code} {err.get('type','')} {err.get('code','')}: {err.get('message','')}")
            if e.code < 500 and not err.get("is_transient"):
                raise last
        except (urllib.error.URLError, TimeoutError) as e:
            last = MetaError(f"network: {e}")
        time.sleep(3 * (attempt + 1))
    raise last


def get(path, **params):
    return _request("GET", path, params)


def post(path, **params):
    return _request("POST", path, params)


# ------------------------------------------------------------------ token
def _crypt(data: bytes, decrypt: bool) -> bytes:
    if not config.META_APP_SECRET:
        raise MetaError("META_APP_SECRET is not set")
    args = [config.OPENSSL, "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt",
            "-pass", "env:TR_TOKEN_KEY", "-a", "-A"]
    if decrypt:
        args.append("-d")
    env = dict(os.environ, TR_TOKEN_KEY=config.META_APP_SECRET)
    r = subprocess.run(args, input=data, capture_output=True, env=env)
    if r.returncode != 0:
        raise MetaError("token file could not be " + ("decrypted" if decrypt else "encrypted"))
    return r.stdout


def build_token_chain(short_user_token):
    """short user token -> 60-day user token -> page token (does not expire).
    No browser involved anywhere."""
    long = get("oauth/access_token", grant_type="fb_exchange_token",
               client_id=config.META_APP_ID, client_secret=config.META_APP_SECRET,
               fb_exchange_token=short_user_token)["access_token"]
    pages = get("me/accounts", access_token=long,
                fields="id,name,access_token,instagram_business_account{id,username}",
                limit=100).get("data", [])
    chosen = None
    for p in pages:
        ig = p.get("instagram_business_account")
        if ig and (ig.get("username", "").lower() == config.IG_USERNAME.lower() or chosen is None):
            chosen = p
    if not chosen:
        raise MetaError("no Facebook page with a connected Instagram business account was found")
    ig = chosen["instagram_business_account"]
    return {"page_id": chosen["id"], "page_name": chosen["name"], "page_token": chosen["access_token"],
            "ig_user_id": ig["id"], "ig_username": ig.get("username")}


def save_token(tok):
    enc = _crypt(json.dumps(tok).encode(), decrypt=False).decode()
    store.write_json(TOKEN_FILE, {"enc": enc}, "token: refresh page token")


def load_token():
    blob = store.read_json(TOKEN_FILE)
    return json.loads(_crypt(blob["enc"].encode(), decrypt=True))


def check_token(tok):
    """Cheap live check that the page token still works for this IG account."""
    me = get(tok["ig_user_id"], fields="id,username", access_token=tok["page_token"])
    if me.get("id") != tok["ig_user_id"]:
        raise MetaError("token does not resolve to the expected Instagram account")
    return me


# ------------------------------------------------------------------ reads
MEDIA_FIELDS = "id,shortcode,media_type,media_product_type,timestamp,caption,permalink,is_shared_to_feed"


def iter_media(tok, max_pages=None):
    """Account media, newest first. Raises on any page failure so a partial
    scan is never mistaken for a complete one."""
    res = get(f"{tok['ig_user_id']}/media", fields=MEDIA_FIELDS, limit=50,
              access_token=tok["page_token"])
    pages = 0
    while True:
        for m in res.get("data", []):
            yield m
        pages += 1
        nxt = res.get("paging", {}).get("next")
        if not nxt or (max_pages and pages >= max_pages):
            return
        res = _request("GET", nxt)


def is_reel(m):
    return m.get("media_product_type") == "REELS" and m.get("media_type") == "VIDEO"


def views(tok, media_id):
    try:
        d = get(f"{media_id}/insights", metric="views", access_token=tok["page_token"])
        return int(d["data"][0]["values"][0]["value"])
    except (MetaError, KeyError, IndexError, ValueError):
        return 0


def fresh_media_url(tok, media_id):
    """Instagram CDN URLs expire: fetch a new one every run."""
    d = get(media_id, fields="media_url", access_token=tok["page_token"])
    url = d.get("media_url")
    if not url:
        raise MetaError(f"no media_url for {media_id}")
    return url


# ------------------------------------------------------------------ publish path
def create_container(tok, video_url, caption, poll_seconds=10, max_wait=900):
    """Create a trial-reel container and wait until Meta has finished processing it."""
    c = post(f"{tok['ig_user_id']}/media", access_token=tok["page_token"],
             media_type="REELS", video_url=video_url, caption=caption,
             trial_params=json.dumps({"graduation_strategy": "MANUAL"}))
    cid = c["id"]
    waited = 0
    while waited <= max_wait:
        s = get(cid, fields="status_code,status", access_token=tok["page_token"])
        code = s.get("status_code")
        if code == "FINISHED":
            return cid
        if code in ("ERROR", "EXPIRED"):
            raise MetaError(f"container {cid} {code}: {s.get('status')}")
        time.sleep(poll_seconds)
        waited += poll_seconds
    raise MetaError(f"container {cid} not FINISHED after {max_wait}s")


def publish(tok, container_id):
    return post(f"{tok['ig_user_id']}/media_publish", access_token=tok["page_token"],
                creation_id=container_id)["id"]


def trial_check(tok, media_id):
    """The real test. The account's media list also returns trial reels to the
    owner, so it proves nothing. is_shared_to_feed must come back false."""
    d = get(media_id, fields="id,shortcode,permalink,is_shared_to_feed,media_product_type",
            access_token=tok["page_token"])
    return d


def publishing_quota(tok):
    try:
        d = get(f"{tok['ig_user_id']}/content_publishing_limit", fields="quota_usage,config",
                access_token=tok["page_token"])
        return d["data"][0].get("quota_usage", 0)
    except (MetaError, KeyError, IndexError):
        return None
