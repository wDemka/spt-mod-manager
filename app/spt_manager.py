import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = 'SPT Mod Manager'
TARGET = '5.0.1'
BASE_PORT = 8734
INSTALLABLE = ('BepInEx', 'SPT_Runtime', 'SPT_Data', 'dotnet', 'user')
KEEP = {'BepInEx', r'BepInEx\plugins', r'BepInEx\core', 'SPT_Runtime', r'SPT_Runtime\user',
        r'SPT_Runtime\user\mods', 'SPT_Data', 'dotnet'}
CURL = shutil.which('curl') or shutil.which('curl.exe')
LOCK = threading.RLock()
JOB = {'state': 'idle', 'kind': '', 'total': 0, 'done': 0, 'current': '', 'items': [], 'log': []}


def log(msg):
    line = time.strftime('%H:%M:%S ') + msg
    with LOCK:
        JOB['log'] = (JOB['log'] + [line])[-400:]
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(os.path.join(HOME, 'app.log'), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass


def fatal(text):
    """Окно приложения скрыто, поэтому без этого сбой запуска незаметен."""
    log('СБОЙ: ' + text.replace('\n', ' | ')[:900])
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text[:1800], APP, 0x10)
    except Exception:
        pass


def bundle(*p):
    base = sys._MEIPASS if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, *p)


def app_home():
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    d = os.path.join(base, 'spt-manager')
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, '.w')
        open(probe, 'w').write('x')
        os.remove(probe)
    except OSError:
        d = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')), 'SPTModManager')
        os.makedirs(d, exist_ok=True)
    for sub in ('cache', 'overrides'):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    p = os.path.join(d, 'app.log')
    try:
        if os.path.getsize(p) > 400_000:
            with open(p, 'rb') as f:
                f.seek(-200_000, os.SEEK_END)
                tail = f.read()
            with open(p, 'wb') as f:
                f.write(tail)
    except OSError:
        pass
    return d


HOME = app_home()
CFG = os.path.join(HOME, 'config.json')
MAN = os.path.join(HOME, 'manifest.json')
try:
    CATALOG = json.load(open(bundle('web', 'catalog.json'), encoding='utf-8'))
except Exception:
    fatal('Повреждён сам файл .exe — каталог модов внутри не читается.\n'
          'Скачай SPT-Mod-Manager.zip заново и распакуй перед запуском.')
    raise


def load(path, default):
    try:
        return json.load(open(path, encoding='utf-8'))
    except Exception:
        return default


def save(path, data):
    tmp = path + '.tmp'
    json.dump(data, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def detect(game):
    out = {'path': game, 'ok': False, 'version': None, 'reason': '', 'layout': None}
    if not game or not os.path.isdir(game):
        out['reason'] = 'Папка не найдена'
        return out
    runtime = os.path.join(game, 'SPT_Runtime')
    if not os.path.isdir(os.path.join(game, 'BepInEx')):
        out['reason'] = 'Здесь нет BepInEx — это не папка SPT'
        return out
    if not os.path.isdir(runtime):
        out['reason'] = 'Нет SPT_Runtime — это сборка старого типа (до 5.0), моды отсюда не подойдут'
        return out
    deps = os.path.join(runtime, 'SPT.Server.deps.json')
    if os.path.isfile(deps):
        m = re.search(r'"SPT\.Server/(\d+\.\d+\.\d+)', open(deps, encoding='utf-8', errors='ignore').read())
        out['version'] = m.group(1) if m else None
    if out['version'] is None:
        out['reason'] = 'Не удалось определить версию SPT'
        return out
    if not out['version'].startswith('5.0'):
        out['reason'] = f'Нужен SPT 5.0.x, а стоит {out["version"]}'
        return out
    out['ok'] = True
    out['layout'] = 'IL2CPP (5.0.x)'
    return out


def download(url, dest):
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        return
    tmp = dest + '.part'
    for attempt in range(4):
        try:
            if CURL:
                r = subprocess.run([CURL, '-sS', '-L', '--fail', '--compressed', '--retry', '2',
                                    '--max-time', '600', '-A', f'{APP}/1.0', '-o', tmp, url],
                                   capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError(f'curl: {r.stderr[:100]}')
            else:
                import urllib.request
                req = urllib.request.Request(url, headers={'User-Agent': f'{APP}/1.0'})
                with urllib.request.urlopen(req, timeout=600) as f:
                    open(tmp, 'wb').write(f.read())
            if os.path.getsize(tmp) < 100:
                raise RuntimeError('файл слишком маленький — похоже, сайт отдал ошибку')
            os.replace(tmp, dest)
            return
        except Exception as ex:
            if os.path.exists(tmp):
                os.remove(tmp)
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def extract(arch, out):
    head = open(arch, 'rb').read(4)
    os.makedirs(out, exist_ok=True)
    if head[:2] == b'PK':
        with zipfile.ZipFile(arch) as z:
            for n in z.namelist():
                dst = os.path.realpath(os.path.join(out, n))
                if not dst.startswith(os.path.realpath(out) + os.sep) and dst != os.path.realpath(out):
                    raise RuntimeError(f'подозрный путь в архиве: {n}')
                z.extract(n, out)
    elif head[:2] == b'7z':
        import py7zr
        with py7zr.SevenZipFile(arch) as z:
            z.extractall(out)
    else:
        raise RuntimeError('неизвестный формат архива')


def flatten(out):
    tops = os.listdir(out)
    if len(tops) == 1:
        inner = os.path.join(out, tops[0])
        if os.path.isdir(inner) and any(x in INSTALLABLE for x in os.listdir(inner)):
            for x in os.listdir(inner):
                shutil.move(os.path.join(inner, x), os.path.join(out, x))
            os.rmdir(inner)
            tops = os.listdir(out)
    return tops


def copy_mod(mod, src, game, entry):
    moved, tools = [], []
    for dirpath, dirnames, filenames in os.walk(src):
        rel_dir = os.path.relpath(dirpath, src).replace('\\', '/')
        for f in filenames:
            rel = (rel_dir + '/' + f) if rel_dir != '.' else f
            if rel.startswith('user/'):
                rel = 'SPT_Runtime/' + rel
            top = rel.split('/')[0]
            if top not in INSTALLABLE:
                dst = os.path.join(game, 'ModTools', mod['slug'])
                os.makedirs(dst, exist_ok=True)
                shutil.copy2(os.path.join(dirpath, f), os.path.join(dst, f))
                tools.append(f)
                continue
            full = os.path.join(game, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            if os.path.isfile(full):
                bak = os.path.join(HOME, 'overrides', mod['slug'], rel)
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                if not os.path.isfile(bak):
                    shutil.copy2(full, bak)
                entry.setdefault('overridden', []).append(rel)
            shutil.copy2(os.path.join(dirpath, f), full)
            moved.append(rel)
    return moved, tools


def install_mod(mod, game):
    ext = 'zip' if mod.get('kind') != '7z' else '7z'
    arch = os.path.join(HOME, 'cache', f"{mod['id']}-{mod['slug']}-{mod['version']}.{ext}")
    log(f"{mod['name']}: скачиваю…")
    download(mod['link'], arch)
    work = arch + '.x'
    if os.path.isdir(work):
        shutil.rmtree(work, ignore_errors=True)
    extract(arch, work)
    tops = flatten(work)
    if not any(t in INSTALLABLE for t in tops):
        raise RuntimeError('в архиве нет файлов для установки')
    entry = {'slug': mod['slug'], 'name': mod['name'], 'version': mod['version'],
             'installed_at': time.strftime('%Y-%m-%d %H:%M')}
    files, tools = copy_mod(mod, work, game, entry)
    entry['files'] = files
    shutil.rmtree(work, ignore_errors=True)
    if tools:
        entry['tools'] = sorted(set(tools))
    return entry


def apply_preset(game, entry):
    base = 'SPT_Runtime/user/mods/[SVM] Server Value Modifier'
    src = bundle('web', 'svm-preset.json')
    if not os.path.isfile(src):
        return 'Файл web/svm-preset.json не найден — пресет пропущен'
    svm = os.path.join(game, base.replace('/', os.sep))
    if not os.path.isdir(svm):
        return 'SVM не установлен — пресет пропущен'
    for sub, data in (('Presets/fivepointzero.json', None),
                      ('Loader/loader.json', {'CurrentlySelectedPreset': 'fivepointzero'})):
        rel = base + '/' + sub
        full = os.path.join(game, rel.replace('/', os.sep))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        if data is None:
            shutil.copy2(bundle('web', 'svm-preset.json'), full)
        else:
            save(full, data)
        if rel not in entry.setdefault('files', []):
            entry['files'].append(rel)
    return 'Пресет fivepointzero применён'


def claim(kind, items):
    with LOCK:
        if JOB['state'] == 'running':
            return False
        JOB.update(state='running', kind=kind, total=len(items), done=0, current='',
                   last='', items=items)
        return True


def run_install(todo, game, preset):
    manifest = {m['slug']: m for m in load(MAN, [])}
    ok = fail = 0
    preset_msg = ''
    for i, mod in enumerate(todo):
        with LOCK:
            JOB['current'] = mod['name']
            JOB['items'][i].update(status='work', msg='')
        try:
            if mod['slug'] in manifest:
                log(f"{mod['name']}: уже стоит, пропускаю")
                with LOCK:
                    JOB['items'][i].update(status='skip', msg='уже установлен')
                continue
            manifest[mod['slug']] = install_mod(mod, game)
            if preset and mod['slug'] == 'server-value-modifier-svm':
                preset_msg = '. ' + apply_preset(game, manifest[mod['slug']])
            save(MAN, list(manifest.values()))
            ok += 1
            with LOCK:
                JOB['items'][i].update(status='ok', msg=f"{len(manifest[mod['slug']]['files'])} файлов")
        except Exception as ex:
            fail += 1
            log(f"{mod['name']}: ОШИБКА {ex}")
            with LOCK:
                JOB['items'][i].update(status='err', msg=str(ex)[:90])
        with LOCK:
            JOB['done'] = i + 1
    msg = f'Готово: {ok} установлено, {fail} с ошибкой'
    if preset:
        if preset_msg:
            msg += preset_msg
        else:
            svm = manifest.get('server-value-modifier-svm')
            msg += '. ' + (apply_preset(game, svm) if svm else 'SVM не устанавливался — пресет пропущен')
            save(MAN, list(manifest.values()))
    log(msg)
    with LOCK:
        JOB.update(state='done' if not fail else 'error', current='', last=msg)


def run_uninstall(targets, game):
    manifest = load(MAN, [])
    for i, m in enumerate(targets):
        with LOCK:
            JOB['current'] = m['name']
        removed = 0
        for rel in m.get('files', []):
            p = os.path.join(game, rel)
            if os.path.isfile(p):
                try:
                    os.remove(p)
                    removed += 1
                except OSError as ex:
                    log(f"{m['name']}: не могу удалить {rel} ({ex})")
        for rel in m.get('overridden', []):
            bak = os.path.join(HOME, 'overrides', m['slug'], rel)
            if os.path.isfile(bak):
                shutil.copy2(bak, os.path.join(game, rel))
        if m.get('tools'):
            shutil.rmtree(os.path.join(game, 'ModTools', m['slug']), ignore_errors=True)
        for d in sorted({os.path.dirname(f).replace('/', os.sep) for f in m.get('files', [])}
                        | {'ModTools'}, key=lambda x: -x.count(os.sep)):
            full = os.path.join(game, d)
            while full and full.rstrip(os.sep) != game.rstrip(os.sep) and os.path.isdir(full):
                try:
                    if os.path.relpath(full, game) in KEEP or os.listdir(full):
                        break
                    os.rmdir(full)
                    full = os.path.dirname(full)
                except OSError:
                    break
        with LOCK:
            JOB['items'][i].update(status='ok', msg=f'-{removed} файлов')
            JOB['done'] = i + 1
        log(f"{m['name']}: удалено {removed} файлов")
    save(MAN, [m for m in manifest if m['slug'] not in {t['slug'] for t in targets}])
    log('Удаление завершено')
    with LOCK:
        JOB.update(state='done', current='', last='Удаление завершено')


def start_job(fn, *a):
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    return t


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass

    def do_GET(self):
        p = self.path.split('?')[0]
        if p in ('/', '/index.html'):
            self._send(200, open(bundle('web', 'index.html'), 'rb').read(), 'text/html; charset=utf-8')
        elif p == '/api/state':
            cfg = load(CFG, {})
            game = cfg.get('game', '')
            with LOCK:
                job = json.loads(json.dumps(JOB, ensure_ascii=False))
            inst = load(MAN, [])
            self._send(200, {'catalog': CATALOG, 'config': cfg, 'game': detect(game),
                             'installed': {m['slug']: m['version'] for m in inst},
                             'manifest': inst, 'job': job, 'curl': bool(CURL)})
        elif p.startswith('/api/log'):
            with LOCK:
                self._send(200, '\n'.join(JOB['log']), 'text/plain; charset=utf-8')
        else:
            self._send(404, {'error': 'no'})

    def _body(self):
        n = int(self.headers.get('Content-Length', 0) or 0)
        return json.loads(self.rfile.read(n) or b'{}')

    def do_POST(self):
        p = self.path.split('?')[0]
        b = self._body()
        if p == '/api/game':
            d = detect(b.get('path', '').strip().strip('"'))
            if d['ok']:
                cfg = load(CFG, {})
                cfg['game'] = d['path']
                save(CFG, cfg)
            self._send(200, d)
        elif p == '/api/install':
            game = load(CFG, {}).get('game', '')
            if not detect(game)['ok']:
                return self._send(400, {'error': 'сначала укажи корректную папку SPT'})
            by_slug = {m['slug']: m for m in CATALOG['mods']}
            todo = [by_slug[s] for s in b.get('slugs', []) if s in by_slug and by_slug[s]['available']]
            if not todo:
                return self._send(400, {'error': 'ничего не выбрано'})
            if not claim('install', [{'slug': m['slug'], 'name': m['name'],
                                      'status': 'wait', 'msg': ''} for m in todo]):
                return self._send(409, {'error': 'уже выполняется'})
            start_job(run_install, todo, game, bool(b.get('preset')))
            self._send(200, {'started': len(todo)})
        elif p == '/api/uninstall':
            game = load(CFG, {}).get('game', '')
            if not detect(game)['ok']:
                return self._send(400, {'error': 'сначала укажи корректную папку SPT'})
            targets = [m for m in load(MAN, []) if not b.get('slugs') or m['slug'] in b['slugs']]
            if not targets:
                return self._send(400, {'error': 'в манифесте пусто'})
            if not claim('uninstall', [{'slug': m['slug'], 'name': m['name'],
                                        'status': 'wait', 'msg': ''} for m in targets]):
                return self._send(409, {'error': 'уже выполняется'})
            start_job(run_uninstall, targets, game)
            self._send(200, {'started': len(targets)})
        elif p == '/api/open':
            game = load(CFG, {}).get('game', '')
            sub = {'game': '', 'client': 'BepInEx/plugins', 'server': 'SPT_Runtime/user/mods',
                   'tools': 'ModTools'}.get(b.get('what', ''), None)
            full = os.path.join(game, sub.replace('/', os.sep)) if sub is not None and game else ''
            if not os.path.isdir(full):
                self._send(400, {'error': 'папка не найдена'})
            else:
                subprocess.Popen(['explorer', full])
                self._send(200, {'opened': full})
        elif p == '/api/quit':
            self._send(200, {'bye': True})
            threading.Timer(0.5, lambda: os._exit(0)).start()
        else:
            self._send(404, {'error': 'no'})


def free_port():
    """Предпочитаю постоянный порт — его можно пересохранить, если браузер не открылся."""
    for p in [BASE_PORT + i for i in range(8)] + [0]:
        s = socket.socket()
        try:
            s.bind(('127.0.0.1', p))
            port = s.getsockname()[1]
        except OSError:
            s.close()
            continue
        s.close()
        return port
    return 0


def port_alive(p):
    try:
        with socket.create_connection(('127.0.0.1', p), 1.5) as s:
            s.sendall(b'GET /api/state HTTP/1.0\r\n\r\n')
            head = s.recv(64)
            return head[9:12] == b'200'
    except OSError:
        return False


def open_page(url):
    if '--no-browser' in sys.argv:
        return
    try:
        if webbrowser.open(url):
            return
    except Exception:
        pass
    try:
        os.startfile(url)
        return
    except OSError:
        pass
    fatal('Браузер не открылся. Скопируй адрес в строку адреса:\n\n' + url)


def guess_game():
    dirs = ([load(CFG, {}).get('game', '')]
            + [f'{x}:\\{n}' for x in 'CDEFGH' for n in ('SPT', 'Games\\SPT', 'SPT\\spt')])
    for d in dirs:
        if d and detect(d)['ok']:
            return d
    cands = [os.path.join(os.environ.get('LOCALAPPDATA', ''), 'SPT', 'Launcher', 'LauncherSettings.json')]
    cands += [f'{x}:\\SPT\\SPT_Runtime\\user\\Launcher\\LauncherSettings.json' for x in 'CDEFGH']
    for cand in cands:
        if os.path.isfile(cand):
            try:
                g = json.load(open(cand, encoding='utf-8')).get('GamePath', '')
                if g and detect(g)['ok']:
                    return g
            except Exception:
                pass
    return ''


def main():
    port = 0
    for a in sys.argv[1:]:
        if a.startswith('--port='):
            port = int(a.split('=', 1)[1])
    if not port:
        try:
            prev = int(open(os.path.join(HOME, 'port.txt'), encoding='ascii').read())
        except (OSError, ValueError):
            prev = 0
        if prev and port_alive(prev):
            log(f'Одно окно уже открыто на порту {prev}')
            open_page(f'http://127.0.0.1:{prev}/')
            return
        port = free_port()
    cfg = load(CFG, {})
    if not detect(cfg.get('game', ''))['ok']:
        g = guess_game()
        if g:
            cfg['game'] = g
            save(CFG, cfg)
            log(f'Папка SPT определена: {g}')
    srv = ThreadingHTTPServer(('127.0.0.1', port), H)
    with open(os.path.join(HOME, 'port.txt'), 'w', encoding='ascii') as f:
        f.write(str(port))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{port}/'
    log(f'{APP} запущен: {url}')
    for _ in range(20):
        if port_alive(port):
            break
        time.sleep(0.1)
    open_page(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    try:
        main()
    except Exception:
        fatal(traceback.format_exc())
        raise SystemExit(1)
