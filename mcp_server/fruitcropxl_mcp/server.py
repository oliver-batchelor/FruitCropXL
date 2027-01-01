"""FruitCropXL as tools an assistant can use: look at scenarios and plant files, run the model, read what it wrote, and check that it built the plant it was given."""
import asyncio
from pathlib import Path
from typing import Any
from mcp.server.fastmcp import FastMCP
from . import model, plant as plants

server = FastMCP('fruitcropxl', instructions="""FruitCropXL simulates one grapevine or apple tree hour by hour (light, photosynthesis, water, carbon, fruit).
Start from a scenario (scenarios, read_scenario), change what you need by section.option, and run it. One step is one hour.
To run a plant of your own, check its table with describe_plant, pass it to run as `plant`, and use compare to see that the model built it as given.
Plant files are in cm, x along the row, y to its left, z up, the ground at 0. rowOrientation is the compass bearing of x minus 90.""")

@server.tool()
def scenarios() -> list[dict]:
  """The scenarios to start from, with species, how the plant is made, and where."""
  result = []
  for name in model.scenario_files():
    options = model.read_scenario(name)['category']
    setup, files = options['module_configuration'], options['scenario_required_files']
    result.append({'scenario': name, 'species': setup['species'], 'initiation': setup['initiation_method'], 'plant_file': files.get('shootArchitecture_file'),
                   'parameters': setup['FILE_NAME_PLANT_PARAMETERS'], 'location': options['location']})
  return result

@server.tool()
def read_scenario(scenario: str, section: str | None = None) -> dict:
  """All options of a scenario, or those of one section such as planting_system, simulation_time or model_functionality."""
  options = model.read_scenario(scenario)['category']
  return options if section is None else options[section]

@server.tool()
def describe_plant(plant: str) -> dict:
  """What a plant file holds (organs, lengths, thickness, leaf area, extent) and what the reader would refuse or misplace. `problems` is empty for a good file."""
  return plants.describe(plants.read(Path(plant)))

@server.tool()
async def run(name: str, scenario: str, steps: int, plant: str | None = None, changes: dict[str, Any] | None = None, organ_tables: bool = True, cores: int = 4, wait: float = 100) -> dict:
  """Runs the model for a number of hours and waits up to `wait` seconds for it; ask `status` after that. An earlier run of the same name is replaced.

  plant: a plant file; the model then builds that plant alone, with nothing added to it. changes: options to set, as {"section.option": value}.
  organ_tables: also write one row for every leaf, internode and fruit, two hours after the start (at least 4 steps are needed) and then daily."""
  started = model.start(name, scenario, steps, Path(plant).resolve() if plant else None, changes or {}, organ_tables, cores)
  return await asyncio.to_thread(started.wait, wait)

@server.tool()
async def status(name: str, wait: float = 0) -> dict:
  """How far a run is and the tables it has written; waits up to `wait` seconds for it to end."""
  return await asyncio.to_thread(model.Run(name).wait, wait)

@server.tool()
def stop(name: str) -> dict:
  """Stops a run."""
  return model.stop(name)

@server.tool()
def read_table(name: str, table: str, columns: list[str] | None = None, where: str | None = None, summary: bool = False, limit: int = 50) -> dict:
  """Rows of a table a run wrote, e.g. plant-level-run (one row an hour), leafArray_run or internodeArray_run (one row an organ).

  where: a pandas query such as `organType == "Shoot" and rank > 3`. summary: count, mean, spread and range of each column in place of the rows.
  Without columns or summary only the column names come back with the first rows of the leading columns."""
  data = model.Run(name).table(table)
  if where:
    data = data.query(where)
  if columns:
    data = data[columns]
  if summary:
    return {'rows': len(data), 'summary': data.describe().T.to_dict('index')}
  names = list(data.columns)
  return {'rows': len(data), 'columns': names, 'values': data[names[:12] if not columns else names].head(limit).values.tolist()}

@server.tool()
def compare(name: str) -> dict:
  """Checks that the model built the plant file it was given: for each kind of organ the number given and built, how far apart they are in mm, and their length and thickness."""
  return model.Run(name).compare()

@server.tool()
def read_log(name: str, containing: str | None = None, lines: int = 60) -> list[str]:
  """The last lines of a run's log, or the last of those that contain a text (case ignored)."""
  found = model.Run(name).log.read_text(errors='replace').splitlines()
  return [line for line in found if containing is None or containing.lower() in line.lower()][-lines:]

if __name__ == '__main__':
  server.run()
