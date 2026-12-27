# Bundesliga Match Intelligence

End-to-end football analytics project using **OpenLigaDB** data (2010/11–2025/26, 1. & 2. Bundesliga), stored in **SQLite** and visualized with **Streamlit** and **Plotly**.

## Project Highlights
- **Database (`data/bundesliga.db`):** 9,792 matches, 27,983 goals, 55 teams, 274 venues, 18,972 Elo rating entries, and 18 Monte Carlo simulation rows.
- **SQL Analytics (`sql/03_analysis_queries.sql`):** Rebuilds official league tables with CTEs and `UNION ALL`, validates against official OpenLigaDB points (0 mismatches), tracks HT-to-FT comebacks and 85+ minute goals, analyzes the home-advantage dip, and checks index performance with `EXPLAIN QUERY PLAN`.
- **Interactive Dashboard (`app.py`):**
  1. **League Table (Time Machine)** — Matchday slider + league/season filters.
  2. **Team Profile** — Elo trajectory and top scorers.
  3. **Match Predictor (Elo)** — Head-to-head win/draw/loss probabilities with adjustable home advantage.
  4. **Title Race (Sim)** — 10,000-run Monte Carlo Poisson simulation.
  5. **Home Advantage Lab** — Season-by-season Win/Draw/Loss % trend.
  6. **Data Health** — Row counts and official-table reconciliation.

## How to Run Locally
```bash
pip install -r requirements.txt
python -m streamlit run app.py
```
