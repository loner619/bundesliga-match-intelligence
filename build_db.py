notepad build_db.py
import json
import sqlite3
import time
from pathlib import Path
import numpy as np
import pandas as pd
import requests

RAW_DIR = Path("data/raw")
RAW_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = Path("data/bundesliga.db")

LEAGUES = ["bl1", "bl2"]
SEASONS = list(range(2010, 2026))
HEADERS = {"User-Agent": "BundesligaMatchIntelligence/1.0"}


def fetch_json(url: str, cache_path: Path):
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    time.sleep(0.5)
    return data


def build_database():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript("""
    DROP TABLE IF EXISTS fact_goal;
    DROP TABLE IF EXISTS fact_match;
    DROP TABLE IF EXISTS table_validation;
    DROP TABLE IF EXISTS elo_rating;
    DROP TABLE IF EXISTS sim_results;
    DROP TABLE IF EXISTS dim_team;
    DROP TABLE IF EXISTS dim_venue;
    DROP TABLE IF EXISTS dim_league;

    CREATE TABLE dim_league (
        league_shortcut TEXT PRIMARY KEY,
        league_name TEXT
    );
    CREATE TABLE dim_team (
        team_id INTEGER PRIMARY KEY,
        team_name TEXT,
        short_name TEXT
    );
    CREATE TABLE dim_venue (
        venue_id INTEGER PRIMARY KEY,
        city TEXT,
        stadium TEXT
    );
    CREATE TABLE fact_match (
        match_id INTEGER PRIMARY KEY,
        league_shortcut TEXT,
        season INTEGER,
        matchday INTEGER,
        match_datetime TEXT,
        home_team_id INTEGER,
        away_team_id INTEGER,
        home_goals INTEGER,
        away_goals INTEGER,
        ht_home_goals INTEGER,
        ht_away_goals INTEGER,
        venue_id INTEGER,
        is_finished INTEGER,
        FOREIGN KEY (league_shortcut) REFERENCES dim_league(league_shortcut),
        FOREIGN KEY (home_team_id) REFERENCES dim_team(team_id),
        FOREIGN KEY (away_team_id) REFERENCES dim_team(team_id)
    );
    CREATE TABLE fact_goal (
        goal_id INTEGER PRIMARY KEY,
        match_id INTEGER,
        match_minute INTEGER,
        score_home INTEGER,
        score_away INTEGER,
        scorer_name TEXT,
        is_penalty INTEGER,
        is_own_goal INTEGER,
        is_overtime INTEGER
    );
    CREATE TABLE table_validation (
        league_shortcut TEXT,
        season INTEGER,
        team_id INTEGER,
        team_name TEXT,
        official_points INTEGER,
        official_matches INTEGER,
        official_goals_for INTEGER,
        official_goals_against INTEGER,
        PRIMARY KEY (league_shortcut, season, team_id)
    );
    CREATE TABLE elo_rating (
        match_id INTEGER,
        season INTEGER,
        league_shortcut TEXT,
        team_id INTEGER,
        pre_elo REAL,
        post_elo REAL,
        PRIMARY KEY (match_id, team_id)
    );
    CREATE TABLE sim_results (
        league_shortcut TEXT,
        season INTEGER,
        team_id INTEGER,
        team_name TEXT,
        avg_points REAL,
        title_prob REAL,
        top4_prob REAL,
        relegation_prob REAL,
        PRIMARY KEY (league_shortcut, season, team_id)
    );
    """)

    cur.executemany(
        "INSERT OR REPLACE INTO dim_league VALUES (?, ?)",
        [("bl1", "1. Bundesliga"), ("bl2", "2. Bundesliga")],
    )

    teams = {}
    venues = {}
    matches_rows = []
    goals_rows = []
    table_rows = []

    for league in LEAGUES:
        for season in SEASONS:
            print(f"Fetching {league} {season}...")
            try:
                match_data = fetch_json(
                    f"https://api.openligadb.de/getmatchdata/{league}/{season}",
                    RAW_DIR / f"matches_{league}_{season}.json",
                )
            except Exception as e:
                print(f"  Skipped matches {league} {season}: {e}")
                continue

            for m in match_data:
                mid = m.get("matchID")
                t1, t2 = m.get("team1", {}), m.get("team2", {})
                for t in (t1, t2):
                    if t.get("teamId"):
                        teams[t["teamId"]] = (t.get("teamName"), t.get("shortName") or t.get("teamName"))

                loc = m.get("location") or {}
                vid = loc.get("locationID")
                if vid:
                    venues[vid] = (loc.get("locationCity"), loc.get("locationStadium"))

                ft_h = ft_a = ht_h = ht_a = None
                for r in m.get("matchResults") or []:
                    if r.get("resultTypeID") == 2:
                        ft_h, ft_a = r.get("pointsTeam1"), r.get("pointsTeam2")
                    elif r.get("resultTypeID") == 1:
                        ht_h, ht_a = r.get("pointsTeam1"), r.get("pointsTeam2")

                matches_rows.append((
                    mid, league, season,
                    (m.get("group") or {}).get("groupOrderID"),
                    m.get("matchDateTimeUTC") or m.get("matchDateTime"),
                    t1.get("teamId"), t2.get("teamId"),
                    ft_h, ft_a, ht_h, ht_a, vid,
                    1 if m.get("matchIsFinished") else 0,
                ))

                for g in m.get("goals") or []:
                    goals_rows.append((
                        g.get("goalID"), mid, g.get("matchMinute"),
                        g.get("scoreTeam1"), g.get("scoreTeam2"),
                        g.get("goalGetterName"),
                        1 if g.get("isPenalty") else 0,
                        1 if g.get("isOwnGoal") else 0,
                        1 if g.get("isOvertime") else 0,
                    ))

            try:
                tbl = fetch_json(
                    f"https://api.openligadb.de/getbltable/{league}/{season}",
                    RAW_DIR / f"table_{league}_{season}.json",
                )
                for row in tbl:
                    table_rows.append((
                        league, season, row.get("teamInfoId"), row.get("teamName"),
                        row.get("points"), row.get("matches"),
                        row.get("goals"), row.get("opponentGoals"),
                    ))
            except Exception as e:
                print(f"  Skipped table {league} {season}: {e}")

    cur.executemany(
        "INSERT OR REPLACE INTO dim_team VALUES (?, ?, ?)",
        [(k, v[0], v[1]) for k, v in teams.items()],
    )
    cur.executemany(
        "INSERT OR REPLACE INTO dim_venue VALUES (?, ?, ?)",
        [(k, v[0], v[1]) for k, v in venues.items()],
    )
    cur.executemany(
        "INSERT OR REPLACE INTO fact_match VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        matches_rows,
    )
    cur.executemany(
        "INSERT OR REPLACE INTO fact_goal VALUES (?,?,?,?,?,?,?,?,?)",
        goals_rows,
    )
    cur.executemany(
        "INSERT OR REPLACE INTO table_validation VALUES (?,?,?,?,?,?,?,?)",
        table_rows,
    )

    df_m = pd.DataFrame(
        matches_rows,
        columns=[
            "match_id", "league_shortcut", "season", "matchday", "match_datetime",
            "home_team_id", "away_team_id", "home_goals", "away_goals",
            "ht_home_goals", "ht_away_goals", "venue_id", "is_finished",
        ],
    )
    df_fin = df_m[df_m["is_finished"] == 1].dropna(subset=["home_goals", "away_goals"]).sort_values("match_datetime")

    ratings = {}
    K = 20.0
    HOME_ADV = 65.0
    elo_rows = []

    for r in df_fin.itertuples(index=False):
        r_h = ratings.get(r.home_team_id, 1500.0)
        r_a = ratings.get(r.away_team_id, 1500.0)
        exp_h = 1.0 / (1.0 + 10.0 ** ((r_a - (r_h + HOME_ADV)) / 400.0))
        if r.home_goals > r.away_goals:
            s_h = 1.0
        elif r.home_goals == r.away_goals:
            s_h = 0.5
        else:
            s_h = 0.0
        diff = abs(r.home_goals - r.away_goals)
        mult = 1.0 if diff <= 1 else (1.5 if diff == 2 else (1.75 + (diff - 3) / 8.0))
        delta = K * mult * (s_h - exp_h)
        new_h, new_a = r_h + delta, r_a - delta
        ratings[r.home_team_id], ratings[r.away_team_id] = new_h, new_a
        elo_rows.append((r.match_id, r.season, r.league_shortcut, r.home_team_id, round(r_h, 2), round(new_h, 2)))
        elo_rows.append((r.match_id, r.season, r.league_shortcut, r.away_team_id, round(r_a, 2), round(new_a, 2)))

    cur.executemany("INSERT OR REPLACE INTO elo_rating VALUES (?,?,?,?,?,?)", elo_rows)

    latest_season = int(df_fin[df_fin["league_shortcut"] == "bl1"]["season"].max())
    bl1_s = df_fin[(df_fin["league_shortcut"] == "bl1") & (df_fin["season"] == latest_season)]
    bl1_teams = sorted(set(bl1_s["home_team_id"]).union(set(bl1_s["away_team_id"])))
    n_teams = len(bl1_teams)
    if n_teams >= 4:
        t_idx = {t: i for i, t in enumerate(bl1_teams)}
        base_pts = np.zeros(n_teams)
        for r in bl1_s.itertuples(index=False):
            if r.home_goals > r.away_goals:
                base_pts[t_idx[r.home_team_id]] += 3
            elif r.home_goals == r.away_goals:
                base_pts[t_idx[r.home_team_id]] += 1
                base_pts[t_idx[r.away_team_id]] += 1
            else:
                base_pts[t_idx[r.away_team_id]] += 3

        rem = df_m[(df_m["league_shortcut"] == "bl1") & (df_m["season"] == latest_season) & (df_m["is_finished"] == 0)]
        rng = np.random.default_rng(42)
        n_sims = 10000
        sim_pts = np.tile(base_pts, (n_sims, 1))
        for r in rem.itertuples(index=False):
            if r.home_team_id not in t_idx or r.away_team_id not in t_idx:
                continue
            hi, ai = t_idx[r.home_team_id], t_idx[r.away_team_id]
            elo_diff = (ratings.get(r.home_team_id, 1500.0) + HOME_ADV - ratings.get(r.away_team_id, 1500.0)) / 400.0
            lam_h = np.clip(1.65 * (10 ** (elo_diff * 0.45)), 0.4, 3.8)
            lam_a = np.clip(1.30 * (10 ** (-elo_diff * 0.45)), 0.4, 3.5)
            gh = rng.poisson(lam_h, n_sims)
            ga = rng.poisson(lam_a, n_sims)
            sim_pts[:, hi] += (gh > ga) * 3 + (gh == ga) * 1
            sim_pts[:, ai] += (ga > gh) * 3 + (gh == ga) * 1

        ranks = np.argsort(-sim_pts, axis=1)
        pos = np.empty_like(ranks)
        rows_idx = np.arange(n_sims)[:, None]
        pos[rows_idx, ranks] = np.arange(n_teams)

        sim_rows = []
        for t, i in t_idx.items():
            sim_rows.append((
                "bl1", latest_season, t, teams.get(t, (str(t),))[0],
                round(float(sim_pts[:, i].mean()), 2),
                round(float((pos[:, i] == 0).mean() * 100), 2),
                round(float((pos[:, i] < 4).mean() * 100), 2),
                round(float((pos[:, i] >= n_teams - 3).mean() * 100), 2),
            ))
        cur.executemany("INSERT OR REPLACE INTO sim_results VALUES (?,?,?,?,?,?,?,?)", sim_rows)

    conn.commit()
    conn.close()
    print(f"Done! Database saved to {DB_PATH} ({len(matches_rows)} matches, {len(goals_rows)} goals).")


if __name__ == "__main__":
    build_database()
