"""
The playoff picture, straight from Sleeper's brackets.

Replaces the Power Rankings once the regular season is over. From the last
regular-season week on, the recap ends on who made the playoffs and, as the
rounds are played, every playoff result so far plus what is next.

Seeds: Sleeper does not publish them. They are computed here from the frozen
regular-season record (wins, then points for) and then checked against the
bracket itself: in round 1 every pairing's seeds must add up to the same
number (2v7, 3v6, 4v5). If they do not, the seeds are dropped rather than
guessed, and the block says so.

Scores for played rounds come from that week's /matchups, summed by Sleeper,
so the model never adds anything up.
"""

from adapters import sleeper


def _name_map(lw):
    return {t["team_id"]: (t["name"], t["manager"]) for t in lw["teams"]}


def _week_points(league_id, week):
    try:
        return {str(m["roster_id"]): round(float(m.get("points") or 0), 2)
                for m in sleeper._get(f"/league/{league_id}/matchups/{week}")}
    except Exception:
        return {}


def compute(league_id, lw):
    """Return the playoff picture as of lw['week'], or None before it is set."""
    league = sleeper._get(f"/league/{league_id}")
    s = league.get("settings") or {}
    start = int(s.get("playoff_week_start") or 15)
    n_teams = int(s.get("playoff_teams") or 6)
    week = int(lw["week"])
    if week < start - 1:
        return None

    winners = sleeper._get(f"/league/{league_id}/winners_bracket") or []
    losers = sleeper._get(f"/league/{league_id}/losers_bracket") or []
    rosters = sleeper._get(f"/league/{league_id}/rosters") or []
    names = _name_map(lw)

    # regular-season record; Sleeper stops counting it once the playoffs start
    rec = {}
    for r in rosters:
        st = r.get("settings") or {}
        rec[str(r["roster_id"])] = (
            int(st.get("wins", 0)), int(st.get("losses", 0)),
            round(float(st.get("fpts", 0)) + float(st.get("fpts_decimal", 0)) / 100, 2))

    in_bracket = set()
    for m in winners:
        for k in ("t1", "t2"):
            if m.get(k) is not None and m.get("r") in (1, 2) and not m.get(k + "_from"):
                in_bracket.add(str(m[k]))
    if len(in_bracket) < n_teams:
        return None  # bracket not drawn yet

    order = sorted(in_bracket, key=lambda t: (-rec[t][0], -rec[t][2]))
    seed = {t: i + 1 for i, t in enumerate(order)}
    r1 = [m for m in winners if m.get("r") == 1 and m.get("t1") and m.get("t2")]
    sums = {seed[str(m["t1"])] + seed[str(m["t2"])] for m in r1}
    seeds_ok = len(sums) == 1
    r1_teams = {str(m[k]) for m in r1 for k in ("t1", "t2")}
    byes = [t for t in order if t not in r1_teams]

    def label(t):
        if t is None:
            return "TBD"
        t = str(t)
        nm, mgr = names.get(t, (f"Roster {t}", "?"))
        w, l, _ = rec.get(t, (0, 0, 0))
        sd = f"#{seed[t]} " if seeds_ok and t in seed else ""
        return f"{sd}{nm} ({mgr}, {w}-{l})"

    def games(bracket, kind):
        out = []
        for m in bracket:
            r = int(m.get("r") or 1)
            wk = start + r - 1
            t1, t2 = m.get("t1"), m.get("t2")
            if t1 is None and t2 is None:
                continue
            place = m.get("p")
            what = {1: "final", 3: "3rd-place game", 5: "5th-place game"}.get(place)
            if kind == "losers":
                # Sleeper's losers bracket can run either way (consolation or
                # toilet bowl) and the league settings do not say which, so
                # nothing here claims what a result in it means.
                what = None
            g = {"kind": kind, "round": r, "week": wk, "what": what,
                 "t1": label(t1), "t2": label(t2) if t2 is not None else "bye",
                 "winner": label(m["w"]) if m.get("w") else None, "score": None}
            if wk <= week and t1 is not None and t2 is not None:
                pts = _week_points(league_id, wk)
                a, b = pts.get(str(t1)), pts.get(str(t2))
                if a is not None and b is not None and (a or b):
                    g["score"] = f"{a} to {b}"
                    if a != b:
                        g["higher_score"] = label(t1 if a > b else t2)
            out.append(g)
        return out

    missed = [t for t in names if t not in in_bracket]
    missed.sort(key=lambda t: (-rec.get(t, (0, 0, 0))[0], -rec.get(t, (0, 0, 0))[2]))

    return {
        "playoff_week_start": start,
        "playoff_teams": n_teams,
        "regular_season_over": week >= start - 1,
        "in_playoff_weeks": week >= start,
        "seeds_ok": seeds_ok,
        "made_it": [label(t) for t in order],
        "byes": [label(t) for t in byes],
        "missed": [label(t) for t in missed],
        "first_out": label(missed[0]) if missed else None,
        "championship": games(winners, "winners"),
        "consolation": games(losers, "losers"),
    }


def render(p, week):
    L = []
    if not p["seeds_ok"]:
        L.append("  (seeds could not be confirmed against the bracket - do not print seed numbers)")
    L.append(f"  Playoffs start week {p['playoff_week_start']}, {p['playoff_teams']} teams.")
    L.append("  MADE THE PLAYOFFS (seed order):")
    for t in p["made_it"]:
        L.append(f"    {t}")
    if p["byes"]:
        L.append("  FIRST-ROUND BYE: " + "; ".join(p["byes"]))
    L.append("  MISSED THE PLAYOFFS: " + "; ".join(p["missed"]))
    if p["first_out"]:
        L.append(f"  FIRST TEAM OUT: {p['first_out']}")

    def block(title, gs):
        if not gs:
            return
        L.append(f"  {title}:")
        for g in sorted(gs, key=lambda g: (g["round"], g["what"] or "")):
            tag = f"round {g['round']}, week {g['week']}" + (f", {g['what']}" if g["what"] else "")
            if g["t2"] == "bye":
                L.append(f"    [{tag}] {g['t1']} waits for the winner")
                continue
            line = f"    [{tag}] {g['t1']} vs {g['t2']}"
            if g["score"]:
                line += f" - {g['score']}"
            if g["kind"] == "winners" and (g["winner"] or g.get("higher_score")):
                line += f" - ADVANCES/WINS: {g['winner'] or g['higher_score']}"
            elif g.get("higher_score"):
                line += f" - higher score: {g['higher_score']}"
            elif g["week"] == week:
                line += " - played this week"
            elif g["week"] > week:
                line += " - upcoming"
            L.append(line)

    block("CHAMPIONSHIP BRACKET", p["championship"])
    block("LOSERS BRACKET (teams that missed; do not say what winning or losing it means)", p["consolation"])
    return "\n".join(L)
