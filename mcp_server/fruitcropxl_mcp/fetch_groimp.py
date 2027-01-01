"""Fetch the GroIMP image FruitCropXL is run with and unpack it, so the model runs without Apptainer or Docker."""
import argparse, hashlib, json, subprocess, urllib.request
from pathlib import Path
from .model import default_groimp

repository = 'junqi108/groimp'
digest = 'sha256:4d5ca3dfea67d8c5ee053136e639196a7c0866c8ad279dc9ed94adbb7c39f72d'
page = 4096

def download(target: Path) -> None:
  token = json.load(urllib.request.urlopen(f'https://ghcr.io/token?scope=repository:{repository}:pull'))['token']
  request = urllib.request.Request(f'https://ghcr.io/v2/{repository}/blobs/{digest}')
  request.add_unredirected_header('Authorization', f'Bearer {token}')  # the blob itself is served by another host
  found = hashlib.sha256()
  with urllib.request.urlopen(request) as source, target.open('wb') as file:
    while block := source.read(1 << 20):
      found.update(block); file.write(block)
  if f'sha256:{found.hexdigest()}' != digest:
    target.unlink()
    raise SystemExit(f'the image is not the expected one: sha256:{found.hexdigest()}')

def squashfs_offset(image: Path) -> int:
  """Where the file system starts inside the image: it is laid on a page boundary."""
  with image.open('rb') as file:
    for offset in range(0, 1 << 20, page):
      file.seek(offset)
      if file.read(4) == b'hsqs':
        return offset
  raise SystemExit(f'no file system in {image}')

def main() -> None:
  options = argparse.ArgumentParser(description=__doc__)
  options.add_argument('--to', type=Path, default=default_groimp, help='folder to unpack into')
  options.add_argument('--image', type=Path, help='a groimp.sif you already have')
  given = options.parse_args()
  given.to.parent.mkdir(parents=True, exist_ok=True)
  image = given.image or given.to.parent / 'groimp.sif'
  if not image.exists():
    download(image)
  subprocess.run(['unsquashfs', '-q', '-n', '-no-xattrs', '-o', str(squashfs_offset(image)), '-d', str(given.to), str(image)], check=True)
  print(f'GroIMP is in {given.to}')

if __name__ == '__main__':
  main()
