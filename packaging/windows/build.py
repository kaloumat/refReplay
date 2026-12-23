"""Build a Windows x64 installer or portable ZIP (Python >=3.11, pip, pefile, NSIS >=3.11)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
PYTHON_VERSION='3.14.10'
PYTHON_SOURCES={
 'python.org':(f'https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip',
               '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'),
 'nuget':(f'https://api.nuget.org/v3-flatcontainer/python/{PYTHON_VERSION}/python.{PYTHON_VERSION}.nupkg',
          'f54ba67c9951c3d773ea47d2bb095150c037c399f0423a968bcda22809241784')}
WHEELS={
 'cv2_enumerate_cameras-1.4.0-cp310-abi3-win_amd64.whl':'0dcc60c0cc1638bbfb381d0430391d3aabb70324e5eef338d018831207813060',
 'av-17.1.0-cp311-abi3-win_amd64.whl':'5df5c1172ef1cf65a1529d612f7da7798ce2cf82c1ff7212466b538a6cc7214c',
 'numpy-2.5.4-cp314-cp314-win_amd64.whl':'2ca144f15135b6212a5c47b1e2aeca6e412f102f95a2d5d88d8aec77eb255de3',
 'opencv_python_headless-5.0.0.93-cp37-abi3-win_amd64.whl':'829717b6a95554f273e49e357cee3b3a2a26b6f4842fbc1bed2b45bdd8f87e0e',
 'pyside6_essentials-6.12.0-cp310-abi3-win_amd64.whl':'c9a95102aa23c1f86516a30d5a9be37552d324eee7e567eb7508973f1218cb42',
 'shiboken6-6.12.0-cp310-abi3-win_amd64.whl':'a1906cb8116869178c64b6bab52623bbc8b4ceed7b30bfc3c9aa0f6e67f6438e'}


def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  while chunk:=f.read(1024*1024):h.update(chunk)
 return h.hexdigest()


def extract(path,dest):
 dest=Path(dest).resolve()
 with ZipFile(path) as z:
  for item in z.infolist():
   if not (dest/item.filename).resolve().is_relative_to(dest):raise ValueError('Unsafe archive path')
  z.extractall(dest)


def extract_python(archive,runtime):
 if archive.suffix=='.nupkg':
  # The PSF's x64 NuGet package keeps the standard library and DLLs in
  # separate directories. Leave out development headers, import libs and pip.
  with tempfile.TemporaryDirectory(dir=archive.parent) as temp:
   extract(archive,temp)
   shutil.copytree(Path(temp)/'tools',runtime,dirs_exist_ok=True,
                   ignore=shutil.ignore_patterns('include','libs','site-packages','ensurepip'))
 else:
  extract(archive,runtime)


def dll_version(path):
 import pefile
 pe=pefile.PE(str(path))
 try:return (pe.VS_FIXEDFILEINFO[0].FileVersionMS,pe.VS_FIXEDFILEINFO[0].FileVersionLS)
 finally:pe.close()


def build_portable(bundle, out, version, manifest):
 # Use only the files in the original build manifest. The portable marker
 # and instructions belong to this ZIP alone, never the installer payload.
 output=out/f'TatamiReplay-{version}-Windows-x64-Portable.zip'
 files={name:digest for name,digest in manifest.items() if name!='INSTALL-WINDOWS.txt'}
 extras={'portable.flag':b'Tatami Replay portable\r\n',
         'PORTABLE.txt':(HERE/'PORTABLE.txt').read_bytes()}
 with ZipFile(output,'w',compression=ZIP_DEFLATED,compresslevel=6) as archive:
  for name in files:
   archive.write(bundle/name,'TatamiReplay/'+name)
  for name,data in extras.items():
   archive.writestr('TatamiReplay/'+name,data)
   files[name]=hashlib.sha256(data).hexdigest()
  archive.writestr('TatamiReplay/FILES.sha256.json',json.dumps(files,indent=2))
 output.with_suffix('.zip.sha256').write_text(sha(output)+'  '+output.name+'\n')
 print(f'Created {output} ({output.stat().st_size:,} bytes)',flush=True)


def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--work',type=Path,default=PROJECT/'build/windows')
 p.add_argument('--output',type=Path,default=PROJECT/'dist')
 p.add_argument('--format',choices=('installer','portable','both'),default='installer',
                help='Build setup, a self-contained portable ZIP, or both from the same runtime')
 p.add_argument('--makensis',default='makensis')
 p.add_argument('--python-source',choices=PYTHON_SOURCES,default='python.org',
                help='Official CPython x64 distribution to download or reuse')
 p.add_argument('--compiler-temp-shim',type=Path)
 p.add_argument('--reuse-bundle',type=Path,help='Reuse only hash-verified Windows runtime files from a previous extracted installer')
 args=p.parse_args();work=args.work.resolve();out=args.output.resolve()
 python_url,python_sha=PYTHON_SOURCES[args.python_source]
 work.mkdir(parents=True,exist_ok=True);out.mkdir(parents=True,exist_ok=True)
 downloads=work/'downloads';wheels=work/'wheels'
 downloads.mkdir(exist_ok=True);wheels.mkdir(exist_ok=True)
 version=tomllib.loads((PROJECT/'pyproject.toml').read_text())['project']['version']
 bundle=work/('bundle-'+uuid.uuid4().hex[:12]);bundle.mkdir()
 (work/'current-bundle.txt').write_text(str(bundle))
 payload=bundle/f'payload-{version}';runtime=payload/'runtime';site=runtime/'Lib/site-packages'
 site.mkdir(parents=True)
 if args.reuse_bundle:
  old=args.reuse_bundle.resolve()
  prior=json.loads((old/'BUILD-INPUTS.json').read_text())
  if prior.get('python')!=PYTHON_VERSION or prior.get('python_sha256')!=python_sha or prior.get('windows_wheels')!=WHEELS:
   raise ValueError('Previous bundle runtime provenance differs from pinned inputs')
  manifest=json.loads((old/'FILES.sha256.json').read_text())
  prefix=f"payload-{prior['app_version']}/runtime/"
  selected=[(name,expected) for name,expected in manifest.items() if name.startswith(prefix)]
  if not selected:raise ValueError('Previous bundle has no verified runtime')
  for name,expected in selected:
   source=(old/name).resolve();target=(runtime/name[len(prefix):]).resolve()
   if not source.is_relative_to(old) or not target.is_relative_to(runtime.resolve()):raise ValueError('Unsafe runtime path')
   if sha(source)!=expected:raise ValueError('Previous runtime checksum mismatch: '+name)
   target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
 else:
  archive=downloads/python_url.rsplit('/',1)[1]
  if not archive.exists():
   with urllib.request.urlopen(python_url,timeout=60) as r,archive.open('wb') as f:shutil.copyfileobj(r,f)
  if sha(archive)!=python_sha:raise ValueError('Python archive checksum mismatch')
  if any(not (wheels/name).exists() for name in WHEELS):
   subprocess.run([sys.executable,'-m','pip','download','--dest',str(wheels),'--platform','win_amd64',
     '--python-version','3.14','--implementation','cp','--abi','cp314','--only-binary=:all:',
     'av==17.1.0','PySide6-Essentials==6.12.0','shiboken6==6.12.0','opencv-python-headless==5.0.0.93',
     'cv2-enumerate-cameras==1.4.0','numpy==2.5.4'],check=True)
  for name,expected in WHEELS.items():
   if sha(wheels/name)!=expected:raise ValueError('Wheel checksum mismatch: '+name)
  extract_python(archive,runtime)
  for name in WHEELS:extract(wheels/name,site)
  candidates={}
  for directory in (runtime,site/'PySide6',site/'shiboken6'):
   for pattern in ('msvcp140*.dll','vcruntime140*.dll','concrt140.dll'):
    for path in directory.glob(pattern):candidates.setdefault(path.name,[]).append(path)
  for name,paths in candidates.items():
   best=max(paths,key=dll_version)
   if best.resolve()!=(runtime/name).resolve():shutil.copy2(best,runtime/name)
 stdlib='Lib\nDLLs' if args.python_source=='nuget' else 'python314.zip'
 (runtime/'python314._pth').write_text(stdlib+'\n.\nLib\\site-packages\n..\\app\nimport site\n')
 shutil.copytree(PROJECT/'judo_replay',payload/'app/judo_replay',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
 for name in ('launch.pyw','diagnostics.py'):shutil.copy2(HERE/name,payload/name)
 for name,target in [('LICENSE','LICENSE.txt'),('README.md','README.md'),('VERIFICATION.md','VERIFICATION.md')]:
  shutil.copy2(PROJECT/name,bundle/target)
 for name in ('INSTALL-WINDOWS.txt','THIRD-PARTY.txt'):shutil.copy2(HERE/name,bundle/name)
 cmd=f'''@echo off
setlocal
set "DIAG=%LOCALAPPDATA%\\TatamiReplay\\diagnostics.json"
if exist "%~dp0portable.flag" set "DIAG=%~dp0Data\\diagnostics.json"
"%~dp0payload-{version}\\runtime\\python.exe" -B "%~dp0payload-{version}\\diagnostics.py" --output "%DIAG%"
set "RESULT=%ERRORLEVEL%"
echo Diagnostic report: "%DIAG%"
pause
exit /b %RESULT%
'''
 (bundle/'Run diagnostics.cmd').write_text(cmd,newline='\r\n')
 env=os.environ.copy()
 if args.compiler_temp_shim:
  temp=work/'compiler-temp';temp.mkdir(exist_ok=True)
  env['LD_PRELOAD']=str(args.compiler_temp_shim.resolve());env['TATAMI_COMPILER_TMPDIR']=str(temp)
 flag='/D' if os.name=='nt' else '-D'
 icon=f'{flag}ICON_FILE={payload/"app/judo_replay/tatami-replay.ico"}'
 (bundle/'BUILD-INPUTS.json').write_text(json.dumps({'app_version':version,'python':PYTHON_VERSION,
  'python_url':python_url,'python_sha256':python_sha,'windows_wheels':WHEELS,
  'compiler':subprocess.check_output([args.makensis,'-VERSION'],env=env,text=True).strip()},indent=2))
 subprocess.run([args.makensis,'-V2',icon,f'{flag}VERSION={version}',f'{flag}OUTPUT={bundle/"TatamiReplay.exe"}',str(HERE/'launcher.nsi')],env=env,check=True)
 paths=sorted(path for path in bundle.rglob('*') if path.is_file())
 manifest={path.relative_to(bundle).as_posix():sha(path) for path in paths}
 (bundle/'FILES.sha256.json').write_text(json.dumps(manifest,indent=2))
 paths.append(bundle/'FILES.sha256.json')
 if args.format in ('portable','both'):
  build_portable(bundle,out,version,manifest)
 if args.format=='portable':
  return
 # Compile literal file entries instead of scanning directories during NSIS
 # compilation. Transient mmap backing files must never enter the setup payload.
 install=[];uninstall=[];previous=None
 def relative(path):return path.relative_to(bundle).as_posix().replace('/','\\').replace('$','$$')
 for path in paths:
  parent=relative(path.parent) if path.parent!=bundle else ''
  if parent!=previous:install.append(f'SetOutPath "$INSTDIR\\{parent}"');previous=parent
  escaped=str(path).replace('$','$$')
  install.append(f'File "{escaped}"')
  uninstall.append(f'Delete "$INSTDIR\\{relative(path)}"')
 for directory in sorted((path for path in bundle.rglob('*') if path.is_dir()),key=lambda path:len(path.parts),reverse=True):
  uninstall.append(f'RMDir "$INSTDIR\\{relative(directory)}"')
 install_file=work/'install-files.nsh';uninstall_file=work/'uninstall-files.nsh'
 install_file.write_text('\n'.join(install)+'\n');uninstall_file.write_text('\n'.join(uninstall)+'\n')
 setup=out/f'TatamiReplay-{version}-Windows-x64-Setup.exe'
 subprocess.run([args.makensis,'-V2',icon,f'{flag}VERSION={version}',f'{flag}BUNDLE={bundle}',
  f'{flag}INSTALL_FILES={install_file}',f'{flag}UNINSTALL_FILES={uninstall_file}',f'{flag}OUTPUT={setup}',str(HERE/'setup.nsi')],env=env,check=True)
 setup.with_suffix('.exe.sha256').write_text(sha(setup)+'  '+setup.name+'\n')
 print(f'Created {setup} ({setup.stat().st_size:,} bytes)',flush=True)


if __name__=='__main__':main()
