# -*- coding: utf-8 -*-
"""Sincronia La lista con el USB del router (ping-pong PC <-> servidor).

Regla simple:
- marker (.lastsync junto a la BD) = sha256 de la ultima copia sincronizada.
- Al ABRIR: si el USB cambio (sha != marker) y lo local esta igual al marker -> PULL.
  Si ambos cambiaron -> no pisa nada: guarda copia con fecha en el USB y usa la local (avisa).
- Al CERRAR y despues de cada escritura por la API: PUSH (checkpoint WAL -> copiar .db -> marker).
Si el USB no esta disponible: silencio graceful, siguiente cierre reintenta."""
import hashlib
import os
import shutil
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get('LA_LISTA_DB', os.path.join(HERE, 'la-lista.db'))
LOCK = os.path.join(HERE, 'la-lista.sync.lock')


@contextmanager
def sync_lock(timeout=90):
    """Un solo sync a la vez: lockfile O_EXCL con robo si es viejo (>120s)."""
    t0 = time.time()
    fd = None
    while True:
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(LOCK) > 120:
                    os.remove(LOCK)
                    continue
            except OSError:
                pass
            if time.time() - t0 > timeout:
                raise TimeoutError('otro sync sigue activo')
            time.sleep(0.4)
    try:
        yield
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.remove(LOCK)
        except OSError:
            pass

MARKER = DB + '.lastsync'
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'la-lista.basedb')
STATUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'la-lista.sync-status.json')


def write_status(state, detail=''):
    import json
    try:
        with open(STATUS, 'w') as f:
            json.dump({'state': state, 'detail': detail,
                       'when': datetime.now().isoformat(timespec='seconds')}, f)
    except OSError:
        pass


def usb_path():
    root = os.environ.get('LA_LISTA_USB', r'\\192.168.1.1\G\La Lista')
    return os.path.join(root, 'la-lista.db')


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def checkpoint():
    con = sqlite3.connect(DB, timeout=30)
    con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    con.close()


def read_marker():
    try:
        return open(MARKER).read().strip()
    except OSError:
        return None


def write_marker(s):
    with open(MARKER, 'w') as f:
        f.write(s)


def save_base(src_bytes_path):
    shutil.copy2(src_bytes_path, BASE)


def merge_remote(up):
    """Merge a 3 bandas antes de subir: base=BASE, local=DB, remota=up. Gana el que cambio
    respecto a la base en cada fila; filas nuevas del remoto se traen. Sin base: no se toca.
    SIEMPRE cierra handles (fuga anterior dejo el USB bloqueado -> Acceso denegado)."""
    if not os.path.exists(BASE):
        return False
    con = rem = base = None
    try:
        con = sqlite3.connect(DB, timeout=30)
        rem = sqlite3.connect(f'file:{up}?mode=ro&immutable=1', uri=True)
        base = sqlite3.connect(f'file:{BASE}?mode=ro&immutable=1', uri=True)
        fields = 'prioridad, notas, anio, autor, estado, fecha_consumido, fecha_anadido, lista, valoracion, resena, album, disponible, director'
        icols = ['id'] + fields.split(', ')
        # copias antiguas sin 'director': omitirla sin romper el merge
        try:
            con.execute('SELECT director FROM items LIMIT 1')
        except sqlite3.Error:
            fields = fields.replace(', director', '')
            icols = ['id'] + fields.split(', ')
        try:
            rem.execute('SELECT ' + fields + ' FROM items LIMIT 1')
        except sqlite3.Error:
            return False   # remoto demasiado viejo: no integrar (push aborta, USB manda)
        sel = 'SELECT ' + ', '.join(icols) + ' FROM items'
        loc = {r[0]: r for r in con.execute(sel)}
        rm = {r[0]: r for r in rem.execute(sel)}
        bs = {r[0]: r for r in base.execute(sel)}
        changed = 0
        doomed = []
        for iid in set(rm) | set(loc):
            l, m, b = loc.get(iid), rm.get(iid), bs.get(iid)
            if m and not l:
                if b:
                    changed += 1  # borrada en local desde la base: respetar el borrado (no resucitar)
                    continue
                con.execute('INSERT OR IGNORE INTO items(' + ', '.join(icols) + ') VALUES(' + ','.join('?' * len(icols)) + ')', m)
                changed += 1
            elif m and l and b:
                if tuple(l) == tuple(b) and tuple(m) != tuple(b):
                    con.execute('UPDATE items SET ' + ', '.join(f'{c}=?' for c in icols[1:]) + ' WHERE id=?', list(m[1:]) + [iid])
                    changed += 1
            elif l and not m and b:
                # borrada en el remoto (USB manda) desde la base: eliminar tambien aqui (06-12, simetrico al anti-resurreccion)
                doomed.append(iid)
                changed += 1
        if doomed:
            for t, col in (('item_titles', 'item_id'), ('plataformas', 'item_id'), ('generos', 'item_id'),
                           ('posters', 'item_id'), ('notifications', 'item_id'), ('snapshot_local', 'item_id')):
                try:
                    con.executemany(f'DELETE FROM {t} WHERE {col}=?', [(i,) for i in doomed])
                except sqlite3.Error:
                    pass
            try:
                con.executemany('DELETE FROM relations WHERE from_id=? OR to_id=?', [(i, i) for i in doomed])
            except sqlite3.Error:
                pass
            con.executemany('DELETE FROM items WHERE id=?', [(i,) for i in doomed])
        # titulos: solo para items vivos en local (no resucitar huespedes de borrados)
        live = {r[0] for r in con.execute('SELECT id FROM items')}
        for t in rem.execute('SELECT item_id, categoria, titulo FROM item_titles'):
            if t[0] not in live:
                continue
            try:
                con.execute('INSERT OR IGNORE INTO item_titles(item_id,categoria,titulo) VALUES(?,?,?)', t)
            except sqlite3.Error:
                pass
        # relaciones y plataformas (solo de items vivos: no crear huespedes de borrados)
        try:
            for r in rem.execute('SELECT id, from_id, to_id, tipo, nota FROM relations'):
                if r[1] in live and r[2] in live:
                    con.execute('INSERT OR IGNORE INTO relations(id,from_id,to_id,tipo,nota) VALUES(?,?,?,?,?)', r)
        except sqlite3.Error:
            pass
        try:
            pcols = [c[1] for c in con.execute('PRAGMA table_info(plataformas)')]
            pcol = ', principal' if 'principal' in pcols else ''
            pdef = '1' if 'principal' in pcols else '0'
            for r in rem.execute('SELECT item_id, plataforma, origen' + pcol + ' FROM plataformas'):
                if r[0] in live:
                    pr = r[3] if 'principal' in pcols else 0
                    # OR REPLACE: la marca principal del arbigo gana (si no, un movil viejo la pierde)
                    con.execute('INSERT OR REPLACE INTO plataformas(item_id,plataforma,origen' + pcol + ') VALUES(?,?,?' + (',?' if pcol else ',' + pdef) + ')',
                                (r[0], r[1], r[2], pr) if pcol else (r[0], r[1], r[2]))
        except sqlite3.Error:
            pass
        # posters (solo los que faltan)
        try:
            have = {r[0] for r in con.execute('SELECT item_id FROM posters')}
            for iid, jpg in rem.execute('SELECT item_id, jpg FROM posters'):
                if iid not in have and iid in live:
                    con.execute('INSERT OR IGNORE INTO posters(item_id,jpg) VALUES(?,?)', (iid, jpg))
        except sqlite3.Error:
            pass
        # generos
        try:
            for r in rem.execute('SELECT item_id, genero, origen FROM generos'):
                if r[0] in live:
                    con.execute('INSERT OR IGNORE INTO generos(item_id,genero,origen) VALUES(?,?,?)', r)
        except sqlite3.Error:
            pass
        # listas de usuario (17-12): viajan como cualquier dato. respetan el borrado: si la
        # base la tenia y aqui ya no (borrada en local), no se resucita desde el remoto.
        try:
            con.execute('CREATE TABLE IF NOT EXISTS listas('
                        'nombre TEXT PRIMARY KEY COLLATE NOCASE, '
                        "creada TEXT NOT NULL DEFAULT (datetime('now')))")
            try:
                bl = {str(r[0]).strip() for r in base.execute('SELECT nombre FROM listas') if r[0]}
            except sqlite3.Error:
                bl = set()
            cl = {str(r[0]).strip() for r in con.execute('SELECT nombre FROM listas') if r[0]}
            for r in rem.execute('SELECT nombre FROM listas'):
                n = str(r[0] or '').strip()
                if not n:
                    continue
                if n in cl:
                    continue
                if n in bl:
                    continue   # estaba en base y lo borramos localmente: respetar
                con.execute('INSERT OR IGNORE INTO listas(nombre) VALUES(?)', (n,))
        except sqlite3.Error:
            pass
        con.commit()
        return changed > 0
    finally:
        for c in (con, rem, base):
            try:
                if c:
                    c.close()
            except Exception:
                pass


def lan_ok(timeout=1.2):
    """En casa si el router SMB responde (LAN o tunel VPN)."""
    import socket
    for host, port in (('192.168.1.1', 445), ('10.8.0.1', 445)):
        s = socket.socket()
        s.settimeout(timeout)
        try:
            s.connect((host, port))
            return True
        except OSError:
            pass
        finally:
            s.close()
    return False


def ensure_share():
    """Si el share no esta accesible, intentar montarlo. Orden: sesion pelada (vault
    Windows) → credenciales de smb-cred.txt (mismo patron que la tarea de
    montaje; el vault caduca a veces y el router responde 'usuario/contrasena
    incorrectos'). Fuera de LAN y sin tunel: False (graceful, como antes)."""
    root = os.environ.get('LA_LISTA_USB', r'\\192.168.1.1\G\La Lista')
    parent = os.path.dirname(root)
    if os.path.isdir(parent):
        return True
    if not lan_ok():
        return False
    import subprocess
    try:
        subprocess.run(['net', 'use', r'\\192.168.1.1\G', ],
                       capture_output=True, timeout=25)
    except Exception:
        pass
    if os.path.isdir(parent):
        return True
    try:
        cred = open(r'smb-cred.txt').read().strip()
        if cred and ':' in cred:
            u, p = cred.split(':', 1)
            subprocess.run(['net', 'use', r'\\192.168.1.1\G', '/user:' + u, p],
                           capture_output=True, timeout=25)
    except OSError:
        pass
    return os.path.isdir(parent)


def push(log=print):
    try:
        with sync_lock():
            return _push(log)
    except TimeoutError as e:
        log(f'sync ocupado: {e}')
        return 'locked'


def _push(log):
    checkpoint()
    up = usb_path()
    ensure_share()
    try:
        if os.path.exists(up) and merge_remote(up):
            log('merge: cambios del USB integrados en la copia local')
            checkpoint()
    except (sqlite3.Error, OSError) as e:
        # integridad primero: sin merge verificado NO se pisa el USB (USB manda)
        log(f'merge FALLIDO -> push abortado para no pisar USB: {e}')
        write_status('merge_fail', str(e))
        return 'merge-fail'
    local = sha(DB)
    if read_marker() == local and os.path.exists(up) and sha(up) == local:
        write_status('ok')
        return 'same'
    try:
        os.makedirs(os.path.dirname(up), exist_ok=True)
        try:
            if os.path.exists(up + '.tmp'):
                os.remove(up + '.tmp')   # residual de un push muerto: limpiar antes
        except OSError:
            pass
        shutil.copy2(DB, up + '.tmp')
        os.replace(up + '.tmp', up)
        for suf in ('-wal', '-shm'):
            try:
                stray = up + suf
                if os.path.exists(stray):
                    os.remove(stray)
            except OSError:
                pass
        write_marker(local)
        save_base(DB)
        log('push -> USB ok')
        write_status('ok')
        return 'pushed'
    except OSError as e:
        log(f'USB no disponible (push pendiente): {e.strerror or e}')
        write_status('no_usb', str(e.strerror or e))
        return 'usb-fail'


def pull(log=print):
    try:
        with sync_lock():
            r = _pull(log)
    except OSError as e:
        log(f'USB no disponible (pull): {e.strerror or e}')
        write_status('no_usb', str(e.strerror or e))
        return 'usb-fail'
    except TimeoutError as e:
        log(f'sync ocupado: {e}')
        return 'locked'
    return r


def _pull(log=print):
    up = usb_path()
    ensure_share()
    if not os.path.exists(up):
        log('USB sin copia todavia: se subira la local al primer push')
        r = _push(log)   # ya dentro de sync_lock (pull): no re-adquirir
        if r != 'usb-fail':
            write_status('ok')
        return r
    if not os.path.exists(DB):
        shutil.copy2(up, DB)
        write_marker(sha(DB))
        log('PULL: primera copia local desde USB')
        return 'pulled-new'
    local, remote, marker = sha(DB), sha(up), read_marker()
    if remote == local:
        write_marker(local)
        save_base(up)
        write_status('ok')
        return 'same'
    if remote != marker and local != marker:
        # divergencia: gana SIEMPRE el USB (regla del usuario 18-11); la local se archiva con fecha en el USB
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        try:
            shutil.copy2(DB, os.path.join(os.path.dirname(up), f'la-lista-local-{stamp}.db'))
        except OSError:
            pass
        shutil.copy2(up, DB)
        write_marker(sha(DB))
        save_base(up)
        log(f'DIVERGENCIA: tomada la copia del USB; la local archivada como la-lista-local-{stamp}.db')
        write_status('ok')
        return 'pulled-div'
    if remote != marker:
        shutil.copy2(up, DB)
        write_marker(sha(DB))
        save_base(up)
        log('PULL: el USB estaba mas reciente, bajada copia')
        write_status('ok')
        return 'pulled'
    return _push(log)  # local mas reciente (ya dentro del lock de pull)


if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) > 1 else 'pull'
    print({'pull': pull, 'push': push}[action]())
