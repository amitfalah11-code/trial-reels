"""Manual exclusion by shortcode (never by catalog position)."""
import sys

from . import state


def main(shortcode, action):
    k = state.key(shortcode.rsplit("/reel/", 1)[-1].strip("/"))
    st = state.load_state()
    cat = state.load_catalog()
    if k not in cat["items"]:
        print(f"::warning::{k} is not in the catalog (still recorded)")
    ex = set(st.get("excluded", []))
    ex.add(k) if action == "exclude" else ex.discard(k)
    st["excluded"] = sorted(ex)
    state.save_state(st, f"{action} {k}")
    print(f"{action}d {k}; excluded now: {len(ex)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
