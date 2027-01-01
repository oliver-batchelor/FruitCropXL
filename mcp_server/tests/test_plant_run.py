"""A small grapevine goes through the whole path: plant file, model run, organ tables, comparison, all over the MCP protocol."""
import asyncio, json, os, sys
from pathlib import Path
import numpy as np
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from fruitcropxl_mcp import model, plant as plants

axes = [f'Axis{i}ID' for i in range(2, 10)]

def small_vine() -> str:
  """Trunk, two canes laid along the row, five shoots on each with six leaves, a bunch on the second node of every shoot."""
  rows, organ = [[1, 1, 0, 0, 0, -1, 'NA', 0, 0, 0, 0, *[0] * 8, -1, 0]], 0
  def add(organ: int, order: int, rank: int, parent: int, kind: str, diameter: float, at, path: list[int], age: float = -1, area: float = 0) -> int:
    rows.append([len(rows) + 1, 1, organ, order, rank, parent, kind, diameter, *np.round(at, 4), *path, *[0] * (8 - len(path)), age, area])
    return len(rows)
  trunk = [add(1, 1, i + 1, i + 1, 'Trunk', 5, (0, 0, 15 * i), []) for i in range(6)]
  organ = 1
  for cane, way in ((1, 1), (2, -1)):
    organ += 1
    wood = [trunk[-2]]
    for i in range(7):
      wood.append(add(organ, 2, i + 1, wood[-1], 'Cordon', 1, (way * 10 * i, 0, 75), [cane], 365))
    for node in range(2, 7):
      organ += 1
      foot, path = np.array([way * 10 * (node - 1), 0, 75]), [cane, node, organ]
      shoot = [wood[node - 1]]
      for i in range(7):
        shoot.append(add(organ, 4, i + 1, shoot[-1], 'Shoot', .6, foot + [0, .5 * i, 6 * i], path, 2. * (7 - i)))
      for i in range(1, 7):
        side, at = -1 if i % 2 else 1, foot + [0, .5 * i, 6 * i]
        kinds = ['Leaf', 'Fruit'] if i == 2 else ['Leaf']
        for kind, turn in zip(kinds, (1, -1)):
          organ += 1
          out = np.array([2, 5 * side * turn, 2.])
          body = add(organ, 5, i, shoot[i], f'{kind}STEM', .2, at, path)
          body = add(organ, 5, i, body, f'{kind}BODY', 3, at + out, path, -1, 60 if kind == 'Leaf' else 0)
          add(organ, 5, i, body, f'{kind}END', 3, at + 2.2 * out, path)
  head = ['id', 'plant_id', 'organ_id', 'order', 'segment_rank', 'parent', 'organ_type', 'diameter', 'x', 'y', 'z', *axes, 'age', 'area']
  return '\n'.join(','.join(map(str, row)) for row in [head, *rows])

@pytest.fixture
def vine(tmp_path: Path) -> Path:
  path = tmp_path / 'vine.csv'
  path.write_text(small_vine())
  return path

def test_problems_are_found(vine: Path):
  table = plants.read(vine)
  assert plants.problems(table) == []
  shoot, trunk = (table.index[table.organ_type == kind][3] for kind in ('Shoot', 'Trunk'))
  assert any('longer than' in p for p in plants.problems(table.assign(z=table.z.where(table.index != trunk, 400))))
  assert any('turns by more' in p for p in plants.problems(table.assign(x=table.x.where(table.index != trunk, 90))))
  assert any('no row' in p for p in plants.problems(table.assign(parent=table.parent.where(table.index != shoot, 99999))))
  assert any('no axis or organ' in p for p in plants.problems(table.assign(organ_type=table.organ_type.where(table.index != shoot, 'Tendril'))))

def test_model_builds_the_plant(vine: Path, tmp_path: Path):
  async def go() -> tuple[dict, dict, dict]:
    server = StdioServerParameters(command=sys.executable, args=['-m', 'fruitcropxl_mcp.server'], env=dict(os.environ) | {'FRUITCROPXL_RUNS': str(tmp_path / 'runs')})
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
      await session.initialize()
      async def call(tool: str, **given) -> dict:
        answer = await session.call_tool(tool, given)
        assert not answer.isError, answer.content
        return json.loads(answer.content[0].text)
      ended = await call('run', name='vine', scenario='HGU.cane.20', steps=4, plant=str(vine), changes={'simulation_time.hourOfDay': 10, 'planting_system.rowOrientation': 30})
      return ended, await call('compare', name='vine'), await call('read_table', name='vine', table='plant-level-run', columns=['leafArea', 'leafNumber', 'carbonAssimilation'])
  ended, match, plant = asyncio.run(go())
  assert (ended['state'], ended['steps_done']) == ('finished', 4)
  assert {kind: line['built'] for kind, line in match.items()} == {'Trunk': 5, 'Cordon': 12, 'Shoot': 60, 'LeafBODY': 60, 'FruitBODY': 10}
  assert all(line['given'] == line['built'] and line['off_mm_most'] < 1 for line in match.values()), match
  area, leaves, carbon = plant['values'][0]
  assert leaves == 60 and area == pytest.approx(60 * 60e-4, rel=.05) and carbon > 0

def test_a_crash_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
  monkeypatch.setattr(model, 'runs', tmp_path)
  ended = model.start('crash', 'HGU.cane.20', 2, None, {'simulation_time.START_YEAR': 2090}, False, 2).wait(60)
  assert ended['state'] == 'failed' and 'IndexOutOfBoundsException' in ended['error']
