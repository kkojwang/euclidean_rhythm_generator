# Euclidean Rhythm Generator

Generate MIDI drum patterns programmatically using Euclidean (Bjorklund) rhythms.

## About

This tool creates MIDI files from one or more rhythmic layers where each layer is an `hits/steps` Euclidean rhythm.

Features:
- CLI usage with layers, presets, rotation, swing, accent, humanize
- Built-in presets (tresillo, bossa, afrobeat, etc.)
- Weather sonification via Open-Meteo (no API key required)
- Pure Python MIDI writer (no external MIDI libraries)

## Requirements

- Python 3.8+
- macOS / Linux / Windows
- Internet for `--weather` options

## Install

```bash
# optional: create virtual env
python3 -m venv venv
source venv/bin/activate

# no external dependencies required, just run the script
cd "Euclidian Rhythm Generator"
```

## CLI Examples

Generate a 4x16 kick + 3x8 snare + 7x16 hat pattern:

```bash
python3 euclidean_rhythm_gen.py --layer kick 4 16 --layer snare 3 8 --layer hat 7 16 --output my_rhythm.mid
```

Rotate the kick layer by 2 steps and set tempo:

```bash
python3 euclidean_rhythm_gen.py --preset tresillo --rotate kick 2 --bpm 128 --bars 8 --swing 0.1 --accent 0.2 --verbose
```

List built-in presets:

```bash
python3 euclidean_rhythm_gen.py --list-presets
```

Weather-based sonification:

```bash
python3 euclidean_rhythm_gen.py --weather tokyo --weather-hours 12 --weather-mode stormy --output tokyo_storm.mid
```

Use a preset and save output:

```bash
python3 euclidean_rhythm_gen.py --preset bossa --output bossa.mid
```

Dry-run view of output pattern and metadata:

```bash
python3 euclidean_rhythm_gen.py --preset polymetric --verbose --bars 4 --subdivision 16
```

## Python API Example

You can also use the core functions directly from Python:

```python
from euclidean_rhythm_gen import Layer, euclidean, rotate_pattern, generate_midi

# Define layers
kick = Layer(name='kick', hits=4, steps=16, note=36, velocity=100)
snare = Layer(name='snare', hits=2, steps=16, note=38, velocity=110)
hat = Layer(name='hat', hits=7, steps=16, note=42, velocity=90)

# Build and rotate patterns
for layer in (kick, snare, hat):
    layer.pattern = euclidean(layer.hits, layer.steps)
    if layer.name == 'hat':
        layer.pattern = rotate_pattern(layer.pattern, 2)

# Generate MIDI bytes
midi_data = generate_midi(layers=[kick, snare, hat], bpm=120, bars=4, subdivision=16, swing=0.08)

# Write to file
with open('programmatic_rhythm.mid', 'wb') as f:
    f.write(midi_data)
print('Saved programmatic_rhythm.mid')
```

## Built-in Presets

- `tresillo`
- `four-on-floor`
- `afrobeat`
- `bossa`
- `halftime`
- `polymetric`
- `minimal`

## Weather Modes

Supported modes: `auto`, `stormy`, `calm`, `breezy`, `humid`.

```bash
python3 euclidean_rhythm_gen.py --list-weather-modes
```

## Troubleshooting

- If you run into CORS or network errors with weather lookup, check internet connectivity.
- If you want to re-generate from scratch, remove any old MIDI output file and re-run.
