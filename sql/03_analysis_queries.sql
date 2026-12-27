-- ============================================================================
-- Bundesliga Match Intelligence — Core SQL Analysis Queries (SQLite)
-- Covers: League Table Rebuild, Home Advantage (2020/21 COVID Season),
-- Comebacks, Late Goals, Highest-Scoring Matches, and Top Scorers
-- ============================================================================

-- 1. Rebuild Official League Table (Change season / league_shortcut as needed)
WITH match_points AS (
    SELECT
        league_shortcut, season, home_team_id AS team_id,
        1 AS played,
        CASE WHEN home_goals > away_goals THEN 1 ELSE 0 END AS wins,
        CASE WHEN home_goals = away_goals THEN 1 ELSE 0 END AS draws,
        CASE WHEN home_goals < away_goals THEN 1 ELSE 0 END AS losses,
        home_goals AS gf, away_goals AS ga,
        CASE WHEN home_goals > away_goals THEN 3
             WHEN home_goals = away_goals THEN 1 ELSE 0 END AS pts
    FROM fact_match
    WHERE is_finished = 1 AND home_goals IS NOT NULL
    UNION ALL
    SELECT
        league_shortcut, season, away_team_id AS team_id,
        1 AS played,
        CASE WHEN away_goals > home_goals THEN 1 ELSE 0 END AS wins,
        CASE WHEN away_goals = home_goals THEN 1 ELSE 0 END AS draws,
        CASE WHEN away_goals < home_goals THEN 1 ELSE 0 END AS losses,
        away_goals AS gf, home_goals AS ga,
        CASE WHEN away_goals > home_goals THEN 3
             WHEN away_goals = home_goals THEN 1 ELSE 0 END AS pts
    FROM fact_match
    WHERE is_finished = 1 AND away_goals IS NOT NULL
)
SELECT
    mp.season,
    t.team_name,
    SUM(mp.played) AS played,
    SUM(mp.wins) AS wins,
    SUM(mp.draws) AS draws,
    SUM(mp.losses) AS losses,
    SUM(mp.gf) AS gf,
    SUM(mp.ga) AS ga,
    SUM(mp.gf - mp.ga) AS gd,
    SUM(mp.pts) AS pts
FROM match_points mp
JOIN dim_team t ON t.team_id = mp.team_id
WHERE mp.league_shortcut = 'bl1' AND mp.season = 2024
GROUP BY mp.season, t.team_name
ORDER BY pts DESC, gd DESC, gf DESC;

-- 2. Validate Rebuilt Table vs. Official OpenLigaDB Table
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
SELECT
    v.league_shortcut, v.season, v.team_name,
    v.official_points, r.calc_pts,
    (v.official_points - r.calc_pts) AS points_diff
FROM table_validation v
LEFT JOIN rebuilt r
    ON v.league_shortcut = r.league_shortcut
   AND v.season = r.season
   AND v.team_id = r.team_id
WHERE v.official_points <> COALESCE(r.calc_pts, -1)
ORDER BY v.season DESC;

-- 3. Home Advantage Lab by Season (Spot the 2020/21 Empty-Stadium Dip)
SELECT
    season,
    league_shortcut,
    COUNT(*) AS matches,
    ROUND(100.0 * SUM(CASE WHEN home_goals > away_goals THEN 1 ELSE 0 END) / COUNT(*), 2) AS home_win_pct,
    ROUND(100.0 * SUM(CASE WHEN home_goals = away_goals THEN 1 ELSE 0 END) / COUNT(*), 2) AS draw_pct,
    ROUND(100.0 * SUM(CASE WHEN away_goals > home_goals THEN 1 ELSE 0 END) / COUNT(*), 2) AS away_win_pct,
    ROUND(AVG(home_goals - away_goals), 3) AS avg_home_goal_margin
FROM fact_match
WHERE is_finished = 1 AND home_goals IS NOT NULL
GROUP BY season, league_shortcut
ORDER BY league_shortcut, season;

-- 4. Biggest Half-Time to Full-Time Comebacks (Trailing at HT, Won at FT)
SELECT
    m.season,
    m.league_shortcut,
    th.team_name AS home_team,
    ta.team_name AS away_team,
    m.ht_home_goals || '-' || m.ht_away_goals AS ht_score,
    m.home_goals || '-' || m.away_goals AS ft_score
FROM fact_match m
JOIN dim_team th ON th.team_id = m.home_team_id
JOIN dim_team ta ON ta.team_id = m.away_team_id
WHERE m.is_finished = 1
  AND (
      (m.ht_home_goals < m.ht_away_goals AND m.home_goals > m.away_goals) OR
      (m.ht_away_goals < m.ht_home_goals AND m.away_goals > m.home_goals)
  )
ORDER BY ABS((m.home_goals - m.away_goals) - (m.ht_home_goals - m.ht_away_goals)) DESC
LIMIT 20;

-- 5. Late Drama: Goals Scored in Minute 85+ by Season
SELECT
    m.season,
    m.league_shortcut,
    COUNT(*) AS total_goals,
    SUM(CASE WHEN g.match_minute >= 85 THEN 1 ELSE 0 END) AS late_goals_85_plus,
    ROUND(100.0 * SUM(CASE WHEN g.match_minute >= 85 THEN 1 ELSE 0 END) / COUNT(*), 2) AS late_goal_pct
FROM fact_goal g
JOIN fact_match m ON m.match_id = g.match_id
WHERE g.match_minute IS NOT NULL
GROUP BY m.season, m.league_shortcut
ORDER BY m.league_shortcut, m.season;

-- 6. Top 15 All-Time Goal Scorers in Dataset
SELECT
    scorer_name,
    COUNT(*) AS goals,
    SUM(is_penalty) AS penalties
FROM fact_goal
WHERE scorer_name IS NOT NULL AND TRIM(scorer_name) <> '' AND is_own_goal = 0
GROUP BY scorer_name
ORDER BY goals DESC
LIMIT 15;

-- 7. Highest-Scoring Matches (All-Time)
SELECT
    m.season, m.league_shortcut,
    th.team_name AS home_team,
    ta.team_name AS away_team,
    m.home_goals, m.away_goals,
    (m.home_goals + m.away_goals) AS total_goals
FROM fact_match m
JOIN dim_team th ON th.team_id = m.home_team_id
JOIN dim_team ta ON ta.team_id = m.away_team_id
WHERE m.is_finished = 1
ORDER BY total_goals DESC
LIMIT 15;

-- 8. Index Performance Check (Before / After EXPLAIN QUERY PLAN)
CREATE INDEX IF NOT EXISTS idx_fact_match_team_date
    ON fact_match (league_shortcut, season, match_datetime);

EXPLAIN QUERY PLAN
SELECT match_id, match_datetime, home_goals, away_goals
FROM fact_match
WHERE league_shortcut = 'bl1' AND season = 2024
ORDER BY match_datetime;
