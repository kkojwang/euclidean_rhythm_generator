#!/usr/bin/env python3
"""
Euclidean Rhythm Generator
===========================
Generates MIDI files from Euclidean rhythm patterns.

The Bjorklund algorithm distributes k hits across n steps as evenly as possible,
producing rhythms found in music traditions worldwide — from Cuban tresillo (3,8)
to West African bell patterns (5,12).

Usage:
    python euclidean_rhythm_gen.py --layer kick 4 16 --layer snare 3 8 --layer hat 7 16
    python euclidean_rhythm_gen.py --layer kick 4 16 --rotate kick 2 --bpm 128
    python euclidean_rhythm_gen.py --layer ride 5 12 --accent 0.8 --swing 0.1
    python euclidean_rhythm_gen.py --preset tresillo
    python euclidean_rhythm_gen.py --list-presets
    python euclidean_rhythm_gen.py --weather toronto
    python euclidean_rhythm_gen.py --weather "new york" --weather-hours 12
    python euclidean_rhythm_gen.py --weather tokyo --weather-mode stormy

Options:
    --layer NAME HITS STEPS   Add a rhythm layer (name, hits, steps)
    --rotate NAME AMOUNT      Rotate a layer's pattern by AMOUNT steps
    --note NAME MIDI_NOTE     Set MIDI note number for a layer (default: auto-assigned)
    --velocity NAME VEL       Set velocity for a layer (1-127, default: 100)
    --accent PROB             Probability of accent on hits (0.0-1.0, default: 0.0)
    --accent-vel VEL          Velocity for accented hits (default: 127)
    --swing AMOUNT            Swing amount (0.0-1.0, default: 0.0)
    --bpm BPM                 Tempo in BPM (default: 120)
    --bars BARS               Number of bars to generate (default: 4)
    --subdivision SUB         Step subdivision: 16 for 16th notes, 8 for 8th (default: 16)
    --output FILE             Output MIDI filename (default: euclidean_rhythm.mid)
    --preset NAME             Use a built-in preset
    --list-presets            Show available presets
    --humanize AMOUNT         Randomize velocity by +/- amount (default: 0)
    --verbose                 Print pattern details
"""

import argparse
import json
import struct
import sys
import random
import urllib.request
import urllib.parse
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any


# ──────────────────────────────────────────────
# Bjorklund / Euclidean Algorithm
# ──────────────────────────────────────────────

def euclidean(hits: int, steps: int) -> List[int]:
    """
    Generate a Euclidean rhythm pattern using the Bjorklund algorithm.
    Returns a list of 1s (hit) and 0s (rest).
    """
    if hits >= steps:
        return [1] * steps
    if hits == 0:
        return [0] * steps

    # Bjorklund's algorithm (binary sequence distribution)
    groups = [[1] for _ in range(hits)] + [[0] for _ in range(steps - hits)]

    while True:
        remainder = len(groups) - hits
        if remainder <= 1:
            break
        limit = min(hits, remainder)
        new_groups = []
        for i in range(limit):
            new_groups.append(groups[i] + groups[len(groups) - 1 - i])
        leftover = groups[limit : len(groups) - limit]
        groups = new_groups + leftover
        hits = len(new_groups)

    pattern = []
    for g in groups:
        pattern.extend(g)
    return pattern


def rotate_pattern(pattern: List[int], amount: int) -> List[int]:
    """Rotate a pattern by the given number of steps."""
    if not pattern:
        return pattern
    amount = amount % len(pattern)
    return pattern[amount:] + pattern[:amount]


# ──────────────────────────────────────────────
# MIDI File Writer (no external dependencies)
# ──────────────────────────────────────────────

def write_variable_length(value: int) -> bytes:
    """Encode an integer as a MIDI variable-length quantity."""
    result = []
    result.append(value & 0x7F)
    value >>= 7
    while value:
        result.append((value & 0x7F) | 0x80)
        value >>= 7
    result.reverse()
    return bytes(result)


def create_midi_file(tracks_data: list, bpm: int, ticks_per_beat: int = 480) -> bytes:
    """
    Create a complete MIDI file as bytes.

    tracks_data: list of lists of (tick, note, velocity, duration_ticks) tuples
    """
    # --- Header chunk ---
    num_tracks = len(tracks_data) + 1  # +1 for tempo track
    header = b'MThd'
    header += struct.pack('>I', 6)           # chunk length
    header += struct.pack('>HHH', 1, num_tracks, ticks_per_beat)  # format 1

    # --- Tempo track ---
    tempo_events = bytearray()
    # Tempo meta event
    microseconds_per_beat = int(60_000_000 / bpm)
    tempo_events += write_variable_length(0)  # delta time
    tempo_events += b'\xFF\x51\x03'
    tempo_events += struct.pack('>I', microseconds_per_beat)[1:]  # 3 bytes
    # Time signature: 4/4
    tempo_events += write_variable_length(0)
    tempo_events += b'\xFF\x58\x04\x04\x02\x18\x08'
    # End of track
    tempo_events += write_variable_length(0)
    tempo_events += b'\xFF\x2F\x00'

    tempo_track = b'MTrk' + struct.pack('>I', len(tempo_events)) + bytes(tempo_events)

    # --- Note tracks ---
    all_tracks = bytearray()
    all_tracks += tempo_track

    for track_notes in tracks_data:
        track_events = bytearray()

        # Sort by tick
        events = []
        for tick, note, velocity, duration in track_notes:
            events.append((tick, 0x90, note, velocity))           # note on
            events.append((tick + duration, 0x80, note, 0))       # note off

        events.sort(key=lambda e: (e[0], e[1] == 0x90))  # note-offs before note-ons at same tick

        prev_tick = 0
        for tick, status, note, vel in events:
            delta = tick - prev_tick
            track_events += write_variable_length(delta)
            track_events += bytes([status, note, vel])
            prev_tick = tick

        # End of track
        track_events += write_variable_length(0)
        track_events += b'\xFF\x2F\x00'

        all_tracks += b'MTrk' + struct.pack('>I', len(track_events)) + bytes(track_events)

    return bytes(header) + bytes(all_tracks)


# ──────────────────────────────────────────────
# Layer Configuration
# ──────────────────────────────────────────────

@dataclass
class Layer:
    name: str
    hits: int
    steps: int
    note: int = 36          # MIDI note (default: C1 / kick)
    velocity: int = 100
    rotation: int = 0
    pattern: List[int] = field(default_factory=list)


# Default MIDI note mapping for common drum names
DRUM_MAP = {
    'kick':    36,
    'snare':   38,
    'rim':     37,
    'clap':    39,
    'hat':     42,
    'ohat':    46,
    'closedhat': 42,
    'openhat': 46,
    'ride':    51,
    'crash':   49,
    'tom1':    50,
    'tom2':    47,
    'tom3':    45,
    'tom4':    43,
    'cowbell': 56,
    'clave':   75,
    'shaker':  70,
    'conga':   63,
    'bongo':   61,
    'perc':    60,
    'bass':    35,
}

# Built-in presets
PRESETS = {
    'tresillo': {
        'description': 'Cuban tresillo pattern — the backbone of Afro-Cuban music',
        'bpm': 100,
        'layers': [
            {'name': 'kick',  'hits': 3, 'steps': 8},
            {'name': 'hat',   'hits': 5, 'steps': 8},
            {'name': 'clap',  'hits': 2, 'steps': 8, 'rotation': 4},
        ]
    },
    'four-on-floor': {
        'description': 'Classic house/techno foundation',
        'bpm': 126,
        'layers': [
            {'name': 'kick',  'hits': 4, 'steps': 16},
            {'name': 'hat',   'hits': 8, 'steps': 16},
            {'name': 'ohat',  'hits': 3, 'steps': 16, 'rotation': 2},
            {'name': 'clap',  'hits': 2, 'steps': 16, 'rotation': 4},
        ]
    },
    'afrobeat': {
        'description': 'West African-inspired polyrhythmic pattern',
        'bpm': 110,
        'layers': [
            {'name': 'kick',    'hits': 4, 'steps': 12},
            {'name': 'snare',   'hits': 3, 'steps': 12, 'rotation': 2},
            {'name': 'hat',     'hits': 7, 'steps': 12},
            {'name': 'cowbell', 'hits': 5, 'steps': 12},
        ]
    },
    'bossa': {
        'description': 'Bossa nova-flavored Euclidean rhythm',
        'bpm': 140,
        'layers': [
            {'name': 'kick',  'hits': 3, 'steps': 16},
            {'name': 'rim',   'hits': 5, 'steps': 16, 'rotation': 3},
            {'name': 'hat',   'hits': 9, 'steps': 16},
            {'name': 'shaker','hits': 7, 'steps': 16, 'rotation': 1},
        ]
    },
    'halftime': {
        'description': 'Halftime / trap-influenced pattern',
        'bpm': 140,
        'layers': [
            {'name': 'kick',  'hits': 2, 'steps': 16},
            {'name': 'snare', 'hits': 1, 'steps': 16, 'rotation': 8},
            {'name': 'hat',   'hits': 11, 'steps': 16},
        ]
    },
    'polymetric': {
        'description': 'Interlocking odd meters for hypnotic polyrhythms',
        'bpm': 118,
        'layers': [
            {'name': 'kick',  'hits': 3, 'steps': 7},
            {'name': 'snare', 'hits': 2, 'steps': 5},
            {'name': 'hat',   'hits': 5, 'steps': 9},
            {'name': 'ride',  'hits': 4, 'steps': 11},
        ]
    },
    'minimal': {
        'description': 'Sparse, minimal techno groove',
        'bpm': 124,
        'layers': [
            {'name': 'kick',  'hits': 3, 'steps': 16},
            {'name': 'hat',   'hits': 5, 'steps': 16, 'rotation': 1},
            {'name': 'clap',  'hits': 1, 'steps': 16, 'rotation': 4},
        ]
    },
}


# ──────────────────────────────────────────────
# Pattern Visualization
# ──────────────────────────────────────────────

def visualize_pattern(layer: Layer) -> str:
    """Return a visual string representation of a pattern."""
    chars = []
    for step in layer.pattern:
        chars.append('●' if step else '○')
    return f"  {layer.name:>10} ({layer.hits},{layer.steps}): [{' '.join(chars)}]"


def print_grid(layers: List[Layer], subdivision: int):
    """Print a combined grid view of all layers."""
    max_steps = max(l.steps for l in layers)

    # Header with step numbers
    name_width = max(len(l.name) for l in layers) + 2
    header = ' ' * (name_width + 10) + ''.join(f'{i+1:<3}' for i in range(max_steps))
    print(header)
    print(' ' * (name_width + 10) + '—' * (max_steps * 3))

    for layer in layers:
        label = f"  {layer.name:>{name_width}} ({layer.hits:>2},{layer.steps:<2}) │ "
        cells = []
        for i, step in enumerate(layer.pattern):
            if step:
                cells.append(' ● ')
            else:
                cells.append(' · ')
        # If this layer has fewer steps, pad with spaces
        while len(cells) < max_steps:
            cells.append('   ')
        print(label + ''.join(cells))

    print()


# ──────────────────────────────────────────────
# Main Generation Logic
# ──────────────────────────────────────────────

def generate_midi(
    layers: List[Layer],
    bpm: int = 120,
    bars: int = 4,
    subdivision: int = 16,
    swing: float = 0.0,
    accent_prob: float = 0.0,
    accent_vel: int = 127,
    humanize: int = 0,
    ticks_per_beat: int = 480,
) -> bytes:
    """Generate MIDI bytes from the configured layers."""

    ticks_per_step = (ticks_per_beat * 4) // subdivision  # e.g., 480*4/16 = 120 ticks per 16th

    total_steps_per_bar = subdivision
    total_steps = total_steps_per_bar * bars

    tracks_data = []

    for layer in layers:
        notes = []
        pattern = layer.pattern
        pattern_len = len(pattern)

        for step_idx in range(total_steps):
            pattern_pos = step_idx % pattern_len
            if not pattern[pattern_pos]:
                continue

            # Base tick position
            tick = step_idx * ticks_per_step

            # Apply swing (delay even-numbered steps)
            if swing > 0 and step_idx % 2 == 1:
                swing_offset = int(ticks_per_step * swing * 0.5)
                tick += swing_offset

            # Determine velocity
            vel = layer.velocity
            if accent_prob > 0 and random.random() < accent_prob:
                vel = accent_vel
            if humanize > 0:
                vel = max(1, min(127, vel + random.randint(-humanize, humanize)))

            # Note duration: slightly shorter than one step for separation
            duration = int(ticks_per_step * 0.8)

            notes.append((tick, layer.note, vel, duration))

        tracks_data.append(notes)

    return create_midi_file(tracks_data, bpm, ticks_per_beat)


# ──────────────────────────────────────────────
# Open-Meteo Weather Sonification
# ──────────────────────────────────────────────

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Weather mapping modes: different "moods" for interpreting weather data
WEATHER_MODES = {
    'auto': {
        'description': 'Automatically pick a mood from the current conditions',
    },
    'stormy': {
        'description': 'Emphasize wind/rain → dense, aggressive patterns',
        'bpm_range': (130, 160),
        'density_bias': 0.3,    # add to hit ratios
        'swing_range': (0.0, 0.15),
        'layers': ['kick', 'snare', 'hat', 'crash', 'tom1'],
    },
    'calm': {
        'description': 'Emphasize temperature/humidity → sparse, ambient patterns',
        'bpm_range': (70, 100),
        'density_bias': -0.15,
        'swing_range': (0.1, 0.4),
        'layers': ['kick', 'rim', 'hat', 'shaker'],
    },
    'breezy': {
        'description': 'Moderate winds → mid-tempo, groovy',
        'bpm_range': (100, 128),
        'density_bias': 0.0,
        'swing_range': (0.05, 0.25),
        'layers': ['kick', 'snare', 'hat', 'ride', 'cowbell'],
    },
    'humid': {
        'description': 'High humidity → swung, heavy, tropical feel',
        'bpm_range': (90, 115),
        'density_bias': 0.1,
        'swing_range': (0.2, 0.45),
        'layers': ['kick', 'conga', 'hat', 'clap', 'shaker'],
    },
}


def _api_get(url: str, params: dict) -> dict:
    """Make a GET request and return parsed JSON."""
    query = urllib.parse.urlencode(params)
    full_url = f"{url}?{query}"
    req = urllib.request.Request(full_url, headers={'User-Agent': 'EuclideanRhythmGen/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.URLError as e:
        print(f"Error: Could not connect to Open-Meteo API.")
        print(f"  {e}")
        print(f"  Make sure you have an internet connection.")
        sys.exit(1)
    except json.JSONDecodeError:
        print("Error: Invalid response from API.")
        sys.exit(1)


def geocode_city(city_name: str) -> dict:
    """Resolve a city name to lat/lon using Open-Meteo's geocoding API."""
    data = _api_get(GEOCODING_URL, {
        'name': city_name,
        'count': 1,
        'language': 'en',
        'format': 'json',
    })
    if 'results' not in data or len(data['results']) == 0:
        print(f"Error: Could not find city '{city_name}'.")
        sys.exit(1)
    result = data['results'][0]
    return {
        'name': result.get('name', city_name),
        'country': result.get('country', ''),
        'latitude': result['latitude'],
        'longitude': result['longitude'],
        'timezone': result.get('timezone', 'UTC'),
    }


def fetch_weather(lat: float, lon: float, timezone: str = 'auto', hours: int = 24) -> dict:
    """Fetch current + hourly weather from Open-Meteo."""
    data = _api_get(FORECAST_URL, {
        'latitude': lat,
        'longitude': lon,
        'current': ','.join([
            'temperature_2m', 'relative_humidity_2m', 'precipitation',
            'wind_speed_10m', 'wind_gusts_10m', 'cloud_cover',
            'pressure_msl', 'weather_code',
        ]),
        'hourly': ','.join([
            'temperature_2m', 'precipitation', 'wind_speed_10m',
            'cloud_cover', 'relative_humidity_2m',
        ]),
        'forecast_days': 1,
        'timezone': timezone,
    })
    return data


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _map_range(val: float, in_lo: float, in_hi: float, out_lo: float, out_hi: float) -> float:
    """Linearly map val from [in_lo, in_hi] to [out_lo, out_hi], clamped."""
    val = _clamp(val, in_lo, in_hi)
    t = (val - in_lo) / (in_hi - in_lo) if in_hi != in_lo else 0.5
    return out_lo + t * (out_hi - out_lo)


def _detect_mood(current: dict) -> str:
    """Pick a weather mode based on current conditions."""
    wind = current.get('wind_speed_10m', 0)
    precip = current.get('precipitation', 0)
    humidity = current.get('relative_humidity_2m', 50)
    cloud = current.get('cloud_cover', 50)

    if wind > 40 or precip > 5:
        return 'stormy'
    if humidity > 80 and wind < 15:
        return 'humid'
    if wind > 15:
        return 'breezy'
    return 'calm'


def _hourly_variance(values: list) -> float:
    """Compute normalized variance (0-1 ish) of a list of numbers."""
    if not values or len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((x - mean) ** 2 for x in values) / len(values)
    std = variance ** 0.5
    return std


def weather_to_layers(weather_data: dict, mode: str = 'auto', hours: int = 24) -> dict:
    """
    Convert weather data into Euclidean rhythm parameters.

    Returns a dict with: layers, bpm, swing, accent, humanize, and a summary string.

    Mapping philosophy:
      - Temperature → BPM (cold=slow, hot=fast)
      - Wind speed → hit density (more wind = more hits)
      - Cloud cover → number of steps (clear=simple meters, cloudy=odd meters)
      - Humidity → swing amount (humid=swung, dry=straight)
      - Precipitation → accent probability (rain=more accents)
      - Pressure → velocity (low pressure=louder)
      - Hourly variance → humanize amount (volatile weather=more humanization)
      - Wind gusts → pattern rotation offsets
    """
    current = weather_data.get('current', {})
    hourly = weather_data.get('hourly', {})

    # Slice hourly data to requested window
    hourly_temps = (hourly.get('temperature_2m', []) or [])[:hours]
    hourly_wind = (hourly.get('wind_speed_10m', []) or [])[:hours]
    hourly_cloud = (hourly.get('cloud_cover', []) or [])[:hours]
    hourly_humidity = (hourly.get('relative_humidity_2m', []) or [])[:hours]
    hourly_precip = (hourly.get('precipitation', []) or [])[:hours]

    # Current values (with fallbacks to hourly means)
    temp = current.get('temperature_2m', sum(hourly_temps) / max(len(hourly_temps), 1))
    wind = current.get('wind_speed_10m', sum(hourly_wind) / max(len(hourly_wind), 1))
    gusts = current.get('wind_gusts_10m', wind * 1.5)
    cloud = current.get('cloud_cover', sum(hourly_cloud) / max(len(hourly_cloud), 1))
    humidity = current.get('relative_humidity_2m', sum(hourly_humidity) / max(len(hourly_humidity), 1))
    precip = current.get('precipitation', sum(hourly_precip) / max(len(hourly_precip), 1))
    pressure = current.get('pressure_msl', 1013.25)
    weather_code = current.get('weather_code', 0)

    # Detect or use specified mood
    if mode == 'auto':
        mode = _detect_mood(current)

    mood = WEATHER_MODES[mode]
    bpm_lo, bpm_hi = mood['bpm_range']
    swing_lo, swing_hi = mood['swing_range']
    density_bias = mood['density_bias']
    layer_names = mood['layers']

    # ── Core mappings ──

    # Temperature → BPM: -20°C=slow end, 40°C=fast end
    bpm = int(_map_range(temp, -20, 40, bpm_lo, bpm_hi))

    # Humidity → swing
    swing = round(_map_range(humidity, 20, 100, swing_lo, swing_hi), 2)

    # Precipitation → accent probability
    accent = round(_map_range(precip, 0, 10, 0.0, 0.5), 2)

    # Pressure → base velocity (low pressure = louder/more intense)
    base_vel = int(_map_range(pressure, 980, 1040, 110, 80))

    # Hourly temp variance → humanize
    temp_var = _hourly_variance(hourly_temps)
    humanize = int(_map_range(temp_var, 0, 10, 0, 20))

    # Wind gusts → rotation seed
    gust_rotation_seed = int(gusts) % 7

    # ── Build layers ──

    # Cloud cover → step counts: clear sky = even meters (8,16), overcast = odd meters (7,9,11)
    if cloud < 30:
        step_pool = [8, 16, 16]
    elif cloud < 60:
        step_pool = [8, 12, 16]
    elif cloud < 80:
        step_pool = [7, 9, 12, 16]
    else:
        step_pool = [5, 7, 9, 11, 13]

    layers_out = []
    for i, name in enumerate(layer_names):
        # Pick steps from the pool, cycling
        steps = step_pool[i % len(step_pool)]

        # Wind → hit density: base ratio + wind contribution + mood bias
        base_ratio = 0.25 + (i * 0.08)  # each layer gets progressively denser
        wind_contrib = _map_range(wind, 0, 60, 0.0, 0.3)
        ratio = _clamp(base_ratio + wind_contrib + density_bias, 0.08, 0.85)
        hits = max(1, min(steps - 1, int(round(ratio * steps))))

        # Rotation from gusts
        rotation = (gust_rotation_seed + i * 2) % steps

        # Velocity: vary per layer based on pressure
        vel = max(60, min(127, base_vel + (i * 5 - 10)))

        note = DRUM_MAP.get(name, 60)
        layers_out.append(Layer(
            name=name,
            hits=hits,
            steps=steps,
            note=note,
            velocity=vel,
            rotation=rotation if i > 0 else 0,  # keep kick unrotated
        ))

    # ── Weather description ──
    WMO_CODES = {
        0: 'Clear sky', 1: 'Mainly clear', 2: 'Partly cloudy', 3: 'Overcast',
        45: 'Foggy', 48: 'Depositing rime fog',
        51: 'Light drizzle', 53: 'Moderate drizzle', 55: 'Dense drizzle',
        61: 'Slight rain', 63: 'Moderate rain', 65: 'Heavy rain',
        66: 'Freezing rain (light)', 67: 'Freezing rain (heavy)',
        71: 'Slight snow', 73: 'Moderate snow', 75: 'Heavy snow',
        77: 'Snow grains', 80: 'Rain showers (slight)', 81: 'Rain showers (moderate)',
        82: 'Rain showers (violent)', 85: 'Snow showers (slight)', 86: 'Snow showers (heavy)',
        95: 'Thunderstorm', 96: 'Thunderstorm w/ slight hail', 99: 'Thunderstorm w/ heavy hail',
    }
    condition = WMO_CODES.get(weather_code, f'Code {weather_code}')

    summary = (
        f"  Condition: {condition}\n"
        f"  Temperature: {temp}°C  │  Wind: {wind} km/h (gusts {gusts} km/h)\n"
        f"  Humidity: {humidity}%  │  Cloud cover: {cloud}%\n"
        f"  Precipitation: {precip} mm  │  Pressure: {pressure} hPa\n"
        f"  Mood: {mode}"
    )

    mapping_explanation = (
        f"  Temperature ({temp}°C) → BPM: {bpm}\n"
        f"  Wind ({wind} km/h) → hit density bias: +{wind_contrib:.2f}\n"
        f"  Cloud cover ({cloud}%) → step meters: {step_pool}\n"
        f"  Humidity ({humidity}%) → swing: {swing}\n"
        f"  Precipitation ({precip} mm) → accent: {accent}\n"
        f"  Pressure ({pressure} hPa) → base velocity: {base_vel}\n"
        f"  Hourly temp variance ({temp_var:.1f}°) → humanize: ±{humanize}\n"
        f"  Wind gusts ({gusts} km/h) → rotation seed: {gust_rotation_seed}"
    )

    return {
        'layers': layers_out,
        'bpm': bpm,
        'swing': swing,
        'accent': accent,
        'humanize': humanize,
        'summary': summary,
        'mapping': mapping_explanation,
        'mood': mode,
    }


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description='Euclidean Rhythm Generator — create MIDI files from Euclidean patterns',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --layer kick 4 16 --layer snare 3 8 --layer hat 7 16
  %(prog)s --layer kick 4 16 --rotate kick 2 --bpm 128 --bars 8
  %(prog)s --preset tresillo --output tresillo.mid
  %(prog)s --preset polymetric --swing 0.3 --accent 0.2 --verbose
  %(prog)s --list-presets

Weather sonification (requires internet):
  %(prog)s --weather toronto
  %(prog)s --weather "new york" --weather-mode stormy --verbose
  %(prog)s --weather tokyo --weather-hours 6 --bars 8
  %(prog)s --weather london --weather-mode calm -o london_calm.mid
  %(prog)s --list-weather-modes
        """
    )

    parser.add_argument('--layer', nargs=3, action='append', metavar=('NAME', 'HITS', 'STEPS'),
                        help='Add a layer: name, number of hits, number of steps')
    parser.add_argument('--rotate', nargs=2, action='append', metavar=('NAME', 'AMOUNT'),
                        help='Rotate a layer by N steps')
    parser.add_argument('--note', nargs=2, action='append', metavar=('NAME', 'MIDI_NOTE'),
                        help='Set MIDI note for a layer')
    parser.add_argument('--velocity', nargs=2, action='append', metavar=('NAME', 'VEL'),
                        help='Set velocity for a layer (1-127)')
    parser.add_argument('--bpm', type=int, default=None, help='Tempo (default: 120)')
    parser.add_argument('--bars', type=int, default=4, help='Number of bars (default: 4)')
    parser.add_argument('--subdivision', type=int, default=16, choices=[4, 8, 16, 32],
                        help='Step subdivision (default: 16)')
    parser.add_argument('--swing', type=float, default=0.0, help='Swing amount 0.0-1.0 (default: 0.0)')
    parser.add_argument('--accent', type=float, default=0.0, help='Accent probability 0.0-1.0')
    parser.add_argument('--accent-vel', type=int, default=127, help='Accent velocity (default: 127)')
    parser.add_argument('--humanize', type=int, default=0, help='Velocity humanization +/- (default: 0)')
    parser.add_argument('--output', '-o', type=str, default='euclidean_rhythm.mid',
                        help='Output filename (default: euclidean_rhythm.mid)')
    parser.add_argument('--preset', type=str, help='Use a built-in preset')
    parser.add_argument('--list-presets', action='store_true', help='List available presets')
    parser.add_argument('--seed', type=int, default=None, help='Random seed for reproducibility')
    parser.add_argument('--verbose', '-v', action='store_true', help='Print pattern details')

    # Weather sonification
    weather_group = parser.add_argument_group('weather sonification',
        'Generate rhythms from live weather data via Open-Meteo (free, no API key)')
    weather_group.add_argument('--weather', type=str, metavar='CITY',
                               help='City name to fetch weather for (e.g. "toronto", "tokyo")')
    weather_group.add_argument('--weather-lat', type=float, metavar='LAT',
                               help='Latitude (use with --weather-lon instead of city name)')
    weather_group.add_argument('--weather-lon', type=float, metavar='LON',
                               help='Longitude (use with --weather-lat)')
    weather_group.add_argument('--weather-mode', type=str, default='auto',
                               choices=list(WEATHER_MODES.keys()),
                               help='Weather interpretation mood (default: auto)')
    weather_group.add_argument('--weather-hours', type=int, default=24,
                               help='Hours of forecast data to analyze (default: 24)')
    weather_group.add_argument('--list-weather-modes', action='store_true',
                               help='List available weather modes')

    return parser.parse_args()


def main():
    args = parse_args()

    # List presets
    if args.list_presets:
        print('\nAvailable Presets:')
        print('=' * 50)
        for name, preset in PRESETS.items():
            print(f"\n  {name}")
            print(f"    {preset['description']}")
            print(f"    BPM: {preset['bpm']}")
            for l in preset['layers']:
                rot = f", rotation={l.get('rotation', 0)}" if l.get('rotation') else ''
                print(f"    • {l['name']:>10}: E({l['hits']},{l['steps']}){rot}")
        print()
        return

    # List weather modes
    if args.list_weather_modes:
        print('\nWeather Interpretation Modes:')
        print('=' * 50)
        for name, mode in WEATHER_MODES.items():
            print(f"\n  {name}")
            print(f"    {mode['description']}")
            if 'bpm_range' in mode:
                print(f"    BPM range: {mode['bpm_range'][0]}-{mode['bpm_range'][1]}")
                print(f"    Layers: {', '.join(mode['layers'])}")
        print()
        return

    # Random seed
    if args.seed is not None:
        random.seed(args.seed)

    # Build layers
    layers: List[Layer] = []
    bpm = args.bpm or 120
    weather_swing = 0.0
    weather_accent = 0.0
    weather_humanize = 0
    used_weather = False

    # ── Weather sonification ──
    if args.weather or (args.weather_lat is not None and args.weather_lon is not None):
        used_weather = True

        # Resolve location
        if args.weather:
            print(f"🌍 Looking up '{args.weather}'...")
            geo = geocode_city(args.weather)
            lat, lon = geo['latitude'], geo['longitude']
            tz = geo['timezone']
            location_str = f"{geo['name']}, {geo['country']}"
        else:
            lat, lon = args.weather_lat, args.weather_lon
            tz = 'auto'
            location_str = f"{lat}°N, {lon}°E"

        print(f"🌤️  Fetching weather for {location_str}...")
        weather_data = fetch_weather(lat, lon, tz, args.weather_hours)

        # Convert weather → rhythm parameters
        result = weather_to_layers(weather_data, args.weather_mode, args.weather_hours)
        layers = result['layers']
        bpm = args.bpm or result['bpm']
        weather_swing = result['swing']
        weather_accent = result['accent']
        weather_humanize = result['humanize']

        if args.verbose:
            print(f"\n{'═' * 60}")
            print(f"  Weather Sonification: {location_str}")
            print(f"{'═' * 60}")
            print(result['summary'])
            print(f"{'─' * 60}")
            print(f"  Parameter Mapping:")
            print(result['mapping'])
            print(f"{'─' * 60}")

        # Set default output name based on city
        if args.output == 'euclidean_rhythm.mid':
            safe_name = (args.weather or 'location').lower().replace(' ', '_')
            args.output = f"weather_{safe_name}_{result['mood']}.mid"

    if args.preset:
        if args.preset not in PRESETS:
            print(f"Error: Unknown preset '{args.preset}'. Use --list-presets to see options.")
            sys.exit(1)
        preset = PRESETS[args.preset]
        bpm = args.bpm or preset['bpm']
        for ldef in preset['layers']:
            note = DRUM_MAP.get(ldef['name'], 60)
            layer = Layer(
                name=ldef['name'],
                hits=ldef['hits'],
                steps=ldef['steps'],
                note=note,
                rotation=ldef.get('rotation', 0),
            )
            layers.append(layer)

    if args.layer:
        for name, hits_str, steps_str in args.layer:
            hits, steps = int(hits_str), int(steps_str)
            if hits < 0 or steps < 1:
                print(f"Error: Invalid hits/steps for '{name}': ({hits}, {steps})")
                sys.exit(1)
            note = DRUM_MAP.get(name.lower(), 60)
            layers.append(Layer(name=name, hits=hits, steps=steps, note=note))

    if not layers:
        print("Error: No layers defined. Use --layer, --preset, or --weather.")
        print("Try: python euclidean_rhythm_gen.py --weather toronto --verbose")
        sys.exit(1)

    # Apply overrides (weather values serve as defaults if not explicitly set)
    final_swing = args.swing if args.swing > 0 else weather_swing
    final_accent = args.accent if args.accent > 0 else weather_accent
    final_humanize = args.humanize if args.humanize > 0 else weather_humanize

    # Apply overrides
    if args.rotate:
        for name, amount in args.rotate:
            for layer in layers:
                if layer.name == name:
                    layer.rotation = int(amount)
                    break
            else:
                print(f"Warning: Layer '{name}' not found for rotation.")

    if args.note:
        for name, midi_note in args.note:
            for layer in layers:
                if layer.name == name:
                    layer.note = int(midi_note)
                    break
            else:
                print(f"Warning: Layer '{name}' not found for note assignment.")

    if args.velocity:
        for name, vel in args.velocity:
            for layer in layers:
                if layer.name == name:
                    layer.velocity = max(1, min(127, int(vel)))
                    break
            else:
                print(f"Warning: Layer '{name}' not found for velocity assignment.")

    # Generate patterns
    for layer in layers:
        layer.pattern = euclidean(layer.hits, layer.steps)
        if layer.rotation:
            layer.pattern = rotate_pattern(layer.pattern, layer.rotation)

    # Display
    if args.verbose:
        if not used_weather:
            print(f"\n{'═' * 60}")
            print(f"  Euclidean Rhythm Generator")
            print(f"{'═' * 60}")
        print(f"  BPM: {bpm}  │  Bars: {args.bars}  │  Subdivision: 1/{args.subdivision}")
        if final_swing > 0:
            print(f"  Swing: {final_swing:.1%}")
        if final_accent > 0:
            print(f"  Accent: {final_accent:.0%} chance @ vel {args.accent_vel}")
        if final_humanize > 0:
            print(f"  Humanize: ±{final_humanize}")
        print(f"{'─' * 60}")
        print()
        print_grid(layers, args.subdivision)
        for layer in layers:
            print(f"  {layer.name:>10}: note={layer.note}, vel={layer.velocity}, "
                  f"rot={layer.rotation}")
        print()

    # Generate MIDI
    midi_data = generate_midi(
        layers=layers,
        bpm=bpm,
        bars=args.bars,
        subdivision=args.subdivision,
        swing=final_swing,
        accent_prob=final_accent,
        accent_vel=args.accent_vel,
        humanize=final_humanize,
    )

    # Write file
    with open(args.output, 'wb') as f:
        f.write(midi_data)

    print(f"✓ Generated: {args.output}")
    print(f"  {len(layers)} layers, {bpm} BPM, {args.bars} bars")
    for layer in layers:
        hits = sum(layer.pattern)
        print(f"  • {layer.name}: E({layer.hits},{layer.steps}) → "
              f"{''.join('●' if s else '·' for s in layer.pattern)}")


if __name__ == '__main__':
    main()
