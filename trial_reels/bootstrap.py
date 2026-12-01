"""One-time setup (also used to replace the token if Amit ever changes his
password): short user token -> long user token -> page token, saved encrypted
in one file. On first run it also builds the catalog and an empty, initialized
state. It never overwrites an existing state."""
import os
import sys
import traceback
from datetime import datetime, timezone

from . import catalog, meta, state, store


def main():
    try:
        short = os.environ.get("META_SHORT_TOKEN", "").strip()
        if not short:
            print("::error::META_SHORT_TOKEN secret is empty")
            return 1
        tok = meta.build_token_chain(short)
        meta.check_token(tok)
        meta.save_token(tok)
        print(f"page token saved for page '{tok['page_name']}' / IG @{tok['ig_username']} ({tok['ig_user_id']})")
        dbg = meta.get("debug_token", input_token=tok["page_token"],
                       access_token=f"{meta.config.META_APP_ID}|{meta.config.META_APP_SECRET}").get("data", {})
        print(f"page token expires_at={dbg.get('expires_at')} (0 = never), scopes={dbg.get('scopes')}")

        if store.read_json(state.STATE, required=False):
            print("state already exists: left untouched")
            return 0
        st = {"initialized_at": datetime.now(timezone.utc).isoformat(), "uploads": {}, "excluded": []}
        items = catalog.build_full(tok, st)
        if not items:
            print("::error::catalog scan returned no reels: state not created")
            return 1
        state.save_catalog({"items": items, "built": st["initialized_at"]}, f"catalog: {len(items)} reels")
        state.save_state(st, "state: initialized")
        print(f"catalog built: {len(items)} reels since {meta.config.CATALOG_SINCE}")
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
