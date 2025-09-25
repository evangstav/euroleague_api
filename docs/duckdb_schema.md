# DuckDB schema

The [`scripts/populate_duckdb.py`](../scripts/populate_duckdb.py) helper collects game,
team and player level data from the EuroLeague API and stores it into a DuckDB database.
Column names are normalised so that shared identifiers (`season`, `game_code`,
`team_code`, `player_id`, …) can be used to join tables across the dataset.

## Entity relationship overview

```mermaid
erDiagram
    game_metadata {
        int season
        int round
        int game_code
        string phase
        string home_team_code
        string away_team_code
    }
    game_reports {
        int season
        int game_code
        string team_code
    }
    game_stats {
        int season
        int game_code
        string team_code
    }
    game_teams_comparison {
        int season
        int game_code
        string team_code
    }
    play_by_play {
        int season
        int game_code
        string team_code
        string player_id
    }
    shot_data {
        int season
        int game_code
        string team_code
        string player_id
    }
    team_boxscore_stats {
        int season
        int game_code
        string team_code
    }
    player_boxscore_stats {
        int season
        int game_code
        string team_code
        string player_id
    }
    team_stats {
        int season
        string team_code
        string stat_endpoint
        string stat_mode
    }
    player_stats {
        int season
        string player_id
        string team_code
        string stat_endpoint
        string stat_mode
    }
    standings {
        int season
        int round
        string team_code
    }

    game_metadata ||--o{ game_reports : "season & game_code"
    game_metadata ||--o{ game_stats : "season & game_code"
    game_metadata ||--o{ game_teams_comparison : "season & game_code"
    game_metadata ||--o{ play_by_play : "season & game_code"
    game_metadata ||--o{ shot_data : "season & game_code"
    game_metadata ||--o{ team_boxscore_stats : "season & game_code"
    game_metadata ||--o{ player_boxscore_stats : "season & game_code"
    team_boxscore_stats }o--|| team_stats : "season & team_code"
    player_boxscore_stats }o--|| player_stats : "season & player_id"
    standings }o--|| team_stats : "season & team_code"
```

## Table summary

- **game_metadata** – schedule and venue information for every game.
- **game_reports** – final game report information, including result summaries.
- **game_stats** – post-game team statistics (scores, shooting splits, etc.).
- **game_teams_comparison** – pre-game comparison numbers for each matchup.
- **play_by_play** – play-level log including time, player and action codes.
- **shot_data** – individual shot attempts with spatial and outcome metadata.
- **team_boxscore_stats** – quarter-by-quarter team box score aggregates.
- **player_boxscore_stats** – player level box score totals for every game.
- **team_stats** – season level advanced statistics per team (endpoint/mode flags stored alongside).
- **player_stats** – season level advanced statistics per player.
- **standings** – round-by-round standings snapshots for every season.

All tables expose the shared keys highlighted in the diagram so that analysts can
join granular play-level data with game metadata or season aggregates.
