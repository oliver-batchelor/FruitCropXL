# FruitCropXL as MCP tools

An [MCP](https://modelcontextprotocol.io) server that lets an assistant run FruitCropXL without a screen: choose a scenario, change its options, give it a plant of your own, run it, read the tables it writes, and check that the plant it built is the plant it was given. Every run has its own folder, so the repository's scenarios and outputs stay as they are.

## Set up

```bash
cd mcp_server
pixi install
pixi run fetch-groimp     # GroIMP 2.2.1 from the project's own image (687 MB), unpacked: no Apptainer or Docker needed
pixi run test             # a small grapevine through the whole path, about 10 s
```

Add it to an assistant, for example Claude Code:

```bash
claude mcp add fruitcropxl -- pixi run --manifest-path /path/to/FruitCropXL/mcp_server/pixi.toml serve
```

| Variable | Meaning | Default |
|---|---|---|
| `FRUITCROPXL_GROIMP` | the unpacked GroIMP image | `mcp_server/groimp/rootfs` |
| `FRUITCROPXL_RUNS` | where runs are kept | `mcp_server/runs` |
| `FRUITCROPXL_MEMORY` | memory of the simulator | `8g` |

## Tools

| Tool | What it does |
|---|---|
| `scenarios`, `read_scenario` | the scenarios to start from and their options |
| `describe_plant` | organs, lengths, thickness and leaf area of a plant file, and what the reader would refuse or misplace |
| `run`, `status`, `stop` | run a scenario for a number of hours, with options changed by `section.option` and, if given, a plant file |
| `read_table` | rows or a summary of any table a run wrote |
| `compare` | the plant as built against the plant file: counts, distances in mm, length, thickness |
| `read_log` | the end of a run's log, or the lines with a given text |

## Plant files

One row for each place where an organ starts, in cm: x along the row, y to its left, z up, the ground at 0. Column names are read without regard to case.

| Column | Meaning |
|---|---|
| `id`, `parent` | the row, and the row it grows from. The first row is `1`, parent `-1`, type `NA`, at the foot of the trunk |
| `organ_id` | the same for all rows of one axis, and for the three rows of a leaf or fruit |
| `organ_type` | `Trunk`; `Cordon` for lasting wood, canes included (`Cane` is drawn, but its pieces aren't joined into an axis); `Spur`; `Shoot` for this year's shoots; `LeafSTEM`, `LeafBODY`, `LeafEND`; `FruitSTEM`, `FruitBODY`, `FruitEND` |
| `order` | trunk 1, cordon 2, spur 3, shoot 4, its side shoots 5 and on; a leaf or fruit one above the axis it is on. Carbon and water are passed along by order and rank, so a branch always has a higher order than what it grows from |
| `segment_rank` | the piece's number along its axis from 1; for a leaf or fruit, its internode's |
| `Axis2ID` … `Axis9ID` | the way to the organ: cordon, node of the cordon, shoot, and on. The model takes `Axis2ID` as cordon number and `Axis3ID` as node number |
| `diameter` | thickness; for a blade or fruit its width |
| `age` | days; `-1` lets the model guess from the rank, taking every shoot to have as many leaves as the scenario's `MAX_PHYTOMER_NUM` |
| `area` | optional, `LeafBODY` only: measured one-sided blade area in cm². The blade keeps its length and takes the width that gives this area. Without it every blade has the proportions of the species' template |

A piece of an axis runs to the next row of its axis, so an axis ends with a row that is only a place. What grows from an axis hangs at the **end** of its parent piece: give it the piece that ends at its node. A piece longer than 20 cm, or turning by more than 70° from the one before, isn't joined to its axis but hung on it as a side piece: on the trunk that puts it out of place, elsewhere not.

`planting_system.rowOrientation` is the compass bearing of x minus 90. The scene itself is a mirror image (north is -y), of the sun and the plants alike, so plant files need no mirroring; `compare` allows for it.
