"""Сборка portable exe одним запуском: python app/build.py"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = 'SPT-Mod-Manager'


def require(module, pip_name):
    try:
        __import__(module)
    except ImportError:
        sys.exit(f'не хватает {module} ->  python -m pip install --user {pip_name}')


def main():
    require('PyInstaller', 'pyinstaller')
    require('py7zr', 'py7zr')
    if not os.path.isfile(os.path.join(HERE, 'web', 'catalog.json')):
        sys.exit('нет app/web/catalog.json — каталог должен лежать рядом с интерфейсом')
    if not os.path.isfile(os.path.join(HERE, 'web', 'svm-preset.json')):
        print('заметка: нет app/web/svm-preset.json — галка «Пресет SVM» будет пропускаться')

    icon = os.path.join(HERE, 'icon.ico')
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed',
           '--name', NAME, '--add-data', 'web' + os.pathsep + 'web']
    if os.path.isfile(icon):
        cmd += ['--icon', icon]
    cmd += ['spt_manager.py']
    print(' '.join(cmd))
    if subprocess.run(cmd, cwd=HERE).returncode != 0:
        sys.exit('PyInstaller завершился с ошибкой')

    exe = os.path.join(HERE, 'dist', NAME + '.exe')
    print(f'\nготово: {exe}  ({os.path.getsize(exe) / 1048576:.1f} МБ)')
    print('рядом с exe приложение создаст папку spt-manager: cache/, overrides/, manifest.json')


if __name__ == '__main__':
    main()
