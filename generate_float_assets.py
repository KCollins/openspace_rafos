#!/usr/bin/env python3
"""
Generate OpenSpace v22.0 scene graph (.asset) and keyframe (.asset) files
from RAFOS oceanographic float CSV datasets, positioning floats and trails
above the 3D bathymetry heightmap.
"""

import argparse
from pathlib import Path
import pandas as pd

try:
    from tqdm import tqdm
except ImportError:
    # Lightweight fallback if tqdm is not installed
    def tqdm(iterable, desc="", unit="it", leave=True):
        items = list(iterable)
        total = len(items)
        for i, item in enumerate(items, 1):
            print(f"\r{desc}: {i}/{total} {unit}", end="", flush=True)
            yield item
        if leave:
            print()


def create_openspace_asset(
    df: pd.DataFrame,
    float_id: str,
    output_dir: Path,
    vessel_name: str = "RAFOS Floats",
) -> Path:
    """Create the main OpenSpace scene graph .asset file for a float."""
    start_time = df["datetime"].min().strftime("%Y-%m-%dT%H:%M:%S.00Z")
    end_time = df["datetime"].max().strftime("%Y-%m-%dT%H:%M:%S.00Z")

    asset_template = f"""local sun = asset.require("scene/solarsystem/sun/transforms")
local earthTransforms = asset.require("scene/solarsystem/planets/earth/globe")

-- Define the float model resource
local floatModel = asset.resource({{
    Name = "{float_id} Model",
    Type = "UrlSynchronization",
    Identifier = "{float_id}_model_res",
    Url = "https://raw.githubusercontent.com/kcollins/openspace_rafos/master/oceanographic_argo_profiling_float.glb",
    Version = 1
}})

-- The keyframes for the float's trajectory
local floatKeyframes = asset.require("./{float_id}_keyframes.asset")

-- Define the float's position
local floatPosition = {{
    Identifier = "FloatPosition_{float_id}",
    Parent = earthTransforms.Earth.Identifier,
    TimeFrame = {{
        Type = "TimeFrameInterval",
        Start = "{start_time}",
        End = "{end_time}"
    }},
    Transform = {{
        Translation = {{
            Type = "TimelineTranslation",
            Keyframes = floatKeyframes.keyframes
        }}
    }},
    GUI = {{
        Name = "{float_id} Position",
        Path = "/Float Tracks/{vessel_name}/{float_id}"
    }}
}}

-- Define the float model to be rendered
local floatRenderable = {{
    Identifier = "FloatModel_{float_id}",
    Parent = floatPosition.Identifier,
    TimeFrame = {{
        Type = "TimeFrameInterval",
        Start = "{start_time}",
        End = "{end_time}"
    }},
    Transform = {{
        Scale = {{
            Type = "StaticScale",
            Scale = 1000.0
        }}
    }},
    Renderable = {{
        Type = "RenderableModel",
        GeometryFile = floatModel .. "oceanographic_argo_profiling_float.glb",
        LightSources = {{
            sun.LightSource,
            {{
                Identifier = "Camera",
                Type = "CameraLightSource",
                Intensity = 0.5
            }}
        }}
    }},
    GUI = {{
        Name = "{float_id} Model",
        Path = "/Float Tracks/{vessel_name}/{float_id}"
    }}
}}

-- Define the trail
local floatTrail = {{
    Identifier = "FloatTrail_{float_id}",
    Parent = earthTransforms.Earth.Identifier,
    Renderable = {{
        Type = "RenderableTrailTrajectory",
        Enabled = true,
        Translation = {{
            Type = "TimelineTranslation",
            Keyframes = floatKeyframes.keyframes
        }},
        Color = {{ 1.0, 0.5, 0.0 }},
        StartTime = "{start_time}",
        EndTime = "{end_time}",
        SampleInterval = 60,
        EnableFade = true
    }},
    GUI = {{
        Name = "{float_id} Trail",
        Path = "/Float Tracks/{vessel_name}/{float_id}",
        Focusable = false
    }}
}}

asset.onInitialize(function()
    openspace.addSceneGraphNode(floatPosition)
    openspace.addSceneGraphNode(floatRenderable)
    openspace.addSceneGraphNode(floatTrail)
end)

asset.onDeinitialize(function()
    openspace.removeSceneGraphNode(floatTrail)
    openspace.removeSceneGraphNode(floatRenderable)
    openspace.removeSceneGraphNode(floatPosition)
end)

asset.export(floatPosition)
asset.export(floatRenderable)
asset.export(floatTrail)
"""

    asset_path = output_dir / f"{float_id}.asset"
    asset_path.write_text(asset_template.strip() + "\n", encoding="utf-8")
    return asset_path


def create_openspace_keyframes(
    df: pd.DataFrame,
    float_id: str,
    output_dir: Path,
    cruise: str = "RAFOS",
) -> Path:
    """Generate an OpenSpace keyframe .asset file anchored to the bathymetry heightmap."""
    lines = ["local keyframes = {"]

    for row in tqdm(
        df.itertuples(index=False),
        desc=f"    Building keyframes ({float_id})",
        unit="pts",
        leave=False,
    ):
        iso_time = row.datetime.strftime("%Y-%m-%dT%H:%M:%S")
        # Ensure depth and bottom depth are negative (meters below sea level)
        depth_m = -abs(float(row.depth_m))
        bottom_depth_m = -abs(float(row.bottom_depth_m))
        # Height above seafloor (clamped at >= 0 m to avoid clipping below bathymetry)
        height_above_bottom = max(0.0, depth_m - bottom_depth_m)

        entry = f'''  ["{iso_time}"] = {{
    Type = "GlobeTranslation",
    Globe = "Earth",
    Longitude = {row.lon},
    Latitude = {row.lat},
    Altitude = {height_above_bottom:.2f},
    HeightAboveBottom = {height_above_bottom:.2f},
    Depth = {depth_m:.2f},
    BottomDepth = {bottom_depth_m:.2f},
    Temperature = {row.temp},
    Pressure = {row.pressure},
    UseHeightmap = true
  }},'''
        lines.append(entry)

    lines.append("}\n")
    lines.append('asset.export("keyframes", keyframes)\n')

    meta = f'''asset.meta = {{
  Name = "Float Track Position: {float_id}",
  Description = [[This asset provides 3D position, depth, and height-above-bottom information for the float track {float_id} ({cruise}).]],
  Author = "OpenSpace Team",
  URL = "https://www.openspaceproject.com",
  License = "MIT license"
}}'''
    lines.append(meta)

    keyframe_path = output_dir / f"{float_id}_keyframes.asset"
    keyframe_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return keyframe_path


def process_csv_file(csv_path: Path, output_dir: Path, vessel_group: str) -> None:
    """Load a float depth CSV, clean missing rows, and write both OpenSpace assets."""
    float_id = csv_path.stem.replace("_depth", "")
    print(f"\n[{float_id}] Reading {csv_path}...")

    df = pd.read_csv(csv_path)
    raw_count = len(df)

    # Rename columns to clean attribute names for fast itertuples() iteration
    column_map = {
        "Date (yyyy-MMM-dd hh:mm)": "date_str",
        "Latitude (N)": "lat",
        "Longitude (W)": "lon",
        "Temperature (C)": "temp",
        "Pressure (dbar)": "pressure",
        "Bottom Depth (m)": "bottom_depth_m",
        "Depth (m)": "depth_m",
    }

    missing_cols = [col for col in column_map if col not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing expected columns in {csv_path.name}: {missing_cols}")

    df = df.rename(columns=column_map).dropna(subset=list(column_map.values())).copy()
    dropped_count = raw_count - len(df)

    # Parse timestamps in UTC and sort chronologically
    df["datetime"] = pd.to_datetime(df["date_str"], format="mixed", utc=True)
    df = df.sort_values("datetime").reset_index(drop=True)

    # Compute height above seafloor for summary diagnostics
    depth_neg = -abs(df["depth_m"])
    bottom_neg = -abs(df["bottom_depth_m"])
    hab = (depth_neg - bottom_neg).clip(lower=0.0)

    start_str = df["datetime"].min().strftime("%Y-%m-%d %H:%M UTC")
    end_str = df["datetime"].max().strftime("%Y-%m-%d %H:%M UTC")

    print(f"  -> Valid rows         : {len(df):,} (dropped {dropped_count:,} incomplete rows)")
    print(f"  -> Time span          : {start_str} to {end_str}")
    print(f"  -> Depth range        : {depth_neg.min():.2f} m to {depth_neg.max():.2f} m")
    print(f"  -> Height above bottom: {hab.min():.2f} m to {hab.max():.2f} m")

    asset_path = create_openspace_asset(df, float_id, output_dir, vessel_name=vessel_group)
    print(f"  -> Wrote scene asset   : {asset_path}")

    keyframe_path = create_openspace_keyframes(df, float_id, output_dir, cruise=vessel_group)
    print(f"  -> Wrote keyframe asset: {keyframe_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert RAFOS float depth CSV files into OpenSpace v22.0 assets."
    )
    parser.add_argument(
        "-d", "--data-dir", type=Path, default=Path("Data"),
        help="Directory containing *_depth.csv files (default: Data)"
    )
    parser.add_argument(
        "-o", "--output-dir", type=Path, default=Path("Assets"),
        help="Directory to write generated .asset files (default: Assets)"
    )
    parser.add_argument(
        "-p", "--pattern", type=str, default="*_depth.csv",
        help="Glob pattern for discovering float CSVs (default: *_depth.csv)"
    )
    parser.add_argument(
        "-g", "--group", type=str, default="RAFOS Floats",
        help="GUI parent folder name in OpenSpace (default: 'RAFOS Floats')"
    )
    args = parser.parse_args()

    print("=" * 64)
    print("OpenSpace v22.0 RAFOS Float Asset Generator (Bathymetry Mode)")
    print("=" * 64)
    print(f"Input directory : {args.data_dir.resolve()}")
    print(f"Output directory: {args.output_dir.resolve()}")
    print(f"File pattern    : {args.pattern}")

    if not args.data_dir.exists():
        raise FileNotFoundError(f"Data directory not found: {args.data_dir}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    csv_files = sorted(args.data_dir.glob(args.pattern))

    if not csv_files:
        print(f"\nNo files matching '{args.pattern}' found in {args.data_dir}.")
        return

    print(f"Discovered {len(csv_files)} dataset(s): {[f.name for f in csv_files]}")

    for csv_path in tqdm(csv_files, desc="Overall Progress", unit="float"):
        process_csv_file(csv_path, args.output_dir, args.group)

    print("\n" + "=" * 64)
    print(f"Done! Successfully generated assets for {len(csv_files)} float(s) in '{args.output_dir}/'.")
    print("=" * 64)


if __name__ == "__main__":
    main()