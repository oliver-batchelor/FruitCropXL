"""Runs FruitCropXL without a screen, each run in a folder of its own, so the repository's scenarios and outputs stay untouched."""
import atexit, json, os, shutil, signal, subprocess, time
from dataclasses import dataclass
from pathlib import Path
import pandas as pd
from . import plant as plants

repository = Path(__file__).resolve().parents[2]
scenarios = repository / 'Model_scenarios'
default_groimp = repository / 'mcp_server/groimp/rootfs'
groimp = Path(os.environ.get('FRUITCROPXL_GROIMP', default_groimp))
runs = Path(os.environ.get('FRUITCROPXL_RUNS', repository / 'mcp_server/runs'))
memory = os.environ.get('FRUITCROPXL_MEMORY', '8g')
option_file = 'model.options.run.json'
crash = 'Unexpected Exception'  # GroIMP logs this and then stays up, doing nothing
running: dict[str, subprocess.Popen] = {}

@dataclass(frozen=True)
class Run:
  name: str

  @property
  def folder(self) -> Path: return runs / self.name
  @property
  def output(self) -> Path: return self.folder / 'output' / 'run'
  @property
  def log(self) -> Path: return self.folder / 'log.txt'
  @property
  def options(self) -> dict: return json.loads((self.folder / 'scenarios' / option_file).read_text())['category']
  @property
  def steps(self) -> int: return json.loads((self.folder / 'run.json').read_text())['steps']

  def table(self, name: str) -> pd.DataFrame:
    return pd.read_csv(self.output / f'{name}.csv')

  def status(self) -> dict:
    """Where the run is. A run has ended well when the model said it wrote its last step."""
    job = running.get(self.name)
    progress = self.output / 'run-progress.csv'
    steps = pd.read_csv(progress) if progress.exists() else None
    log = self.log.read_text(errors='replace')
    ended = 'Ending the model execution' in log[-4000:]
    state = 'running' if job is not None and job.poll() is None else 'finished' if ended else 'failed'
    result = {'run': self.name, 'state': state, 'steps_wanted': self.steps, 'steps_done': int((steps.stage == 'step_complete').sum()) if steps is not None else 0,
              'tables': sorted(p.stem for p in self.output.glob('*.csv')) if self.output.exists() else []}
    if state == 'failed':
      result['error'] = log[log.index(crash):][:1500] if crash in log else log[-3000:]
    return result

  def wait(self, seconds: float) -> dict:
    """Waits for the run to end, and ends it when the model has crashed."""
    job, until = running.get(self.name), time.monotonic() + seconds
    while job is not None and job.poll() is None:
      if crash in self.log.read_text(errors='replace'):
        end(job)
      elif time.monotonic() >= until:
        break
      else:
        time.sleep(.5)
    return self.status()

  def compare(self) -> dict:
    """The plant as built against the plant file, from the organ tables of the first hour that has them."""
    found = []
    for name in ('internode', 'leaf', 'fruit'):
      path = self.output / f'{name}Array_run.csv'
      if path.exists():
        table = pd.read_csv(path)
        found.append(table[table.timestamp == table.timestamp.min()])
    if not found:
      raise ValueError('this run wrote no organ tables: run with organ_tables=true, and steps past outputOrganArrayHour')
    table = plants.read(self.folder / 'input' / self.options['scenario_required_files']['shootArchitecture_file'])
    return plants.compare(table, pd.concat(found), self.options['planting_system']['rowOrientation'])

def scenario_files() -> dict[str, Path]:
  return {p.name.removeprefix('model.options.').removesuffix('.json'): p for p in sorted(scenarios.glob('model.options.*.json'))}

def read_scenario(name: str) -> dict:
  files = scenario_files()
  if name not in files:
    raise ValueError(f'no scenario {name}; there are {", ".join(files)}')
  return json.loads(files[name].read_text())

def changed(options: dict, changes: dict[str, object]) -> dict:
  """Scenario options with some set anew, each named section.option."""
  for name, value in changes.items():
    section, _, option = name.partition('.')
    if option not in options['category'].get(section, {}):
      raise ValueError(f'the scenario has no option {name}')
    options['category'][section][option] = value
  return options

def plant_changes(path: Path) -> dict[str, object]:
  """Options that build exactly the plant of a file: nothing added to it, on its own, its shape kept."""
  return {'module_configuration.initiation_method': 'ArchReader', 'scenario_required_files.shootArchitecture_file': path.name,
          'model_functionality.useStaticArc': True, 'model_functionality.addLeaves': False, 'model_functionality.addBuds': False,
          'planting_system.nrStrips': 1, 'planting_system.nrRows': 1, 'planting_system.nrPlants': 1, 'planting_system.borderRows': 0, 'planting_system.borderPlants': 0}

def start(name: str, scenario: str, steps: int, plant: Path | None, changes: dict[str, object], organ_tables: bool, cores: int) -> Run:
  run = Run(name)
  if running.get(name) is not None and running[name].poll() is None:
    raise ValueError(f'run {name} is still going')
  if not (groimp / 'usr/share/GroIMP/core.jar').exists():
    raise ValueError(f'no GroIMP in {groimp}: `pixi run fetch-groimp`, or set FRUITCROPXL_GROIMP')
  options = read_scenario(scenario)
  hour = int(changes.get('simulation_time.hourOfDay', options['category']['simulation_time']['hourOfDay']))
  settings = plant_changes(plant) if plant else {}
  if organ_tables:
    settings |= {f'output_controls.{o}': True for o in ('useOrganArrays', 'outputIndividualFruit', 'outputIndividualLeaf', 'outputIndividualInternode')}
    settings |= {'output_controls.outputOrganArrayEveryNDays': 1, 'output_controls.outputOrganArrayHour': (hour + 2) % 24}
  options = changed(options, settings | changes)
  if run.folder.exists():
    shutil.rmtree(run.folder)
  home = run.folder / 'home'
  for folder in (home / '.java/.userPrefs', home / '.grogra.de-platform/log', run.folder / 'scenarios', run.folder / 'input', run.folder / 'output'):
    folder.mkdir(parents=True)
  for file in scenarios.iterdir():
    if file.is_file():
      shutil.copy(file, run.folder / 'scenarios')
  (run.folder / 'scenarios' / option_file).write_text(json.dumps(options, indent=2))
  (run.folder / 'run.json').write_text(json.dumps({'scenario': scenario, 'steps': steps, 'plant': str(plant) if plant else None, 'changes': changes}, indent=2))
  if plant:
    shutil.copy(plant, run.folder / 'input')
  command = [str(groimp / 'usr/lib/jvm/java-21-openjdk-amd64/bin/java'), '-Djava.awt.headless=true', f'-Duser.home={home}', f'-Djava.util.prefs.userRoot={home}/.java/.userPrefs',
             f'-Xmx{memory}', '-Xss16m', '-XX:+UseSerialGC', '-noverify', '-jar', str(groimp / 'usr/share/GroIMP/core.jar'), '--headless', '-Xrun',
             f'-XmodelPath={repository}/', f'-XmodelScenarioPath={run.folder}/scenarios', f'-XoutputPath={run.folder}/output', f'-XnCores={cores}',
             '-XvalidationTestScenario=default', f'-XmodelOptions={option_file}', f'-XrunEndSteps={steps + 1}']  # the model stops one short of it
  if plant:
    command.append(f'-XshootArchitecturePath={run.folder}/input/')
  with run.log.open('w') as log:
    running[name] = subprocess.Popen([*command, str(repository / 'Scripts/project.gs')], stdout=log, stderr=subprocess.STDOUT, env=os.environ | {'HOME': str(home)}, start_new_session=True)
  return run

def end(job: subprocess.Popen) -> None:
  os.killpg(job.pid, signal.SIGTERM)
  job.wait(20)

def stop(name: str) -> dict:
  job = running.get(name)
  if job is not None and job.poll() is None:
    end(job)
  return Run(name).status()

@atexit.register
def stop_all() -> None:
  for job in running.values():
    if job.poll() is None:
      end(job)
