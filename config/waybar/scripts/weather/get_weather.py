#!/usr/bin/env python3
"""
Waybar weather (Open-Meteo.com)
- Text: current temp + icon (colored via <span>)
- Tooltip: current details + next N hours table + up to 16-day table
- Self-contained with embedded WMO weather icons, UI icons, and settings defaults
- Still honors weather_settings.jsonc (and optional icon JSON overrides) if present
- Emits Waybar JSON (set return-type=json, markup=true)
"""

from datetime import datetime, timezone
import html
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import urllib.parse
import urllib.request

SCRIPT_DIR = Path(__file__).resolve().parent

DEFAULT_WEATHER_ICONS = {
    0: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "☀️", "icon-emoji-night": "🌙"},
    1: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌤️", "icon-emoji-night": "🌙"},
    2: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "⛅", "icon-emoji-night": "☁️"},
    3: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "☁️", "icon-emoji-night": "☁️"},
    45: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌫️", "icon-emoji-night": "🌫️"},
    48: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌫️", "icon-emoji-night": "🌫️"},
    51: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌦️", "icon-emoji-night": "🌧️"},
    53: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌦️", "icon-emoji-night": "🌧️"},
    55: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    56: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    57: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    61: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    63: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    65: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    66: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    67: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    71: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌨️", "icon-emoji-night": "🌨️"},
    73: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌨️", "icon-emoji-night": "🌨️"},
    75: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "❄️", "icon-emoji-night": "❄️"},
    77: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "❄️", "icon-emoji-night": "❄️"},
    80: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌦️", "icon-emoji-night": "🌧️"},
    81: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    82: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌧️", "icon-emoji-night": "🌧️"},
    85: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "🌨️", "icon-emoji-night": "🌨️"},
    86: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "❄️", "icon-emoji-night": "❄️"},
    95: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "⛈️", "icon-emoji-night": "⛈️"},
    96: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "⛈️", "icon-emoji-night": "⛈️"},
    99: {"icon-nerd": "", "icon-nerd-night": "", "icon-emoji": "⛈️", "icon-emoji-night": "⛈️"},
}

DEFAULT_UI_ICONS = {
    "nerd": {
        "thermometer": {
            "very_cold": "",
            "cold": "",
            "chilly": "",
            "neutral": "",
            "warm": "",
            "hot": "",
        },
        "precipitation": {
            "low": "",
            "high": "",
        },
        "sun": {
            "rise": "",
            "set": "",
        },
        "clock": "",
        "calendar": "",
        "hour": {
            "1": "  ",
            "2": "  ",
            "3": "  ",
            "4": "  ",
            "5": "  ",
            "6": "  ",
            "7": "  ",
            "8": "  ",
            "9": "  ",
            "10": "  ",
            "11": "  ",
            "12": "  ",
        },
        "moon": {
            "new": "",
            "waxing_crescent": "",
            "first_quarter": "",
            "waxing_gibbous": "",
            "full": "",
            "waning_gibbous": "",
            "last_quarter": "",
            "waning_crescent": "",
        },
    },
    "emoji": {
        "thermometer": {
            "very_cold": "🥶",
            "cold": "❄️",
            "chilly": "🧥",
            "neutral": "🌡️",
            "warm": "☀️",
            "hot": "🔥",
        },
        "precipitation": {
            "low": "💧",
            "high": "🌧️",
        },
        "sun": {
            "rise": "🌅",
            "set": "🌇",
        },
        "clock": "🕒",
        "calendar": "📅",
        "hour": {
            "1": "🕐",
            "2": "🕑",
            "3": "🕒",
            "4": "🕓",
            "5": "🕔",
            "6": "🕕",
            "7": "🕖",
            "8": "🕗",
            "9": "🕘",
            "10": "🕙",
            "11": "🕚",
            "12": "🕛",
        },
        "moon": {
            "new": "🌑",
            "waxing_crescent": "🌒",
            "first_quarter": "🌓",
            "waxing_gibbous": "🌔",
            "full": "🌕",
            "waning_gibbous": "🌖",
            "last_quarter": "🌗",
            "waning_crescent": "🌘",
        },
    },
}

WMO_CODE_DESCRIPTIONS = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


class Utils:
    @staticmethod
    def load_json(path: Path):
        content = path.read_text(encoding="utf-8")
        # Strip // line comments outside of JSON string literals
        cleaned = re.sub(
            r'("(?:\\.|[^"\\])*")|//[^\r\n]*',
            lambda m: m.group(1) if m.group(1) else "",
            content,
        )
        return json.loads(cleaned)

    @staticmethod
    def parse_int(val, default: int = 0) -> int:
        if val is None or val == "":
            return default
        try:
            return int(float(val))
        except (ValueError, TypeError):
            return default

    @staticmethod
    def parse_float(val, default: float = 0.0) -> float:
        if val is None or val == "":
            return default
        try:
            return float(val)
        except (ValueError, TypeError):
            return default

    @staticmethod
    def fmt_hour(dt: datetime, time_format: str = None, hour_display: str = None) -> str:
        fmt = time_format or Config.time_format()
        mode = hour_display or Config.hour_display()

        if fmt == "12h":
            number_str = dt.strftime("%I %p").lower()
        else:
            number_str = dt.strftime("%H")

        icon_str = Icons.get_clock_icon(dt.hour)

        if mode == "icons":
            if icon_str:
                styled = Icons.style_icon(
                    icon_str, Config.colors()["primary"], Config.pongo_size()["small"]
                ).rstrip()
                return f"{styled} {dt.strftime('%p').lower()}"
            return number_str
        elif mode == "both":
            if icon_str:
                styled = Icons.style_icon(
                    icon_str, Config.colors()["primary"], Config.pongo_size()["small"]
                ).rstrip()
                return f"{styled} {number_str}"
            return number_str
        return number_str


class Config:
    settings = {
        "colors": {
            "primary": "#5D8BBB",
            "very_cold": "#36A5CA",
            "cold": "#6DCEEB",
            "chilly": "#BEEEB8",
            "neutral": "#7FCF78",
            "warm": "#F0E68C",
            "hot": "#FF7979",
            "pop_low": "#EAD7FF",
            "pop_med": "#CFA7FF",
            "pop_high": "#BC85FF",
            "pop_vhigh": "#A855F7",
            "divider": "#24364D",
        },
        "icon_type": "nerd",
        "icon_position": "left",
        "font_size": 14,
        "unit": "Fahrenheit",
        "hourly_number_of_hours": 12,
        "daily_number_of_days": 10,
        "snapshot_number_of_days": 2,
        "latitude": "auto",
        "longitude": "auto",
        "refresh_interval": 900,
        "time_format": "24h",
        "hour_display": "number",
        "color_weather_icons": False,
        "weather_colors": {},
        "pongo_size": {},
    }

    SIMPLE_KEYS = [
        "icon_type",
        "icon_position",
        "font_size",
        "unit",
        "hourly_number_of_hours",
        "daily_number_of_days",
        "snapshot_number_of_days",
        "latitude",
        "longitude",
        "refresh_interval",
        "time_format",
        "hour_display",
        "color_weather_icons",
    ]

    @classmethod
    def update_pongo_sizes(cls):
        sz = cls.settings["font_size"]
        cls.settings["pongo_size"] = {
            "small": (sz - 2) * 1000,
            "medium": sz * 1000,
            "large": (sz + 2) * 1000,
            "xlarge": (sz + 17) * 1000,
        }

    @classmethod
    def init(cls):
        cfg_path = SCRIPT_DIR / "weather_settings.jsonc"
        if cfg_path.exists():
            user_config = Utils.load_json(cfg_path)
            if not isinstance(user_config, dict):
                raise ValueError("weather_settings.jsonc must be a JSON object")

            if isinstance(user_config.get("colors"), dict):
                cls.settings["colors"].update(user_config["colors"])

            if isinstance(user_config.get("weather_colors"), dict):
                cls.settings["weather_colors"].update(user_config["weather_colors"])

            for key in cls.SIMPLE_KEYS:
                if key in user_config:
                    cls.settings[key] = user_config[key]

        cls.update_pongo_sizes()

        cls.settings["hourly_number_of_hours"] = max(
            1, min(int(cls.settings["hourly_number_of_hours"]), 24)
        )
        cls.settings["snapshot_number_of_days"] = max(
            1, min(int(cls.settings["snapshot_number_of_days"]), 3)
        )

    @classmethod
    def colors(cls):
        return cls.settings["colors"]

    @classmethod
    def pongo_size(cls):
        return cls.settings["pongo_size"]

    @classmethod
    def icon_type(cls):
        return cls.settings["icon_type"]

    @classmethod
    def time_format(cls):
        return cls.settings["time_format"]

    @classmethod
    def hour_display(cls):
        return cls.settings["hour_display"]

    @classmethod
    def unit_c(cls):
        return cls.settings["unit"] == "Celsius"

    @classmethod
    def unit(cls):
        return "°C" if cls.unit_c() else "°F"

    @classmethod
    def precip_unit(cls):
        return "mm" if cls.unit_c() else "in"


Config.update_pongo_sizes()


class Icons:
    _icon_map = []
    _ui_icons = {}

    @classmethod
    def init(cls, icon_type: str):
        cls._icon_map = cls._load_icon_map()
        all_ui = DEFAULT_UI_ICONS
        ui_path = SCRIPT_DIR / "ui_icons.json"
        if ui_path.exists():
            try:
                loaded = Utils.load_json(ui_path)
                if isinstance(loaded, dict):
                    all_ui = loaded
            except Exception:
                pass
        cls._ui_icons = all_ui.get(icon_type) or all_ui.get("nerd", {})

    @classmethod
    def _load_icon_map(cls):
        w_path = SCRIPT_DIR / "weather_icons.json"
        if w_path.exists():
            try:
                data = Utils.load_json(w_path)
                if isinstance(data, list) and data:
                    return data
            except Exception:
                pass
        return [{"code": k, **v} for k, v in DEFAULT_WEATHER_ICONS.items()]

    @classmethod
    def get_ui(cls, key: str):
        acc = cls._ui_icons
        for part in key.split("."):
            if isinstance(acc, dict):
                acc = acc.get(part)
            else:
                return None
        return acc

    @classmethod
    def get_clock_icon(cls, hour: int):
        clock_hour = hour % 12
        if clock_hour == 0:
            clock_hour = 12
        return cls.get_ui(f"hour.{clock_hour}")

    @classmethod
    def weather_icon(cls, code: int, is_day: bool) -> str:
        code = int(code)
        itype = Config.icon_type()
        icon_key = f"icon-{itype}" if is_day else f"icon-{itype}-night"
        fallback_key = f"icon-{itype}"

        for item in cls._icon_map:
            if int(item.get("code", -1)) == code:
                return item.get(icon_key) or item.get(fallback_key) or ""
        return ""

    @classmethod
    def weather_color(cls, code: int, is_day: bool) -> str:
        if not Config.settings["color_weather_icons"]:
            return Config.colors()["primary"]

        code = int(code)
        color_key = None
        if code in (0, 1):
            color_key = "clear_day" if is_day else "clear_night"
        elif code == 2:
            color_key = "partly_cloudy_day" if is_day else "partly_cloudy_night"
        elif code == 3:
            color_key = "overcast"
        elif code in (45, 48):
            color_key = "fog"
        elif code in (51, 53, 55, 56):
            color_key = "drizzle"
        elif code in (57, 66, 67):
            color_key = "freezing_rain"
        elif code in (61, 63, 80, 81):
            color_key = "rain"
        elif code in (65, 82):
            color_key = "heavy_rain"
        elif code in (71, 73, 85):
            color_key = "snow"
        elif code in (75, 77, 86):
            color_key = "heavy_snow"
        elif code in (95, 96, 99):
            color_key = "thunderstorm"

        if color_key:
            return Config.settings["weather_colors"].get(color_key) or Config.colors()["primary"]
        return Config.colors()["primary"]

    @staticmethod
    def style_icon(glyph: str, color: str = None, size: int = None) -> str:
        color = color or Config.colors()["primary"]
        size = size or Config.pongo_size()["medium"]
        return f"<span foreground='{color}' size='{size}'>{glyph} </span>"


class Temperature:
    SEASONAL_BIAS = os.environ.get("SEASONAL_BIAS", "1") == "1"
    SUMMER_MONTHS = range(5, 10)
    SHOULDER_MONTHS = (3, 4, 10)
    DEFAULT_VERY_COLD_C = 5
    DEFAULT_VERY_COLD_F = 41
    COLD_C = 18
    COLD_F = 65

    _unit = "°C"
    _seasonal_bias = True
    _month = datetime.now().month
    _bands = []

    @classmethod
    def init(cls, unit: str, bias: bool, month: int = None):
        cls._unit = unit
        cls._seasonal_bias = bias
        cls._month = month or datetime.now().month
        cls._bands = cls._build_bands()

    @classmethod
    def _celsius(cls) -> bool:
        return str(cls._unit).strip().startswith("°C")

    @classmethod
    def _calc_very_cold_c(cls) -> int:
        if cls._month in cls.SUMMER_MONTHS:
            return 10
        if cls._month in cls.SHOULDER_MONTHS:
            return 8
        return cls.DEFAULT_VERY_COLD_C

    @classmethod
    def _calc_very_cold_limit(cls) -> int:
        if not cls._seasonal_bias:
            return cls.DEFAULT_VERY_COLD_C if cls._celsius() else cls.DEFAULT_VERY_COLD_F
        c_lim = cls._calc_very_cold_c()
        return c_lim if cls._celsius() else round((c_lim * 9.0 / 5.0) + 32)

    @classmethod
    def _build_bands(cls):
        vc = cls._calc_very_cold_limit()
        c = Config.colors()
        if cls._celsius():
            limits = [vc, cls.COLD_C, 19, 24, 29, math.inf]
        else:
            limits = [vc, cls.COLD_F, 66, 76, 85, math.inf]

        styles = [
            (Icons.get_ui("thermometer.very_cold"), c["very_cold"]),
            (Icons.get_ui("thermometer.cold"), c["cold"]),
            (Icons.get_ui("thermometer.chilly"), c["chilly"]),
            (Icons.get_ui("thermometer.neutral"), c["neutral"]),
            (Icons.get_ui("thermometer.warm"), c["warm"]),
            (Icons.get_ui("thermometer.hot"), c["hot"]),
        ]
        return [(lim, glyph, col) for lim, (glyph, col) in zip(limits, styles)]

    @classmethod
    def color(cls, temp: float) -> str:
        for limit, _glyph, col in cls._bands:
            if temp < limit:
                return col
        return Config.colors()["hot"]


class Precipitation:
    POP_ALERT_THRESHOLD = 60

    @staticmethod
    def color(pop: int) -> str:
        pop = max(0, min(int(pop), 100))
        c = Config.colors()
        if pop < 30:
            return c["pop_low"]
        if pop < 60:
            return c["pop_med"]
        if pop < 80:
            return c["pop_high"]
        return c["pop_vhigh"]

    @classmethod
    def icon(cls, pop: int):
        key = "precipitation.high" if pop >= cls.POP_ALERT_THRESHOLD else "precipitation.low"
        return Icons.get_ui(key)


class MoonPhase:
    KNOWN_NEW_MOON = datetime(2000, 1, 6, 18, 14, 0, tzinfo=timezone.utc)
    LUNAR_CYCLE = 29.530588861

    @classmethod
    def calculate_phase(cls, date_str: str) -> float:
        dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        days_since = (dt - cls.KNOWN_NEW_MOON).total_seconds() / 86400.0
        return ((days_since % cls.LUNAR_CYCLE) / cls.LUNAR_CYCLE) % 1.0

    @staticmethod
    def phase_name(phase) -> str:
        if phase is None:
            return "Unknown"
        p = float(phase)
        if p < 0.0625 or p >= 0.9375:
            return "New Moon"
        if p < 0.1875:
            return "Waxing Crescent"
        if p < 0.3125:
            return "First Quarter"
        if p < 0.4375:
            return "Waxing Gibbous"
        if p < 0.5625:
            return "Full Moon"
        if p < 0.6875:
            return "Waning Gibbous"
        if p < 0.8125:
            return "Last Quarter"
        if p < 0.9375:
            return "Waning Crescent"
        return "Unknown"

    @staticmethod
    def icon_key(phase) -> str:
        if phase is None:
            return "moon.new"
        p = float(phase)
        if p < 0.0625 or p >= 0.9375:
            return "moon.new"
        if p < 0.1875:
            return "moon.waxing_crescent"
        if p < 0.3125:
            return "moon.first_quarter"
        if p < 0.4375:
            return "moon.waxing_gibbous"
        if p < 0.5625:
            return "moon.full"
        if p < 0.6875:
            return "moon.waning_gibbous"
        if p < 0.8125:
            return "moon.last_quarter"
        if p < 0.9375:
            return "moon.waning_crescent"
        return "moon.new"

    @classmethod
    def icon(cls, phase, color: str = None, size: int = None) -> str:
        glyph = Icons.get_ui(cls.icon_key(phase))
        color = color or Config.settings["weather_colors"].get("clear_night") or Config.colors()["primary"]
        size = size or Config.pongo_size()["small"]
        return Icons.style_icon(glyph, color, size)

    @classmethod
    def format_phase(cls, phase) -> str:
        if phase is None:
            return "N/A"
        pct = round(float(phase) * 100)
        return f"{pct}% ({cls.phase_name(phase)})"


class WeatherMode:
    DEFAULT = "default"
    WEEKVIEW = "weekview"
    MODES = [DEFAULT, WEEKVIEW]

    @classmethod
    def _file_path(cls) -> Path:
        state_home = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
        d = Path(state_home) / "waybar"
        d.mkdir(parents=True, exist_ok=True)
        return d / "weather_mode"

    @classmethod
    def get(cls) -> str:
        try:
            mode = cls._file_path().read_text(encoding="utf-8").strip()
            return mode if mode in cls.MODES else cls.DEFAULT
        except FileNotFoundError:
            return cls.DEFAULT

    @classmethod
    def set(cls, mode: str):
        if mode in cls.MODES:
            cls._file_path().write_text(mode, encoding="utf-8")

    @classmethod
    def cycle(cls, direction: str = "next"):
        idx = cls.MODES.index(cls.get())
        step = -1 if direction == "prev" else 1
        cls.set(cls.MODES[(idx + step) % len(cls.MODES)])


class CacheManager:
    @classmethod
    def _cache_path(cls) -> Path:
        state_home = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
        d = Path(state_home) / "waybar"
        d.mkdir(parents=True, exist_ok=True)
        return d / "weather_cache.json"

    @classmethod
    def load_cache(cls):
        p = cls._cache_path()
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    @classmethod
    def fresh(cls, refresh_interval: int = 900) -> bool:
        cache = cls.load_cache()
        if not cache or "timestamp" not in cache:
            return False
        return (int(time.time()) - int(cache["timestamp"])) < refresh_interval

    @classmethod
    def settings_match(cls, settings: dict) -> bool:
        cache = cls.load_cache()
        if not cache or "settings" not in cache or "units" not in cache:
            return False
        cs = cache["settings"]
        cu = cache["units"]
        return (
            str(settings["latitude"]) == str(cs.get("latitude"))
            and str(settings["longitude"]) == str(cs.get("longitude"))
            and str(settings["unit"]) == str(cs.get("unit"))
            and str(Config.time_format()) == str(cu.get("time_format"))
        )

    @classmethod
    def save_cache(cls, location: dict, weather_data: dict, units: dict, settings: dict):
        serializable_wd = json.loads(json.dumps(weather_data, default=str))
        payload = {
            "timestamp": int(time.time()),
            "settings": {
                "latitude": settings["latitude"],
                "longitude": settings["longitude"],
                "unit": settings["unit"],
            },
            "location": location,
            "weather_data": serializable_wd,
            "units": units,
        }
        try:
            cls._cache_path().write_text(json.dumps(payload), encoding="utf-8")
        except Exception as exc:
            if os.environ.get("DEBUG"):
                print(f"Cache write failed: {exc}", file=sys.stderr)


class ForecastData:
    @classmethod
    def resolve_location(cls, settings: dict) -> dict:
        if str(settings["latitude"]) == "auto" or str(settings["longitude"]) == "auto":
            geo = cls.fetch_location_from_ip()
            return {
                "lat": geo["lat"],
                "lon": geo["lon"],
                "location_name": geo["location_name"],
            }
        return {
            "lat": Utils.parse_float(settings["latitude"]),
            "lon": Utils.parse_float(settings["longitude"]),
            "location_name": None,
        }

    @staticmethod
    def fetch_location_from_ip() -> dict:
        url = "http://ip-api.com"
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "lat": Utils.parse_float(data.get("lat")),
            "lon": Utils.parse_float(data.get("lon")),
            "location_name": f"{data.get('city')}, {data.get('regionName')}, {data.get('country')}",
        }

    @staticmethod
    def fetch_openmeteo_forecast(lat: float, lon: float, unit_c: bool, daily_days: int = 16) -> dict:
        params = {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,apparent_temperature,is_day,precipitation,weather_code",
            "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,is_day",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,sunrise,sunset",
            "temperature_unit": "celsius" if unit_c else "fahrenheit",
            "precipitation_unit": "mm" if unit_c else "inch",
            "timezone": "auto",
            "forecast_days": daily_days,
        }
        url = f"https://open-meteo.com?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(url, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    @staticmethod
    def extract_current(blob: dict, location_name: str = None) -> dict:
        cur = blob["current"]
        code = int(cur["weather_code"])
        return {
            "timezone": blob.get("timezone"),
            "location_name": location_name,
            "cond": WMO_CODE_DESCRIPTIONS.get(code, "Unknown"),
            "code": code,
            "temp": Utils.parse_float(cur["temperature_2m"]),
            "feels": Utils.parse_float(cur["apparent_temperature"]),
            "precip_amt": Utils.parse_float(cur["precipitation"]),
            "is_day": Utils.parse_int(cur["is_day"], 1),
            "now_local": datetime.fromisoformat(cur["time"]),
        }

    @staticmethod
    def build_next_hours(blob: dict, now_local: datetime, limit: int) -> list:
        hourly = blob["hourly"]
        hours_list = []
        for i, t_str in enumerate(hourly["time"]):
            dt = datetime.fromisoformat(t_str)
            code = int(hourly["weather_code"][i])
            hours_list.append(
                {
                    "dt": dt,
                    "temp": Utils.parse_float(hourly["temperature_2m"][i]),
                    "pop": Utils.parse_int(hourly["precipitation_probability"][i]),
                    "precip": Utils.parse_float(hourly["precipitation"][i]),
                    "cond": WMO_CODE_DESCRIPTIONS.get(code, "Unknown"),
                    "code": code,
                    "is_day": Utils.parse_int(hourly["is_day"][i], 1),
                }
            )
        lim = max(0, limit)
        nxt = [h for h in hours_list if h["dt"] >= now_local][:lim]
        return nxt if nxt else hours_list[:lim]

    @staticmethod
    def build_next_days(blob: dict, max_days: int = 16) -> list:
        daily = blob["daily"]
        days = []
        for i, d_str in enumerate(daily["time"][:max_days]):
            code = int(daily["weather_code"][i])
            days.append(
                {
                    "date": d_str,
                    "max": Utils.parse_float(daily["temperature_2m_max"][i]),
                    "min": Utils.parse_float(daily["temperature_2m_min"][i]),
                    "cond": WMO_CODE_DESCRIPTIONS.get(code, "Unknown"),
                    "code": code,
                    "precip": Utils.parse_float(daily["precipitation_sum"][i]),
                    "pop": Utils.parse_int(daily["precipitation_probability_max"][i]),
                    "sunrise": daily["sunrise"][i],
                    "sunset": daily["sunset"][i],
                    "moon_phase": MoonPhase.calculate_phase(d_str),
                }
            )
        return days

    @staticmethod
    def build_next_3days_detailed(blob: dict, now_local: datetime, num_days: int = 3) -> list:
        hourly = blob["hourly"]
        today = now_local.strftime("%Y-%m-%d")
        rows = []
        picked_dates = set()

        for i, t_str in enumerate(hourly["time"]):
            dt = datetime.fromisoformat(t_str)
            d_str = dt.strftime("%Y-%m-%d")
            if d_str <= today or dt.hour % 3 != 0:
                continue
            picked_dates.add(d_str)
            if len(picked_dates) > num_days:
                break
            code = int(hourly["weather_code"][i])
            rows.append(
                {
                    "date": d_str,
                    "dt": dt,
                    "temp": Utils.parse_float(hourly["temperature_2m"][i]),
                    "pop": Utils.parse_int(hourly["precipitation_probability"][i]),
                    "precip": Utils.parse_float(hourly["precipitation"][i]),
                    "cond": WMO_CODE_DESCRIPTIONS.get(code, "Unknown"),
                    "code": code,
                    "is_day": Utils.parse_int(hourly["is_day"][i], 1),
                }
            )
        return sorted(rows, key=lambda r: (r["date"], r["dt"]))

    @staticmethod
    def build_astro_by_date(days: list) -> dict:
        out = {}
        for d in days:
            sr = datetime.fromisoformat(d["sunrise"]).strftime("%H:%M") if d.get("sunrise") else ""
            ss = datetime.fromisoformat(d["sunset"]).strftime("%H:%M") if d.get("sunset") else ""
            out[d["date"]] = (sr, ss)
        return out

    @staticmethod
    def build_moon_by_date(days: list) -> dict:
        return {d["date"]: d.get("moon_phase") for d in days}

    @staticmethod
    def get_sun_times(days: list, now_local: datetime):
        today = now_local.strftime("%Y-%m-%d")
        for d in days:
            if d["date"] == today:
                sr = datetime.fromisoformat(d["sunrise"]).strftime("%H:%M") if d.get("sunrise") else ""
                ss = datetime.fromisoformat(d["sunset"]).strftime("%H:%M") if d.get("sunset") else ""
                return sr, ss
        return "", ""

    @staticmethod
    def get_moon_phase_today(days: list, now_local: datetime):
        today = now_local.strftime("%Y-%m-%d")
        for d in days:
            if d["date"] == today:
                return d.get("moon_phase")
        return None


class TooltipBuilder:
    DIVIDER_CHAR = "─"
    DIVIDER_LEN = 74

    @classmethod
    def divider(cls, length: int = DIVIDER_LEN, char: str = DIVIDER_CHAR, color: str = None) -> str:
        color = color or Config.colors()["divider"]
        line = char * max(1, length)
        return f"<span font_family='monospace' foreground='{color}'>{line}</span>"

    @staticmethod
    def calculate_hour_column_width() -> int:
        hd = Config.hour_display()
        tf = Config.time_format()
        it = Config.icon_type()
        if hd == "icons":
            return (3 if it == "emoji" else 2) + 3
        if hd == "both":
            return (3 if it == "emoji" else 2) + (6 if tf == "12h" else 3)
        return 6 if tf == "12h" else 3

    @staticmethod
    def build_waybar_status(temp: float, code: int, is_day: int, icon_pos: str, fallback_icon: str) -> str:
        raw = Icons.weather_icon(code, is_day != 0) or fallback_icon
        icon = Icons.style_icon(raw, Icons.weather_color(code, is_day != 0), Config.pongo_size()["small"])
        if (icon_pos or "left") == "left":
            return f"{icon}{round(temp)}{Config.unit()}"
        return f"{round(temp)}{Config.unit()} {icon}"

    @staticmethod
    def calc_day_night_length(sun_times):
        sr, ss = sun_times
        if not sr or not ss:
            return "—", "—"
        sr_h, sr_m = map(int, sr.split(":"))
        ss_h, ss_m = map(int, ss.split(":"))
        day_mins = (ss_h * 60 + ss_m) - (sr_h * 60 + sr_m)
        night_mins = 24 * 60 - day_mins
        return f"{day_mins // 60:2d}h {day_mins % 60:02d}m", f"{night_mins // 60:2d}h {night_mins % 60:02d}m"

    @classmethod
    def make_astro3d_table(cls, rows: list, astro_by_date: dict, moon_by_date: dict, max_days: int = None) -> str:
        if max_days:
            dates = sorted(astro_by_date.keys())[:max_days]
        else:
            dates = sorted({str(r["date"]) for r in rows})
        if not dates:
            return "No sunrise/sunset data"

        color = Config.colors()["primary"]
        sz = Config.pongo_size()
        box_w = 69
        sun_ic = Icons.style_icon(Icons.get_ui("sun.rise"), color, sz["large"])
        title = f" {sun_ic}<b>Sunrise &amp; Moon</b> "
        top = f"┌{title}{'─' * max(box_w - 19, 0)}┐"
        hsep = f"├{'─' * box_w}┤"
        bot = f"└{'─' * box_w}┘"

        header_txt = f" {'Date':<9s} │ {'Rise':>5s} │ {'Set':>5s} │ {'Day':>7s} │ {'Night':>7s} │ Moon Phase"
        out = [top, f"│<span weight='bold'>{header_txt}</span>", hsep]

        for d in dates:
            d_label = datetime.strptime(d, "%Y-%m-%d").strftime("%a %m/%d")
            rise, set_t = astro_by_date.get(d, ("", ""))
            rise_s = rise[:5] if rise else "—"
            set_s = set_t[:5] if set_t else "—"
            dl, nl = cls.calc_day_night_length((rise, set_t))

            phase = moon_by_date.get(d)
            moon_cell = f"{MoonPhase.icon(phase)}{MoonPhase.phase_name(phase)}".strip() if phase is not None else "—"
            out.append(f"│ {d_label:<9s} │ {rise_s:>5s} │ {set_s:>5s} │ {dl:>7s} │ {nl:>7s} │ {moon_cell}")

        out.append(bot)
        return f"<span font_family='monospace'>{chr(10).join(out)}</span>"

    @classmethod
    def make_hour_table(cls, next_hours: list) -> str:
        if not next_hours:
            return "No hourly data"

        hr_w = cls.calculate_hour_column_width()
        box_w = hr_w + 48
        clock_ic = Icons.style_icon(Icons.get_ui("clock"), Config.colors()["primary"], Config.pongo_size()["large"])
        title = f" {clock_ic}<b>Hourly</b> "
        top = f"┌{title}{'─' * max(box_w - 11, 0)}┐"
        hsep = f"├{'─' * box_w}┤"
        bot = f"└{'─' * box_w}┘"

        header_txt = f"{'Hr':<{hr_w}s} │ {'Temp':>5s} │ {'PoP':>4s} │ {'Precip':>7s} │ Cond"
        rows = [top, f"│ <span weight='bold'>{header_txt}</span>", hsep]
        cur_date = None

        for h in next_hours:
            dt = h["dt"]
            r_date = dt.strftime("%Y-%m-%d")
            if cur_date and r_date != cur_date:
                lbl = dt.strftime("%a %m/%d")
                pad = max(box_w - len(lbl) - 4, 0)
                rows.append(f"├─ {lbl} {'─' * pad}┤")
            cur_date = r_date

            temp_txt = f"{round(h['temp'])}{Config.unit()}".rjust(5)
            temp_col = f"<span foreground='{Temperature.color(h['temp'])}'>{temp_txt}</span>"
            pop_txt = f"{int(h['pop'])}%".rjust(4)
            pop_col = f"<span foreground='{Precipitation.color(h['pop'])}'>{pop_txt}</span>"
            precip_col = f"{h['precip']:.1f} {Config.precip_unit()}".rjust(7)

            glyph = Icons.weather_icon(h["code"], h["is_day"] != 0)
            icon_html = (
                Icons.style_icon(glyph, Icons.weather_color(h["code"], h["is_day"] != 0), Config.pongo_size()["large"])
                if glyph
                else ""
            )
            cond_cell = f"{icon_html} {html.escape(str(h['cond']))}".strip()
            rows.append(f"│ {Utils.fmt_hour(dt):<{hr_w}s} │ {temp_col} │ {pop_col} │ {precip_col} │ {cond_cell}")

        rows.append(bot)
        return f"<span font_family='monospace'>{chr(10).join(rows)}</span>"

    @classmethod
    def make_day_table(cls, days: list) -> str:
        if not days:
            return "No daily data"

        col_w = 9
        n = len(days)
        bar = "─" * col_w
        inner_w = col_w * n + n - 1
        cal_ic = Icons.style_icon(Icons.get_ui("calendar"), Config.colors()["primary"], Config.pongo_size()["large"])
        title = f" {cal_ic}<b>Daily</b> "
        top = f"┌{title}{'─' * max(inner_w - 10, 0)}┐"
        col_top = f"├{'┬'.join([bar] * n)}┤"
        mid = f"├{'┼'.join([bar] * n)}┤"
        bot = f"└{'┴'.join([bar] * n)}┘"
        sep = "│"

        cell = lambda txt: str(txt).center(col_w)
        ccell = lambda txt, col: f"<span foreground='{col}'>{cell(txt)}</span>"
        today = datetime.now().strftime("%Y-%m-%d")

        day_cells = [
            cell("Today" if d["date"] == today else datetime.strptime(d["date"], "%Y-%m-%d").strftime("%a"))
            for d in days
        ]
        icon_cells = []
        for d in days:
            glyph = Icons.weather_icon(d["code"], True)
            if not glyph:
                icon_cells.append(" " * col_w)
            else:
                col = Icons.weather_color(d["code"], True)
                sz = (
                    Config.pongo_size()["medium"] + 1000
                    if Config.icon_type() == "emoji"
                    else Config.pongo_size()["xlarge"]
                )
                icon_cells.append(f"   <span foreground='{col}' size='{sz}'>{glyph}</span>   ")

        date_cells = [cell(datetime.strptime(d["date"], "%Y-%m-%d").strftime("%m/%d")) for d in days]
        hi_cells = [ccell(f"{round(d['max'])}{Config.unit()}", Temperature.color(d["max"])) for d in days]
        lo_cells = [ccell(f"{round(d['min'])}{Config.unit()}", Temperature.color(d["min"])) for d in days]
        pop_cells = [
            ccell(f"{max(0, min(int(d['pop']), 100))}%", Precipitation.color(d["pop"])) for d in days
        ]

        rows = [
            top,
            col_top,
            sep + sep.join(day_cells) + sep,
            sep + sep.join(icon_cells) + sep,
            sep + sep.join(date_cells) + sep,
            mid,
            sep + sep.join(hi_cells) + sep,
            sep + sep.join(lo_cells) + sep,
            sep + sep.join(pop_cells) + sep,
            bot,
        ]
        return f"<span font_family='monospace'>{chr(10).join(rows)}</span>"

    @classmethod
    def make_3h_table(cls, rows: list) -> str:
        if not rows:
            return "No 3-hour detail"

        hr_w = cls.calculate_hour_column_width()
        box_w = hr_w + 51
        cal_ic = Icons.style_icon(Icons.get_ui("calendar"), Config.colors()["primary"], Config.pongo_size()["large"])
        title = f" {cal_ic}<b>Snapshot</b> "
        top = f"┌{title}{'─' * max(box_w - 13, 0)}┐"
        hsep = f"├{'─' * box_w}┤"
        bot = f"└{'─' * box_w}┘"

        header_txt = f"{'Hr':<{hr_w}s} │ {'Temp':>5s} │ {'PoP':>4s} │ {'Precip':>7s} │ Cond"
        out = [top, f"│ <span weight='bold'>{header_txt}</span>", hsep]
        cur_date = None

        for r in rows:
            r_date = str(r["date"])
            if r_date != cur_date:
                lbl = datetime.strptime(r_date, "%Y-%m-%d").strftime("%a %m/%d")
                pad = max(box_w - len(lbl) - 3, 0)
                out.append(f"├─ {lbl} {'─' * pad}┤")
                cur_date = r_date

            temp_txt = f"{round(r['temp'])}{Config.unit()}".rjust(5)
            temp_col = f"<span foreground='{Temperature.color(r['temp'])}'>{temp_txt}</span>"
            pop_val = max(0, min(int(r["pop"]), 100))
            pop_col = f"<span foreground='{Precipitation.color(pop_val)}'>{pop_val:3d}%</span>"
            precip_col = f"{r['precip']:.1f} {Config.precip_unit()}".rjust(7)

            glyph = Icons.weather_icon(r["code"], r["is_day"] != 0)
            icon_html = (
                Icons.style_icon(glyph, Icons.weather_color(r["code"], r["is_day"] != 0), Config.pongo_size()["large"])
                if glyph
                else ""
            )
            cond_cell = f"{icon_html} {html.escape(str(r['cond']))}".strip()
            out.append(f"│ {Utils.fmt_hour(r['dt']):<{hr_w}s} │ {temp_col} │ {pop_col} │ {precip_col} │ {cond_cell}")

        out.append(bot)
        return f"<span font_family='monospace'>{chr(10).join(out)}</span>"

    @classmethod
    def build_header_block(
        cls,
        timezone_str,
        temp,
        feels,
        code,
        is_day,
        fallback_icon,
        sunrise=None,
        sunset=None,
        moon_phase=None,
        now_pop=None,
        precip_amt=None,
        location_name=None,
        today_high=None,
        today_low=None,
    ) -> str:
        sz = Config.pongo_size()
        disp_loc = location_name or timezone_str or "Local"
        cur_time = datetime.now().strftime("%I:%M %p" if Config.time_format() == "12h" else "%H:%M")
        loc_line = f"<b>{html.escape(disp_loc)}</b> · {cur_time}"

        w_icon = Icons.weather_icon(code, is_day != 0) or fallback_icon
        icon_span = Icons.style_icon(w_icon, Icons.weather_color(code, is_day != 0), sz["xlarge"])
        temp_color = Temperature.color(temp)
        temp_line = f"{icon_span}<span foreground='{temp_color}' size='{sz['xlarge']}'>{round(temp)}{Config.unit()}</span>"
        feels_line = f"<span size='{sz['small']}'>Feels like {round(feels)}{Config.unit()}</span>"

        hi_lo_pop = ""
        if today_high is not None and today_low is not None:
            hi_col = Temperature.color(today_high)
            lo_col = Temperature.color(today_low)
            hi_lo_pop = (
                f"<span foreground='{hi_col}'>High {round(today_high)}{Config.unit()}</span>"
                f" | <span foreground='{lo_col}'>Low {round(today_low)}{Config.unit()}</span>"
            )
            if now_pop is not None:
                p_col = Precipitation.color(now_pop)
                p_icon = Icons.style_icon(Precipitation.icon(now_pop), p_col, sz["medium"])
                hi_lo_pop += f" | {p_icon}<span foreground='{p_col}'>{int(now_pop)}%</span>"
                if precip_amt is not None:
                    hi_lo_pop += f" ({precip_amt}{Config.precip_unit()})"

        astro_parts = []
        if sunrise or sunset:
            rise_ic = Icons.style_icon(Icons.get_ui("sun.rise"), Config.colors()["primary"], sz["large"])
            set_ic = Icons.style_icon(Icons.get_ui("sun.set"), Config.colors()["primary"], sz["large"])
            astro_parts.append(
                f"{rise_ic}Sunrise {html.escape(sunrise or '—')} | {set_ic}Sunset {html.escape(sunset or '—')}"
            )
        if moon_phase is not None:
            astro_parts.append(f"{MoonPhase.icon(moon_phase)} {html.escape(MoonPhase.format_phase(moon_phase))}")

        rows = [loc_line, "", temp_line, feels_line]
        if hi_lo_pop:
            rows.append(hi_lo_pop)
        if astro_parts:
            rows.append(" | ".join(astro_parts))
        rows.append(f"\n{cls.divider()}")
        return "\n".join(rows)

    @classmethod
    def build_default_tooltip(cls, weather_data: dict, settings: dict):
        cur = weather_data["cur"]
        days = weather_data["days"]
        next_hours = weather_data["next_hours"]

        text = cls.build_waybar_status(
            temp=cur["temp"],
            code=cur["code"],
            is_day=cur["is_day"],
            icon_pos=settings["icon_position"],
            fallback_icon=weather_data["fallback_icon"],
        )
        header = cls.build_header_block(
            timezone_str=cur["timezone"],
            temp=cur["temp"],
            feels=cur["feels"],
            code=cur["code"],
            is_day=cur["is_day"],
            fallback_icon=weather_data["fallback_icon"],
            sunrise=weather_data["sunrise"],
            sunset=weather_data["sunset"],
            moon_phase=weather_data["moon_phase"],
            now_pop=next_hours[0]["pop"] if next_hours else None,
            precip_amt=cur["precip_amt"],
            location_name=cur["location_name"],
            today_high=days[0]["max"] if days else None,
            today_low=days[0]["min"] if days else None,
        )
        tooltip = f"{header}\n{cls.make_day_table(days)}\n\n{cls.divider()}\n{cls.make_hour_table(next_hours)}"
        return text, tooltip

    @classmethod
    def build_weekview_tooltip(cls, weather_data: dict, settings: dict):
        cur = weather_data["cur"]
        days = weather_data["days"]
        next_hours = weather_data["next_hours"]
        snapshot_rows = ForecastData.build_next_3days_detailed(
            weather_data["blob"], cur["now_local"], settings["snapshot_number_of_days"]
        )
        astro_by_date = ForecastData.build_astro_by_date(days)
        moon_by_date = ForecastData.build_moon_by_date(days)

        text = cls.build_waybar_status(
            temp=cur["temp"],
            code=cur["code"],
            is_day=cur["is_day"],
            icon_pos=settings["icon_position"],
            fallback_icon=weather_data["fallback_icon"],
        )
        header = cls.build_header_block(
            timezone_str=cur["timezone"],
            temp=cur["temp"],
            feels=cur["feels"],
            code=cur["code"],
            is_day=cur["is_day"],
            fallback_icon=weather_data["fallback_icon"],
            now_pop=next_hours[0]["pop"] if next_hours else None,
            precip_amt=cur["precip_amt"],
            location_name=cur["location_name"],
            today_high=days[0]["max"] if days else None,
            today_low=days[0]["min"] if days else None,
        )
        astro_tbl = cls.make_astro3d_table(snapshot_rows, astro_by_date, moon_by_date, settings["daily_number_of_days"])
        detail_tbl = cls.make_3h_table(snapshot_rows)
        tooltip = f"{header}\n{astro_tbl}\n\n{cls.divider()}\n{detail_tbl}"
        return text, tooltip


def restore_cached_weather(data: dict) -> dict:
    if data.get("cur") and isinstance(data["cur"].get("now_local"), str):
        data["cur"]["now_local"] = datetime.fromisoformat(data["cur"]["now_local"])
    if isinstance(data.get("next_hours"), list):
        for hour in data["next_hours"]:
            if isinstance(hour.get("dt"), str):
                hour["dt"] = datetime.fromisoformat(hour["dt"])
    return data


def fetch_weather_data(lat: float, lon: float, settings: dict, location_name: str) -> dict:
    blob = ForecastData.fetch_openmeteo_forecast(lat, lon, Config.unit_c(), settings["daily_number_of_days"])
    cur = ForecastData.extract_current(blob, location_name)
    days = ForecastData.build_next_days(blob, settings["daily_number_of_days"])
    next_hours = ForecastData.build_next_hours(blob, cur["now_local"], settings["hourly_number_of_hours"])
    sunrise, sunset = ForecastData.get_sun_times(days, cur["now_local"])
    moon_phase = ForecastData.get_moon_phase_today(days, cur["now_local"])
    fallback_icon = Icons.weather_icon(cur["code"], cur["is_day"] != 0) or ""

    return {
        "blob": blob,
        "cur": cur,
        "days": days,
        "next_hours": next_hours,
        "sunrise": sunrise,
        "sunset": sunset,
        "moon_phase": moon_phase,
        "fallback_icon": fallback_icon,
    }


def run_weather_update(force_refresh: bool = False):
    settings = Config.settings
    mode = WeatherMode.get()
    Config.init()
    Icons.init(settings["icon_type"])
    Temperature.init(unit=Config.unit(), bias=Temperature.SEASONAL_BIAS)

    refresh_interval = settings.get("refresh_interval") or 900
    use_cache = (
        not force_refresh
        and CacheManager.fresh(refresh_interval)
        and CacheManager.settings_match(settings)
    )

    stale = False
    if use_cache:
        cache = CacheManager.load_cache()
        weather_data = restore_cached_weather(cache["weather_data"])
    else:
        try:
            location = ForecastData.resolve_location(settings)
            weather_data = fetch_weather_data(
                location["lat"], location["lon"], settings, location["location_name"]
            )
            CacheManager.save_cache(
                location=location,
                weather_data=weather_data,
                units={
                    "unit_c": Config.unit_c(),
                    "unit": Config.unit(),
                    "precip_unit": Config.precip_unit(),
                    "time_format": Config.time_format(),
                },
                settings=settings,
            )
        except Exception as exc:
            cache = CacheManager.load_cache()
            if not cache or "weather_data" not in cache:
                raise exc
            weather_data = restore_cached_weather(cache["weather_data"])
            stale = True

    if mode == WeatherMode.WEEKVIEW:
        text, tooltip = TooltipBuilder.build_weekview_tooltip(weather_data, settings)
    else:
        text, tooltip = TooltipBuilder.build_default_tooltip(weather_data, settings)

    if stale:
        text = f"{text} <span foreground='{Config.colors()['warm']}' size='{Config.pongo_size()['small']}'>⚠</span>"
        tooltip = f"<span foreground='{Config.colors()['warm']}'> Stale cache... API unavailable</span>\n\n{tooltip}"

    pop_class = (
        "pop-high"
        if weather_data["next_hours"] and int(weather_data["next_hours"][0]["pop"]) >= 60
        else "pop-low"
    )
    classes = [
        "weather",
        "mode-weekview" if mode == WeatherMode.WEEKVIEW else "mode-default",
        pop_class,
    ]
    out = {
        "text": text,
        "tooltip": tooltip,
        "alt": weather_data["cur"]["cond"],
        "class": classes,
    }
    print(json.dumps(out))


def main():
    try:
        if len(sys.argv) > 1:
            arg = sys.argv[1]
            if arg in ("--next", "--toggle"):
                WeatherMode.cycle()
                return
            elif arg == "--prev":
                WeatherMode.cycle("prev")
                return
            elif arg == "--set" and len(sys.argv) > 2:
                WeatherMode.set(sys.argv[2])
                return
        run_weather_update()
    except Exception as exc:
        print(json.dumps({"text": "!", "tooltip": f"error: {exc}"}))


if __name__ == "__main__":
    main()
