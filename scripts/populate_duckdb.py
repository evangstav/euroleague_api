"""Populate a DuckDB database with EuroLeague API data."""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import duckdb  # type: ignore
import pandas as pd

from euroleague_api.boxscore_data import BoxScoreData
from euroleague_api.game_metadata import GameMetadata
from euroleague_api.game_stats import GameStats
from euroleague_api.play_by_play_data import PlayByPlay
from euroleague_api.player_stats import PlayerStats
from euroleague_api.shot_data import ShotData
from euroleague_api.standings import Standings
from euroleague_api.team_stats import TeamStats

LOGGER = logging.getLogger(__name__)

COMMON_KEY_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("seasoncode", "season_code"),
    ("season", "season"),
    ("gamecode", "game_code"),
    ("game_code", "game_code"),
    ("game_id", "game_id"),
    ("round", "round"),
    ("phase", "phase"),
    ("teamcode", "team_code"),
    ("code_team", "team_code"),
    ("codeteam", "team_code"),
    ("team_id", "team_id"),
    ("clubcode", "club_code"),
    ("playerid", "player_id"),
    ("player_id", "player_id"),
    ("playercode", "player_code"),
    ("player", "player"),
    ("hometeam", "home_team"),
    ("awayteam", "away_team"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db-path",
        type=Path,
        default=Path("data/euroleague.duckdb"),
        help="Path to the DuckDB file that will be created or updated.",
    )
    parser.add_argument(
        "--start-season",
        type=int,
        required=True,
        help="Start season (the year in which the season started, e.g. 2016).",
    )
    parser.add_argument(
        "--end-season",
        type=int,
        default=None,
        help="End season (inclusive). Defaults to the start season.",
    )
    parser.add_argument(
        "--competition",
        type=str,
        default="E",
        choices=["E", "U"],
        help="Competition code: 'E' for EuroLeague, 'U' for EuroCup.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="If set, replace the existing database file instead of updating.",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR).",
    )
    return parser.parse_args()


def configure_logging(log_level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def snake_case(name: str) -> str:
    """Convert a string to snake_case."""
    cleaned = name.replace(".", "_").replace("-", "_").replace(" ", "_").replace("/", "_")
    chars: List[str] = []
    for idx, char in enumerate(cleaned):
        if idx > 0 and char.isupper() and cleaned[idx - 1].islower():
            chars.append("_")
        chars.append(char.lower())
    candidate = "".join(chars)
    while "__" in candidate:
        candidate = candidate.replace("__", "_")
    return candidate.strip("_")


def make_serializable(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure complex objects are JSON encoded before ingestion."""
    def convert(value):
        if isinstance(value, (dict, list, set, tuple)):
            return json.dumps(value)
        return value

    converted = df.copy()
    for column in converted.columns:
        if converted[column].dtype == "object":
            converted[column] = converted[column].map(convert)
    return converted


def standardise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of *df* with harmonised column names."""
    rename_map: Dict[str, str] = {}
    for column in df.columns:
        lower = column.lower()
        replacement: Optional[str] = None
        for pattern, target in COMMON_KEY_PATTERNS:
            if pattern in lower:
                replacement = target
                break
        if replacement is None:
            replacement = snake_case(column)
        rename_map[column] = replacement

    harmonised = df.rename(columns=rename_map)

    # Disambiguate duplicates that may appear after renaming
    seen: Dict[str, int] = {}
    new_columns: List[str] = []
    for column in harmonised.columns:
        base = column
        if base in seen:
            seen[base] += 1
            new_columns.append(f"{base}_{seen[base]}")
        else:
            seen[base] = 0
            new_columns.append(base)
    harmonised.columns = new_columns
    return harmonised


def ensure_index_columns(df: pd.DataFrame, required: Iterable[str]) -> pd.DataFrame:
    """Move *required* columns to the front if they exist."""
    columns = list(df.columns)
    front = [column for column in required if column in columns]
    remainder = [column for column in columns if column not in front]
    return df[front + remainder]


def collect_standings(
    standings_client: Standings,
    metadata_client: GameMetadata,
    season: int,
) -> pd.DataFrame:
    rounds_df = metadata_client.get_gamecodes_season(season)
    if rounds_df.empty:
        return pd.DataFrame()
    round_numbers = sorted(rounds_df["Round"].dropna().unique())
    collected: List[pd.DataFrame] = []
    for round_number in round_numbers:
        try:
            df = standings_client.get_standings(season=season, round_number=int(round_number))
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Unable to fetch standings for season %s round %s: %s", season, round_number, exc)
            continue
        if df.empty:
            continue
        df.insert(0, "Season", season)
        df.insert(1, "Round", int(round_number))
        collected.append(df)
    if collected:
        return pd.concat(collected, ignore_index=True)
    return pd.DataFrame()


def collect_season_data(
    season: int,
    competition: str,
    boxscore: BoxScoreData,
    game_metadata: GameMetadata,
    game_stats: GameStats,
    play_by_play: PlayByPlay,
    shot_data: ShotData,
    team_stats_client: TeamStats,
    player_stats_client: PlayerStats,
    standings_client: Standings,
) -> Dict[str, pd.DataFrame]:
    LOGGER.info("Collecting data for season %s", season)
    season_tables: Dict[str, pd.DataFrame] = {}

    season_tables["game_metadata"] = game_metadata.get_game_metadata_single_season(season)
    season_tables["shot_data"] = shot_data.get_game_shot_data_single_season(season)
    season_tables["team_boxscore_stats"] = boxscore.get_game_boxscore_quarter_data_single_season(season)
    season_tables["player_boxscore_stats"] = boxscore.get_player_boxscore_stats_single_season(season)
    season_tables["game_reports"] = game_stats.get_game_reports_single_season(season)
    season_tables["game_stats"] = game_stats.get_game_stats_single_season(season)
    season_tables["game_teams_comparison"] = game_stats.get_game_teams_comparison_single_season(season)
    season_tables["play_by_play"] = play_by_play.get_game_play_by_play_data_single_season(season)

    team_stats_df = team_stats_client.get_team_stats_single_season(
        endpoint="advanced",
        season=season,
        phase_type_code=None,
        statistic_mode="PerGame",
    )
    team_stats_df.insert(0, "Season", season)
    team_stats_df.insert(1, "stat_endpoint", "advanced")
    team_stats_df.insert(2, "stat_mode", "PerGame")
    season_tables["team_stats"] = team_stats_df

    player_stats_df = player_stats_client.get_player_stats_single_season(
        endpoint="advanced",
        season=season,
        phase_type_code=None,
        statistic_mode="Accumulated",
    )
    player_stats_df.insert(0, "Season", season)
    player_stats_df.insert(1, "stat_endpoint", "advanced")
    player_stats_df.insert(2, "stat_mode", "Accumulated")
    season_tables["player_stats"] = player_stats_df

    standings_df = collect_standings(standings_client, game_metadata, season)
    season_tables["standings"] = standings_df

    return season_tables


def persist_tables(connection: duckdb.DuckDBPyConnection, tables: Dict[str, pd.DataFrame]) -> None:
    for name, df in tables.items():
        if df is None or df.empty:
            LOGGER.warning("Table %s is empty – skipping storage.", name)
            continue
        LOGGER.info("Writing %s rows to table '%s'", len(df), name)
        harmonised = standardise_columns(make_serializable(df))
        harmonised = ensure_index_columns(harmonised, ["season", "round", "game_code", "team_code", "player_id"])
        connection.register("temp_df", harmonised)
        connection.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM temp_df")
        connection.unregister("temp_df")


def main() -> None:
    args = parse_args()
    configure_logging(args.log_level)

    if args.end_season is None:
        args.end_season = args.start_season
    if args.end_season < args.start_season:
        raise ValueError("end-season must be greater than or equal to start-season")

    if args.overwrite and args.db_path.exists():
        LOGGER.info("Removing existing database at %s", args.db_path)
        args.db_path.unlink()

    if not args.db_path.parent.exists():
        args.db_path.parent.mkdir(parents=True, exist_ok=True)

    boxscore = BoxScoreData(args.competition)
    game_metadata = GameMetadata(args.competition)
    game_stats = GameStats(args.competition)
    play_by_play = PlayByPlay(args.competition)
    shot_data = ShotData(args.competition)
    team_stats_client = TeamStats(args.competition)
    player_stats_client = PlayerStats(args.competition)
    standings_client = Standings(args.competition)

    season_tables: Dict[str, List[pd.DataFrame]] = {}

    for season in range(args.start_season, args.end_season + 1):
        tables = collect_season_data(
            season,
            args.competition,
            boxscore,
            game_metadata,
            game_stats,
            play_by_play,
            shot_data,
            team_stats_client,
            player_stats_client,
            standings_client,
        )
        for name, df in tables.items():
            if name not in season_tables:
                season_tables[name] = []
            if df is not None and not df.empty:
                season_tables[name].append(df)

    merged_tables: Dict[str, pd.DataFrame] = {}
    for name, frames in season_tables.items():
        if not frames:
            LOGGER.warning("No data collected for table %s", name)
            continue
        merged_tables[name] = pd.concat(frames, ignore_index=True)

    LOGGER.info("Opening DuckDB connection at %s", args.db_path)
    connection = duckdb.connect(str(args.db_path))
    try:
        persist_tables(connection, merged_tables)
    finally:
        connection.close()

    LOGGER.info("DuckDB population complete.")


if __name__ == "__main__":
    main()
