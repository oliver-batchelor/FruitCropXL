"""Plant files: the table of organs that ArchReader builds a plant from, and how well a built plant matches it."""
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

place = ['x', 'y', 'z']
axis_types = ('Trunk', 'Cordon', 'Upright', 'Dropper', 'oldShoot', 'OldShoot', 'Spur', 'AnnualShoot')
side_organs = ('LeafSTEM', 'LeafBODY', 'LeafEND', 'FruitSTEM', 'FruitBODY', 'FruitEND')
longest_piece, sharpest_turn, thinnest = 20., 70., .2  # cm, degrees, cm: the reader's own limits

def read(path: Path) -> pd.DataFrame:
  table = pd.read_csv(path)
  return table.rename(columns=str.lower)

def is_axis(types: pd.Series) -> pd.Series:
  return types.str.contains('|'.join(axis_types)) | (types == 'Shoot')

def pieces(table: pd.DataFrame) -> pd.DataFrame:
  """One row for each organ that has a length, with where it ends (x_end, ...). A piece of an axis ends where the next
  one of its axis starts; a blade or a fruit ends at its END row."""
  types = table.organ_type.fillna('NA')
  organ = 'organ_id'
  axis = table[is_axis(types)]
  after = axis.assign(segment_rank=axis.segment_rank - 1)[['plant_id', organ, 'segment_rank', *place]]
  axial = axis.merge(after, on=['plant_id', organ, 'segment_rank'], suffixes=('', '_end'))
  bodies = table[types.str.endswith('BODY')]
  ends = table[types.str.endswith('END')][['parent', *place]]
  return pd.concat([axial, bodies.merge(ends, left_on='id', right_on='parent', suffixes=('', '_end')).drop(columns='parent_end')], ignore_index=True)

def problems(table: pd.DataFrame) -> list[str]:
  """What the reader would refuse, skip or misplace."""
  found = []
  def note(bad: pd.DataFrame, text: str) -> None:
    if len(bad):
      found.append(f'{text}: {len(bad)} rows, ids {bad.id.head(8).tolist()}')
  types = table.organ_type.fillna('NA')
  note(table[table.id.duplicated()], 'id used more than once')
  note(table[~table.parent.isin(table.id) & (table.parent != -1)], 'parent is no row of the table')
  note(table[~(is_axis(types) | types.str.contains('|'.join(side_organs)) | types.str.contains('Bud|NA'))], 'organ_type the reader has no axis or organ for')
  note(table[table.z < 0], 'below the ground')
  note(table[is_axis(types) & (table.diameter < thinnest)], f'thinner than {thinnest} cm (the reader takes {thinnest} cm)')
  part = pieces(table)
  ahead = part[[f'{a}_end' for a in place]].values - part[place].values
  length = np.linalg.norm(ahead, axis=1)
  axis = is_axis(part.organ_type)
  trunk = axis & (part.order == 1)  # past these limits a piece is hung on as a side piece: still in its place, but for the trunk's
  note(part[trunk & (length > longest_piece)], f'piece of the trunk longer than {longest_piece:.0f} cm')
  note(part[length == 0], 'organ without length')
  way = part.assign(**dict(zip(('dx', 'dy', 'dz'), (ahead / np.maximum(length, 1e-9)[:, None]).T)))[trunk]
  joint = way.merge(way[['id', 'parent', 'organ_id', 'dx', 'dy', 'dz']], left_on=['id', 'organ_id'], right_on=['parent', 'organ_id'], suffixes=('_before', ''))
  straight = (joint[['dx', 'dy', 'dz']].values * joint[['dx_before', 'dy_before', 'dz_before']].values).sum(1)
  note(joint[straight < np.cos(np.radians(sharpest_turn))].drop(columns='id_before'), f'piece of the trunk that turns by more than {sharpest_turn:.0f} degrees from the one before it')
  parent = table.set_index('id')
  known = table[table.parent.isin(table.id)]
  carrier = parent.loc[known.parent]
  branch = is_axis(known.organ_type.fillna('NA')) & (known.organ_id.values != carrier.organ_id.values)
  note(known[branch & (known.order.values <= carrier.order.values) & (carrier.organ_type.fillna('NA').values != 'NA')], 'side axis whose order is not above its parent\'s')
  return found

def describe(table: pd.DataFrame) -> dict:
  part = pieces(table)
  length = np.linalg.norm(part[[f'{a}_end' for a in place]].values - part[place].values, axis=1)
  kinds = part.assign(length=length).groupby('organ_type').agg(count=('id', 'size'), axes=('organ_id', 'nunique'), total_length_cm=('length', 'sum'), mean_diameter_cm=('diameter', 'mean'), lowest_order=('order', 'min'), highest_order=('order', 'max'))
  return {'rows': len(table), 'plants': sorted(table.plant_id.unique().tolist()), 'organs': kinds.round(3).to_dict('index'),
          'leaf_area_cm2': round(float(table['area'].sum()), 1) if 'area' in table else None,
          'from_cm': table[place].min().round(1).tolist(), 'to_cm': table[place].max().round(1).tolist(), 'problems': problems(table)}

def to_scene(points: np.ndarray, row_orientation: float) -> np.ndarray:
  """Plant file places (cm; x along the row, y to its left, z up) in the model's scene (m). The scene is a mirror image, of
  the sun as well as of the plants: north is -y and east is x when rowOrientation is 0."""
  turn = np.radians(row_orientation)
  x, y, z = points.T / 100
  return np.stack([np.cos(turn) * x + np.sin(turn) * y, np.sin(turn) * x - np.cos(turn) * y, z], 1)

def compare(table: pd.DataFrame, built: pd.DataFrame, row_orientation: float) -> dict:
  """For each kind of organ: how many were built, and how far each given one is from the built one nearest to it."""
  part, result = pieces(table), {}
  for kind, given in part.groupby('organ_type'):
    there = built[built.organType == kind]
    line = {'given': len(given), 'built': len(there)}
    if len(there):
      ends = np.hstack([to_scene(given[columns].values, row_orientation) for columns in (place, [f'{a}_end' for a in place])])
      found = there[['x', 'y', 'z', 'endX', 'endY', 'endZ']].values
      _, nearest = cKDTree(found).query(ends)
      off = np.linalg.norm((found[nearest] - ends).reshape(-1, 2, 3), axis=2).max(1) * 1000
      length = np.linalg.norm(ends[:, 3:] - ends[:, :3], axis=1)
      line |= {'off_mm_median': round(float(np.median(off)), 2), 'off_mm_p95': round(float(np.quantile(off, .95)), 2), 'off_mm_most': round(float(off.max()), 2),
               'length_m_given': round(float(length.sum()), 3), 'length_m_built': round(float(there.length.sum()), 3),
               'diameter_mm_given': round(float(given.diameter.mean()) * 10, 2), 'diameter_mm_built': round(float(there.diameter.mean()) * 1000, 2)}
    result[kind] = line
  return result
