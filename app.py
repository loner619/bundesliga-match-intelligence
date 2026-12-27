import sqlite3
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="Bundesliga Match Intelligence", layout="wide")
DB_PATH = Path("data/bundesliga.db")


@st.cache_data
def query_df(sql: str, params=()):
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(sql, conn, params=params)
    conn.close()
    return df


if not DB_PATH.exists():
    st.error("Database not found at data/bundesliga.db. Run the database builder first.")
    st.stop()

st.title("Bundesliga Match Intelligence")
st.caption("OpenLigaDB (2010/11–2025/26, 1. & 2. Bundesliga) • Powered by SQLite, Elo & Monte Carlo Simulation")

# Sidebar filters
leagues_df = query_df("SELECT league_shortcut, league_name FROM dim_league ORDER BY league_shortcut")
league_map = dict(zip(leagues_df["league_name"], leagues_df["league_shortcut"]))
sel_league_name = st.sidebar.selectbox("League", list(league_map.keys()))
sel_league = league_map[sel_league_name]

seasons = query_df(
    "SELECT DISTINCT season FROM fact_match WHERE league_shortcut = ? ORDER BY season DESC",
    (sel_league,),
)["season"].tolist()
sel_season = st.sidebar.selectbox("Season", seasons)

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "League Table",
    "Team Profile",
    "Match Predictor (Elo)",
    "Title Race (Sim)",
    "Home Advantage Lab",
    "Data Health",
])

# 1. League Table (Time Machine)
with tab1:
    st.subheader(f"{sel_league_name} — {sel_season}/{str(sel_season + 1)[-2:]} Table")
    max_md_df = query_df(
        "SELECT MAX(matchday) AS max_md FROM fact_match WHERE league_shortcut = ? AND season = ? AND is_finished = 1",
        (sel_league, sel_season),
    )
    max_md = int(max_md_df["max_md"].iloc[0] or 1)
    sel_md = st.slider("Up to Matchday (Time Machine)", 1, max_md, max_md)

    table_sql = """
    WITH mp AS (
        SELECT home_team_id AS team_id,
               1 AS played,
               CASE WHEN home_goals > away_goals THEN 1 ELSE 0 END AS w,
               CASE WHEN home_goals = away_goals THEN 1 ELSE 0 END AS d,
               CASE WHEN home_goals < away_goals THEN 1 ELSE 0 END AS l,
               home_goals AS gf, away_goals AS ga,
               CASE WHEN home_goals > away_goals THEN 3 WHEN home_goals = away_goals THEN 1 ELSE 0 END AS pts
        FROM fact_match
        WHERE league_shortcut = ? AND season = ? AND matchday <= ? AND is_finished = 1 AND home_goals IS NOT NULL
        UNION ALL
        SELECT away_team_id AS team_id,
               1 AS played,
               CASE WHEN away_goals > home_goals THEN 1 ELSE 0 END AS w,
               CASE WHEN away_goals = home_goals THEN 1 ELSE 0 END AS d,
               CASE WHEN away_goals < home_goals THEN 1 ELSE 0 END AS l,
               away_goals AS gf, home_goals AS ga,
               CASE WHEN away_goals > home_goals THEN 3 WHEN away_goals = home_goals THEN 1 ELSE 0 END AS pts
        FROM fact_match
        WHERE league_shortcut = ? AND season = ? AND matchday <= ? AND is_finished = 1 AND away_goals IS NOT NULL
    )
    SELECT t.team_name AS Team,
           SUM(mp.played) AS P,
           SUM(mp.w) AS W,
           SUM(mp.d) AS D,
           SUM(mp.l) AS L,
           SUM(mp.gf) AS GF,
           SUM(mp.ga) AS GA,
           SUM(mp.gf - mp.ga) AS GD,
           SUM(mp.pts) AS Pts
    FROM mp
    JOIN dim_team t ON t.team_id = mp.team_id
    GROUP BY t.team_name
    ORDER BY Pts DESC, GD DESC, GF DESC
    """
    tbl = query_df(table_sql, (sel_league, sel_season, sel_md, sel_league, sel_season, sel_md))
    tbl.index = range(1, len(tbl) + 1)
    st.dataframe(tbl, use_container_width=True)

# 2. Team Profile
with tab2:
    st.subheader("Team Profile & Elo History")
    teams_df = query_df(
        """
        SELECT DISTINCT t.team_id, t.team_name
        FROM dim_team t
        JOIN elo_rating e ON e.team_id = t.team_id
        WHERE e.league_shortcut = ?
        ORDER BY t.team_name
        """,
        (sel_league,),
    )
    team_map = dict(zip(teams_df["team_name"], teams_df["team_id"]))
    sel_team_name = st.selectbox("Select Team", list(team_map.keys()))
    sel_team_id = team_map[sel_team_name]

    elo_hist = query_df(
        """
        SELECT m.match_datetime, e.season, e.post_elo
        FROM elo_rating e
        JOIN fact_match m ON m.match_id = e.match_id
        WHERE e.team_id = ?
        ORDER BY m.match_datetime
        """,
        (sel_team_id,),
    )
    if not elo_hist.empty:
        c1, c2, c3 = st.columns(3)
        c1.metric("Latest Elo", f"{elo_hist['post_elo'].iloc[-1]:.1f}")
        c2.metric("Peak Elo", f"{elo_hist['post_elo'].max():.1f}")
        c3.metric("Matches Tracked", len(elo_hist))
        fig = px.line(elo_hist, x="match_datetime", y="post_elo", title=f"{sel_team_name} — Elo Over Time")
        st.plotly_chart(fig, use_container_width=True)

    scorers = query_df(
        """
        SELECT g.scorer_name AS Scorer, COUNT(*) AS Goals, SUM(g.is_penalty) AS Penalties
        FROM fact_goal g
        JOIN fact_match m ON m.match_id = g.match_id
        WHERE (m.home_team_id = ? OR m.away_team_id = ?)
          AND g.scorer_name IS NOT NULL AND TRIM(g.scorer_name) <> '' AND g.is_own_goal = 0
        GROUP BY g.scorer_name
        ORDER BY Goals DESC
        LIMIT 10
        """,
        (sel_team_id, sel_team_id),
    )
    st.caption("Top scorers appearing in this team's matches:")
    st.dataframe(scorers, use_container_width=True, hide_index=True)

# 3. Match Predictor (Elo)
with tab3:
    st.subheader("Head-to-Head Match Predictor (Elo)")
    latest_elos = query_df(
        """
        SELECT t.team_name, e.post_elo
        FROM elo_rating e
        JOIN dim_team t ON t.team_id = e.team_id
        JOIN (
            SELECT e2.team_id, MAX(m2.match_datetime) AS max_dt
            FROM elo_rating e2
            JOIN fact_match m2 ON m2.match_id = e2.match_id
            GROUP BY e2.team_id
        ) latest ON latest.team_id = e.team_id
        JOIN fact_match m ON m.match_id = e.match_id AND m.match_datetime = latest.max_dt
        ORDER BY e.post_elo DESC
        """
    )
    elo_dict = dict(zip(latest_elos["team_name"], latest_elos["post_elo"]))
    all_teams = sorted(elo_dict.keys())
    col1, col2 = st.columns(2)
    home_t = col1.selectbox("Home Team", all_teams, index=0)
    away_t = col2.selectbox("Away Team", all_teams, index=min(1, len(all_teams) - 1))
    home_adv = st.slider("Home Advantage (Elo points)", 0, 120, 65)

    r_h = elo_dict[home_t]
    r_a = elo_dict[away_t]
    exp_h = 1.0 / (1.0 + 10.0 ** ((r_a - (r_h + home_adv)) / 400.0))
    draw_prob = max(0.12, 0.28 - abs(exp_h - 0.5) * 0.25)
    win_h = max(0.0, exp_h - draw_prob / 2.0)
    win_a = max(0.0, 1.0 - win_h - draw_prob)

    m1, m2, m3 = st.columns(3)
    m1.metric(f"{home_t} Win", f"{win_h * 100:.1f}%", f"Elo {r_h:.0f}")
    m2.metric("Draw", f"{draw_prob * 100:.1f}%")
    m3.metric(f"{away_t} Win", f"{win_a * 100:.1f}%", f"Elo {r_a:.0f}")

    pred_df = pd.DataFrame({
        "Outcome": [f"{home_t} Win", "Draw", f"{away_t} Win"],
        "Probability (%)": [win_h * 100, draw_prob * 100, win_a * 100],
    })
    st.plotly_chart(px.bar(pred_df, x="Outcome", y="Probability (%)", text_auto=".1f"), use_container_width=True)

# 4. Title Race (Monte Carlo Sim)
with tab4:
    st.subheader("Title Race — 10,000-Run Monte Carlo Simulation (Latest 1. Bundesliga)")
    sim_df = query_df(
        """
        SELECT team_name AS Team,
               avg_points AS "Avg Points",
               title_prob AS "Title %",
               top4_prob AS "Top 4 %",
               relegation_prob AS "Relegation %"
        FROM sim_results
        ORDER BY avg_points DESC
        """
    )
    if sim_df.empty:
        st.info("No simulation results available.")
    else:
        st.dataframe(sim_df, use_container_width=True, hide_index=True)
        fig = px.bar(
            sim_df.head(10),
            x="Team",
            y="Title %",
            title="Top 10 Title Probabilities (%)",
            text_auto=".1f",
        )
        st.plotly_chart(fig, use_container_width=True)

# 5. Home Advantage Lab
with tab5:
    st.subheader("Home Advantage Lab by Season (Spot the 2020/21 Empty-Stadium Dip)")
    ha_df = query_df(
        """
        SELECT season,
               COUNT(*) AS matches,
               ROUND(100.0 * SUM(CASE WHEN home_goals > away_goals THEN 1 ELSE 0 END) / COUNT(*), 2) AS home_win_pct,
               ROUND(100.0 * SUM(CASE WHEN home_goals = away_goals THEN 1 ELSE 0 END) / COUNT(*), 2) AS draw_pct,
               ROUND(100.0 * SUM(CASE WHEN away_goals > home_goals THEN 1 ELSE 0 END) / COUNT(*), 2) AS away_win_pct,
               ROUND(AVG(home_goals - away_goals), 3) AS avg_home_margin
        FROM fact_match
        WHERE league_shortcut = ? AND is_finished = 1 AND home_goals IS NOT NULL
        GROUP BY season
        ORDER BY season
        """,
        (sel_league,),
    )
    fig = px.line(
        ha_df,
        x="season",
        y=["home_win_pct", "away_win_pct", "draw_pct"],
        markers=True,
        title=f"{sel_league_name} — Win/Draw/Loss % by Season",
    )
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(ha_df, use_container_width=True, hide_index=True)

# 6. Data Health & Validation
with tab6:
    st.subheader("Data Health & Table Validation")
    counts = query_df(
        """
        SELECT 'fact_match' AS table_name, COUNT(*) AS rows FROM fact_match
        UNION ALL SELECT 'fact_goal', COUNT(*) FROM fact_goal
        UNION ALL SELECT 'dim_team', COUNT(*) FROM dim_team
        UNION ALL SELECT 'dim_venue', COUNT(*) FROM dim_venue
        UNION ALL SELECT 'elo_rating', COUNT(*) FROM elo_rating
        UNION ALL SELECT 'sim_results', COUNT(*) FROM sim_results
        """
    )
    st.dataframe(counts, use_container_width=True, hide_index=True)

    mismatch = query_df(
        """
        WITH rebuilt AS (
            SELECT league_shortcut, season, team_id, SUM(pts) AS calc_pts
            FROM (
                SELECT league_shortcut, season, home_team_id AS team_id,
                       CASE WHEN home_goals > away_goals THEN 3 WHEN home_goals = away_goals THEN 1 ELSE 0 END AS pts
                FROM fact_match WHERE is_finished = 1
                UNION ALL
                SELECT league_shortcut, season, away_team_id AS team_id,
                       CASE WHEN away_goals > home_goals THEN 3 WHEN away_goals = home_goals THEN 1 ELSE 0 END AS pts
                FROM fact_match WHERE is_finished = 1
            )
            GROUP BY league_shortcut, season, team_id
        )
        SELECT v.league_shortcut, v.season, v.team_name, v.official_points, r.calc_pts,
               (v.official_points - r.calc_pts) AS diff
        FROM table_validation v
        LEFT JOIN rebuilt r
            ON v.league_shortcut = r.league_shortcut AND v.season = r.season AND v.team_id = r.team_id
        WHERE v.official_points <> COALESCE(r.calc_pts, -1)
        ORDER BY v.season DESC
        """
    )
    if mismatch.empty:
        st.success("All rebuilt tables match OpenLigaDB official points!")
    else:
        st.warning(f"Found {len(mismatch)} team-season point differences (e.g., point deductions or unfinished data):")
        st.dataframe(mismatch, use_container_width=True, hide_index=True)
