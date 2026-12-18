import argparse
import sys
from typing import Any, Optional
from dotenv import dotenv_values

from .config_schema import CONFIG_SCHEMA


def schema_typecast(val: Any, var_name: str) -> Any:
    """
    Type-casts a variable with a given name and returns it as the correct type.
    Types are defined in config_schema.py.
    """
    # If value is None, return None without type casting
    if val is None:
        return None

    typecast_function = CONFIG_SCHEMA.get(var_name, None)

    if var_name not in CONFIG_SCHEMA or typecast_function is None:
        raise AttributeError(
            f"Variable with name <{var_name}> not found in config schema!"
        )

    # Boolean variables need special treatment
    if type(val) is bool:
        return val

    if typecast_function is bool:
        if val is not None:
            return val.lower() in ("true", "1", "yes")
        return False

    return typecast_function(val)


class Config:
    _instance = None
    _initialized = False

    # Type declarations
    lag: int
    fib_factor: float
    zigzag_method: str
    structure_engine: str = "bulk"
    timeframe: str
    rr: float
    stoploss_coeff: float
    atr_correction: bool
    atr_correction_factor: float = 1.2
    block_atr_filter_coeff: float = 1.5  # Zero disables the ATR height filter.
    target_count: int
    stoploss_setup_function: str
    min_block_height_percentage: float
    max_block_height_percentage: float
    refined_block_height_percentage: float
    block_types: str
    max_bounces: int
    bounce_target_threshold: int
    base_capital_usdt: float = 10
    dynamic_capital: bool
    stop_loss_percent_of_base_capital: float = 30.0
    leverage: float
    dynamic_leverage: bool = True
    leverage_type: str
    startup_n_days: int
    calc_interval: float
    binance_ws_endpoint: str
    telegram_api_endpoint: str
    live_sim_tick_interval: float
    binance_cache_retry_interval: float
    binance_cache_max_retries: int
    binance_cache_resync_buffer: int
    telegram_api_max_retries: int
    telegram_api_base_retry_interval: float
    telegram_api_send_message_delay: float
    ws_error_retry_interval: float
    ws_error_max_retries: int
    validation: bool
    signal_proximity_check: bool
    signal_proximity_check_percent: int
    chart_data_write_interval: float
    proxy_server: Optional[str] = None
    dev: Optional[bool] = False

    # Credentials
    TG_BOT_AUTH_TOKEN: str
    TG_DEV_CHANNEL_ID: str
    TG_PROD_CHANNEL_ID: str

    # Runtime args
    clear_logs: bool
    clear_state: bool
    clear_klines: bool
    dry: bool
    shutdown: bool
    cancel_mode: bool
    clean: bool
    symbols_filename: str
    direction: str
    block_formation_waiting_method: str = "price_close"
    # None-like values disable the check; supported values are level_stoploss and level_block.
    block_preformation_check_method: Optional[str] = None
    backtest_output_dir: Optional[str] = None
    cid: Optional[
        str
    ]  # The channel ID that overrides both TG_DEV_CHANNEL_ID and TG_PROD_CHANNEL_ID
    config_file: str  # The config file to use

    def _get_args(self):
        argument_parser = argparse.ArgumentParser("ST2 Runtime args")

        argument_parser.add_argument(
            "--clear_logs", action="store_true"
        )  # Clears the logs
        argument_parser.add_argument(
            "--clear_state", action="store_true"
        )  # Clears the state files
        argument_parser.add_argument(
            "--clear_klines",
            action="store_true",
        )  # Clears the KLines files
        argument_parser.add_argument(
            "--dry",
            action="store_true",
            help="Doesn't post anything to any Telegram channel, for debugging purposes.",
        )
        argument_parser.add_argument(
            "-c",
            "--clean",
            action="store_true",
            help="Clears all caches and logs before running.",
        )  # Cleans everything
        argument_parser.add_argument(
            "--shutdown",
            action="store_true",
            help="Shuts down the host system after the backtest and outputs finish.",
        )
        argument_parser.add_argument(
            "-cm",
            "--cancel-mode",
            dest="cancel_mode",
            action="store_true",
            help="Print cancellation commands for all configured symbols and exit.",
        )
        argument_parser.add_argument(
            "-s",
            "--symbols_filename",
            default="symbols.csv",
            help="Name of the CSV file containing the symbols in data/symbol_lists",
        )
        argument_parser.add_argument(
            "-d",
            "--direction",
            choices=["long", "short", "both"],
            default=None,
            help="Limit the positions to one direction only.",
        )
        argument_parser.add_argument(
            "-t",
            "--timeframe",
            choices=["1m", "5m", "15m", "30m", "1h", "4h"],
            default="15m",
            help="Override the timeframe config from the .env.config file.",
        )
        argument_parser.add_argument(
            "--cid",
            default=None,
            help="Override the channel ID configurations from the .env.secret file.",
        )
        argument_parser.add_argument(
            "--backtest_output_dir",
            default=None,
            help=(
                "Base directory for backtest outputs. If a simple folder name is "
                "provided, it will be created under outputs/."
            ),
        )
        argument_parser.add_argument(
            "--config",
            "--config_file",
            dest="config_file",
            default=".env.config",
            help="Path to the configuration file to use (default: .env.config)",
        )

        return argument_parser.parse_args()

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(Config, cls).__new__(cls)

        return cls._instance

    def __init__(
        self,
        config_env_path: str = ".env.config",
        misc_env_path: str = ".env.misc",
        misc_local_env_path: str = ".env.misc.local",
        secret_env_path: str = ".env.secret",
    ):
        if Config._initialized:
            return

        args = self._get_args()

        # Use the config file path from runtime arguments
        config_env_path = args.config_file

        misc_values = dotenv_values(misc_env_path)
        misc_local_values = dotenv_values(misc_local_env_path)
        secret_values = dotenv_values(secret_env_path)

        config_values = dotenv_values(config_env_path)

        for key, value in config_values.items():
            self.__setattr__(key, schema_typecast(value, key))

        for key, value in misc_values.items():
            self.__setattr__(key, schema_typecast(value, key))

        for key, value in secret_values.items():
            self.__setattr__(key, schema_typecast(value, key))

        for key, value in misc_local_values.items():
            self.__setattr__(key, schema_typecast(value, key))

        for key, value in args.__dict__.items():
            self.__setattr__(key, schema_typecast(value, key))

        Config._initialized = True

    def __repr__(self):
        output = "Current config:\n"
        for key, value in self.__dict__.items():
            output += f"\t{key}: {value}\n"

        return output

    @property
    def run_id(self) -> str:
        """
        Creates a run_id based on the runtime arguments provided.
        """
        # Map of arg flags (both short and long) to their canonical names
        arg_mapping = {
            "-s": "symbols_filename",
            "--symbols_filename": "symbols_filename",
            "-d": "direction",
            "--direction": "direction",
            "-t": "timeframe",
            "--timeframe": "timeframe",
            "--cid": "cid",
            "--backtest_output_dir": "backtest_output_dir",
            "--config": "config_file",
            "--config_file": "config_file",
        }

        args_provided = set()
        for arg in sys.argv:
            if arg in arg_mapping:
                args_provided.add(arg_mapping[arg])

        parts = []

        if "symbols_filename" in args_provided:
            parts.append("s-" + self.symbols_filename.replace(".csv", ""))

        if "timeframe" in args_provided:
            parts.append("t-" + self.timeframe)

        if "direction" in args_provided:
            parts.append("d-" + self.direction)

        if "cid" in args_provided:
            if self.cid is not None:
                parts.append("cid-" + self.cid)

        if "config_file" in args_provided:
            if self.config_file is not None:
                parts.append(
                    "cfg-"
                    + self.config_file.replace(".env.", "").replace(".config", "")
                )

        return ".".join(parts) if parts else "default"
