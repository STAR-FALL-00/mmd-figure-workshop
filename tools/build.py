# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild the two Blender extensions in a fresh staging directory (Python 3.11+)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'mmd_figure_workshop'
def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

def add_wheels(target, cache, offline):
    lock = json.loads((ROOT/'wheels.lock.json').read_text('utf8'))
    expected = tomllib.loads((SRC/'blender_manifest.toml').read_text('utf8'))['wheels']
    if sorted('./wheels/'+x for x in lock) != sorted(expected):
        raise RuntimeError('wheel list differs from manifest')
    target.mkdir()
    cache.mkdir(parents=True, exist_ok=True)
    for name,info in lock.items():
        if Path(name).name != name or not name.endswith('.whl'):
            raise ValueError(name)
        src=cache/name
        if not src.exists():
            if offline:
                raise FileNotFoundError(src)
            url=info['url']
            if not url.startswith('https://files.pythonhosted.org/packages/'):
                raise ValueError('unexpected origin')
            with urllib.request.urlopen(url,timeout=90) as response:
                data=response.read(64*1024*1024)
            if hashlib.sha256(data).hexdigest()!=info['sha256']:
                raise ValueError('unexpected download hash: '+name)
            with src.open('xb') as f:
                f.write(data)
        if digest(src)!=info['sha256']:
            raise ValueError('incorrect wheel hash: '+name)
        shutil.copyfile(src,target/name)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--blender',default='blender')
    cli.add_argument('--cache',type=Path,default=ROOT/'.cache'/'wheels')
    cli.add_argument('--out',type=Path,default=ROOT/'dist')
    cli.add_argument('--offline',action='store_true')
    cli.add_argument('--pose-only',action='store_true')
    args=cli.parse_args()
    blender=shutil.which(args.blender)
    if not blender:
        raise SystemExit('Use --blender with the path of the Blender executable.')
    out=args.out.resolve()
    if out.is_relative_to(SRC):
        raise ValueError('Choose an output directory outside of the extension source')
    out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix='mfw-build-',dir=out) as temp:
        stage=Path(temp)/SRC.name
        build=Path(temp)/'packages'
        build.mkdir()
        env={**os.environ,'BLENDER_USER_RESOURCES':str(Path(temp)/'profile'),'PYTHONPATH':'','PYTHONDONTWRITEBYTECODE':'1'}
        # Never copy credentials, blend files, test outputs or wheel caches.
        for src in SRC.rglob('*'):
            if not src.is_file() or src.suffix not in ('.py','.toml','.html','.js','.txt','.md') or any(x.startswith('.') for x in src.relative_to(SRC).parts):
                continue
            if src.is_symlink() or not src.resolve().is_relative_to(SRC):
                raise ValueError(src)
            dst=stage/src.relative_to(SRC)
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(src,dst)
        projects=[stage/'pose_spring']
        if not args.pose_only:
            add_wheels(stage/'wheels',args.cache.resolve(),args.offline)
            projects.append(stage)
        result=[]
        for project in projects:
            manifest=tomllib.loads((project/'blender_manifest.toml').read_text('utf8'))
            for cmd in (['validate'],['build','--output-dir',str(build)]):
                subprocess.run([blender,'-b','--factory-startup','--disable-autoexec','--offline-mode','--command','extension',*cmd],cwd=project,env=env,check=True)
            product=build/(manifest['id']+'-'+manifest['version']+'.zip')
            with zipfile.ZipFile(product) as z:
                files={x.relative_to(project).as_posix() for x in project.rglob('*') if x.is_file()}-{'pose_spring/blender_manifest.toml'}
                if len(z.namelist())!=len(files) or files!=set(z.namelist()) or any(z.read(x)!=(project/x).read_bytes() for x in files):
                    raise RuntimeError('unexpected extension payload')
            if (out/product.name).exists():
                raise FileExistsError('Select a fresh --out: '+product.name)
            result.append(product)
        for product in result:
            shutil.copyfile(product,out/product.name)
            print(digest(product),product.name)
if __name__=='__main__':
    main()
