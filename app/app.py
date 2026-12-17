# -*- coding: utf-8 -*-
"""La lista — API F1+F2 (lectura + escritura controlada).
Lanzar: la-lista-serve.ps1 [-Lan] | dev: python -m uvicorn app:app --app-dir . --host 127.0.0.1 --port 8802
Auth: token en LA_LISTA_TOKEN (cabecera X-LaLista-Token); vacio = sin auth (LAN)."""
import os
import re
import sqlite3
import subprocess
import sys
import time

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import json
import subprocess
import threading
import unicodedata
import io
import base64 as b64m
import urllib.request
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('LA_LISTA_ROOT', os.path.dirname(HERE))
SYNC = os.environ.get('LA_LISTA_SYNC', '')  # '1' => tras cada escritura, sync.py push (no bloqueante)
PULL = os.environ.get('LA_LISTA_PULL', '')  # '1' (solo servidor) => vigia del USB arbitro: pull SOLO cuando cambia (usuario 15-12: nada de pulls cada X s)
DB = os.environ.get('LA_LISTA_DB') or os.path.join(ROOT, 'la-lista.db')  # portable (repo): default junto al proyecto
STATUS = os.path.join(ROOT, 'la-lista.sync-status.json')
TOKEN = os.environ.get('LA_LISTA_TOKEN', '')

CATS = ['Videojuegos', 'Peliculas', 'Series', 'Anime', 'Manga',
        'Comics', 'Libros', 'Documentales', 'Cortometrajes', 'Otros']
PRIOS = ['Alta', 'Media / Alta', 'Media', 'Media / Baja', 'Baja', 'Curiosidad', 'Principal']
ESTADOS = ['Pendiente', 'En curso', 'Hecho']
# tags por defecto que muestra el alta segun categoria (etiqueta, clave)
ADD_TAGS = {
    'Videojuegos': [('Plataforma', 'plat')],
    'Peliculas': [('Genero', 'gen'), ('Disponible', 'disp')],
    'Series': [('Genero', 'gen'), ('Disponible', 'disp')],
    'Anime': [('Genero', 'gen'), ('Disponible', 'disp')],
    'Documentales': [('Genero', 'gen'), ('Disponible', 'disp')],
    'Cortometrajes': [('Genero', 'gen')],
    'Libros': [('Genero', 'gen')],
    'Comics': [('Genero', 'gen')],
    'Manga': [('Genero', 'gen')],
    'Otros': [],
}
PLAT_ALIASES = {'ps1': 'PSX', 'playstation': 'PSX', 'playstation 1': 'PSX',
                'genesis': 'MD', 'mega drive': 'MD', 'mega-drive': 'MD', 'megadrive': 'MD',
                'famicom': 'NES', 'super nintendo': 'SNES', 'super famicom': 'SNES',
                'nintendo 64': 'N64', 'game boy advance': 'GBA', 'game boy color': 'GBC',
                'game boy': 'GB', 'nintendo ds': 'NDS', 'ds': 'NDS',
                'playstation 2': 'PS2', 'playstation 3': 'PS3', 'playstation 4': 'PS4',
                'playstation 5': 'PS5', 'ps vita': 'PS Vita', 'playstation vita': 'PS Vita',
                'xbox series x': 'Xbox Series', 'xbox series s': 'Xbox Series',
                'xsx': 'Xbox Series', 'xss': 'Xbox Series', 'xbox one x': 'Xbox One',
                'windows': 'PC', 'scummvm': 'ScummVM', 'atari': 'Atari ST',
                'neo geo': 'Arcade', 'mame': 'Arcade'}

app = FastAPI(title='La lista API', version='0.2-f1f2')


@app.on_event('startup')
def ensure_alias_schema():
    """Tabla aliases idempotente: puede faltar si un pull del USB la perdio (moviles no la exportan)."""
    try:
        _ensure_database()
        con = get_db()
        con.execute('CREATE TABLE IF NOT EXISTS aliases('
                    'kind TEXT NOT NULL, nombre TEXT NOT NULL COLLATE NOCASE, canon TEXT NOT NULL, '
                    'PRIMARY KEY(kind, nombre))')
        for alias, canon in PLAT_ALIASES.items():
            con.execute('INSERT OR IGNORE INTO aliases(kind,nombre,canon) VALUES(?,?,?)',
                        ('plataforma', alias, canon))
        _ensure_listas(con)
        con.commit()
        con.close()
    except sqlite3.Error:
        pass
    if PULL == '1':
        threading.Thread(target=_usb_watch_loop, daemon=True).start()


def _usb_watch_loop():
    """Servidor: vigia del arbitro USB, por eventos — no por reloj.
    Cada 5 s lee de verdad el fichero del USB y lo compara por contenido
    (hash) con la firma servida: sin cambio -> nada (cero pulls, cero
    copias en reposo); con cambio -> UN pull. NO vale os.stat() contra
    el UNC: la tarea corre como SYSTEM y su sesion SMB devuelve la firma
    cacheada (probado 15-12: el stat no veia el push). Leer el contenido
    obliga a ir al router de verdad; coste en reposo: leer 3 MB/5 s.
    sync.py pull resuelve: USB nuevo -> copia; divergencia -> USB manda.
    Sin esto el servidor servia su foto local vieja (917) con el USB ya en 918."""
    s = os.path.join(ROOT, 'sync.py')
    if not os.path.exists(s):
        return
    usb_root = os.environ.get('LA_LISTA_USB', '\\\\192.168.1.1\\G\\La Lista')
    up = os.path.join(usb_root, 'la-lista.db')

    def sig():
        # firma por CONTENIDO (hash), no por stat: ver nota de cabecera (SYSTEM/SMB)
        h = __import__('hashlib').sha256()
        try:
            with open(up, 'rb') as f:
                for chunk in iter(lambda: f.read(1 << 20), b''):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    # estado servido al arrancar: NO se hace pull (run-server ya hizo pull inicial)
    last = sig()
    while True:
        time.sleep(5)
        cur = sig()
        if cur is None or cur == last:
            continue
        # el arbitro cambio: esperar a que termine la escritura en curso
        # (mismo tamano dos lecturas seguidas = fichero estable) y traerlo
        for _ in range(12):
            time.sleep(1)
            nxt = sig()
            if nxt == cur:
                break
            cur = nxt
        try:
            subprocess.run([sys.executable, s, 'pull'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=120, creationflags=0x08000000)
        except Exception:
            pass
        last = sig()


def get_db():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    # optimizacion 06-12 (efecto por conexion): WAL ya esta; NORMAL evita fsync por commit,
    # memoria para temp/ordenaciones y cache de 4MB
    try:
        con.execute('PRAGMA synchronous=NORMAL')
        con.execute('PRAGMA temp_store=MEMORY')
        con.execute('PRAGMA cache_size=-4000')
    except sqlite3.Error:
        pass
    return con


def _ensure_database():
    """17-12 (usuario): la base nace VACIA. Si no existe la DB y hay schema.sql junto al
    proyecto, la crea con el DDL (0 filas, solo la lista principal). Asi cualquiera que
    clone el repo arranca sin datos."""
    if os.path.exists(DB):
        return
    schema = None
    for cand in (os.path.join(ROOT, 'schema.sql'), os.path.join(HERE, 'schema.sql'),
                 os.path.join(HERE, '..', 'schema.sql')):
        if os.path.exists(cand):
            schema = cand
            break
    if not schema:
        return
    try:
        con = sqlite3.connect(DB)
        with open(schema, encoding='utf-8') as f:
            con.executescript(f.read())
        con.commit()
        _ensure_listas(con)
        con.commit()
        con.close()
    except sqlite3.Error:
        pass

def check_token(x_la_lista_token: str | None):
    if TOKEN and x_la_lista_token != TOKEN:
        raise HTTPException(401, 'token invalido')


_sync_timer = None
_sync_timer_lock = threading.Lock()


def touch_sync():
    """Push debounced: rafagas de escrituras -> un solo sync 3s despues de la ultima.
    Evita colision checkpoint-SMB-vs-escritura (causa de los 500 'database is locked')."""
    global _sync_timer
    if SYNC != '1':
        return

    def _do():
        s = os.path.join(ROOT, 'sync.py')
        if os.path.exists(s):
            try:
                subprocess.Popen([sys.executable, s, 'push'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=0x08000000)  # CREATE_NO_WINDOW
            except OSError:
                pass

    with _sync_timer_lock:
        if _sync_timer:
            _sync_timer.cancel()
        _sync_timer = threading.Timer(3.0, _do)
        _sync_timer.daemon = True
        _sync_timer.start()


def _ensure_listas(con):
    """Tabla listas(nombre) idempotente (17-12): lista de listas creadas por el usuario."""
    try:
        con.execute('CREATE TABLE IF NOT EXISTS listas('
                    'nombre TEXT PRIMARY KEY COLLATE NOCASE, '
                    "creada TEXT NOT NULL DEFAULT (datetime('now')))")
    except sqlite3.Error:
        pass
    try:
        con.execute("INSERT OR IGNORE INTO listas(nombre) VALUES(?)", (LISTA_PRINCIPAL,))
    except sqlite3.Error:
        pass


def listas_de(con):
    """Listas visibles: la principal + las de la tabla + las que tengan datos."""
    out = [LISTA_PRINCIPAL]
    try:
        for r in con.execute('SELECT nombre FROM listas ORDER BY nombre'):
            n = r['nombre'] if isinstance(r, sqlite3.Row) else r[0]
            if n and n not in out:
                out.append(n)
    except sqlite3.Error:
        pass
    try:
        for r in con.execute('SELECT DISTINCT lista FROM items'):
            n = r[0]
            if n and n not in out:
                out.append(n)
    except sqlite3.Error:
        pass
    return out


def lista_valida(con, lista):
    """Devuelve la lista pedida si existe (o la principal si viene vacia/desconocida)."""
    if not lista:
        return LISTA_PRINCIPAL
    try:
        for n in listas_de(con):
            if n.lower() == str(lista).strip().lower():
                return n
    except sqlite3.Error:
        pass
    return None


def today():
    con = get_db()
    d = con.execute("SELECT date('now','localtime') d").fetchone()['d']
    con.close()
    return d


LISTA_PRINCIPAL = 'La Lista'
# 17-12 (usuario): las listas las crea el usuario; solo la principal es fija. Este es el
# nombre historico que tenia la app de usuario; se conserva solo en los textos de ayuda.


class ItemNew(BaseModel):
    titulo: str
    categoria: str
    categorias: list[str] | None = None   # 16-12 (usuario): varias categorias por obra en el alta; `categoria` = principal
    prioridad: str | None = None
    notas: str | None = None
    anio: int | None = None
    autor: str | None = None
    album: str | None = None
    director: str | None = None
    lista: str | None = None
    plataformas: list[str] | None = None
    generos: list[str] | None = None
    disponible: str | None = None
    force: bool = False
    auto_poster: bool = False   # 16-12 (usuario): intentar portada automatica al alta (mejor candidato unico)


class ItemPatch(BaseModel):
    estado: str | None = None
    prioridad: str | None = None
    notas: str | None = None
    anio: int | None = None
    autor: str | None = None
    poster: str | None = None
    valoracion: int | None = None
    resena: str | None = None
    album: str | None = None
    disponible: str | None = None
    director: str | None = None
    lista: str | None = None
    titulo: str | None = None
    categoria: str | None = None
    plataformas: list[str] | None = None
    generos: list[str] | None = None
    force: bool = False


@app.get('/api/health')
def health():
    con = get_db()
    n = con.execute('SELECT COUNT(*) c FROM items').fetchone()['c']
    por = {r[0]: r[1] for r in con.execute('SELECT lista, COUNT(*) FROM items GROUP BY lista')}
    lst = listas_de(con)
    con.close()
    return {'ok': True, 'items': n, 'por_lista': por, 'listas': lst, 'db': DB, 'version': app.version}


@app.get('/api/facets')
def facets(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    plats = [r['plataforma'] for r in con.execute(
        'SELECT DISTINCT plataforma FROM plataformas ORDER BY plataforma')]
    gens = [r['genero'] for r in con.execute(
        'SELECT genero, COUNT(*) c FROM generos GROUP BY 1 ORDER BY c DESC, genero LIMIT 30')]
    gens_cat = {}
    for r in con.execute(
            'SELECT t.categoria cat, g.genero genero, COUNT(*) c FROM generos g '
            'JOIN item_titles t ON t.item_id = g.item_id GROUP BY 1, 2 ORDER BY 1, c DESC'):
        gens_cat.setdefault(r['cat'], []).append(r['genero'])
    disps = [r['disponible'] for r in con.execute(
        "SELECT disponible FROM items WHERE IFNULL(disponible,'')<>'' GROUP BY 1 ORDER BY COUNT(*) DESC, disponible LIMIT 15")]
    try:
        aliases = {r['nombre'].lower(): r['canon'] for r in con.execute(
            "SELECT nombre, canon FROM aliases WHERE kind='plataforma'")}
    except sqlite3.Error:
        aliases = dict(PLAT_ALIASES)
    con.close()
    lsts = listas_de(con)
    return {'categorias': CATS, 'prioridades': PRIOS, 'estados': ESTADOS, 'plataformas': plats,
            'generos': gens, 'generos_cat': gens_cat, 'disponibles': disps, 'aliases': aliases,
            'add_tags': ADD_TAGS, 'listas': lsts, 'lista_principal': LISTA_PRINCIPAL}


def norm_plat(con, val):
    """Canoniza el nombre de plataforma escrito por el user (alias de tabla, fallback statico)."""
    v = (val or '').strip()
    if not v:
        return None
    try:
        r = con.execute("SELECT canon FROM aliases WHERE kind='plataforma' AND LOWER(nombre)=LOWER(?)", (v,)).fetchone()
        if r:
            return r['canon']
    except sqlite3.Error:
        pass
    return PLAT_ALIASES.get(v.lower(), v)


def normTitulo(s):
    """Normaliza para comparar: minusculas, sin acentos, sin puntuacion, espacios colapsados,
    y sin tokens decorativos (saga/trilogia/pelicula... no cambian la obra)."""
    s = unicodedata.normalize('NFKD', s or '')
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = ''.join(c for c in s.lower().strip() if c.isalnum() or c == ' ')
    s = ' '.join(s.split())
    drop = {'saga', 'trilogia', 'coleccion', 'pelicula', 'peliculas'}
    toks = [t for t in s.split(' ') if t not in drop]
    return ' '.join(toks) if toks else s


def _is_seq(a, b):  # a (tokens) aparece como subsecuencia contigua en b
    return len(a) >= 2 and any(b[i:i + len(a)] == a for i in range(len(b) - len(a) + 1))


def similar_titles(con, titulo, lista, exclude_id=None):
    """Candidatos duplicados: mismo normalizado o mismas palabras en otro orden ('igual'),
    o Jaccard de palabras >=0.75 / ratio de caracteres >=0.9 ('parecido').
    Exenta si la unica diferencia son numeros/numerales romanos (XV vs XVI, 1940 vs 1993).
    Devuelve [(item_id, categoria, titulo, motivo)]."""
    import difflib
    n = normTitulo(titulo)
    if len(n) < 3:
        return []
    tlist = n.split(' ')
    toks = set(tlist)
    ns = ' '.join(sorted(toks))
    NUM = re.compile(r'^([0-9]+|[ivxlcdm]+|neo|nueva)$', re.I)
    out = []
    nlen = len(n)
    for r in con.execute(
            'SELECT t.item_id, t.categoria, t.titulo FROM item_titles t '
            'JOIN items i ON i.id = t.item_id WHERE i.lista = ?', (lista,)):
        if exclude_id and r['item_id'] == exclude_id:
            continue
        m = normTitulo(r['titulo'])
        if not m:
            continue
        mlist = m.split(' ')
        mtoks = set(mlist)
        ms = ' '.join(sorted(mtoks))
        if m == n or ms == ns:
            why = 'igual'
        else:
            diff = (toks ^ mtoks)
            if diff and all(NUM.match(x) for x in diff):
                continue                      # secuelas numeradas/prefijadas: no es duplicado
            jac = len(toks & mtoks) / max(1, len(toks | mtoks))
            if not (_is_seq(tlist, mlist) or _is_seq(mlist, tlist)):
                if jac < 0.75:
                    # ratio de caracteres <0.9 es imposible si las longitudes difieren >20%: skip barato
                    if abs(nlen - len(m)) > 0.25 * max(nlen, len(m)):
                        continue
                    if difflib.SequenceMatcher(None, n, m).ratio() < 0.9:
                        continue
            why = 'parecido'
        out.append((r['item_id'], r['categoria'], r['titulo'], why))
    out.sort(key=lambda x: (0 if x[3] == 'igual' else 1, x[0]))
    return out[:5]


def decorate_many(con, rows):
    """Decorado por lotes: 5 consultas batch en vez de 4 por item (era el N+1, 20ms/200).
    Mismo output que decorate."""
    if not rows:
        return []
    ds = [dict(r) for r in rows]
    ids = [d['id'] for d in ds]
    qm = ','.join('?' * len(ids))
    titulos, plats, gens = {}, {}, {}
    rels = {i: 0 for i in ids}
    posters = set()
    for r in con.execute(f'SELECT item_id, categoria, titulo FROM item_titles WHERE item_id IN ({qm}) ORDER BY item_id, categoria', ids):
        titulos.setdefault(r['item_id'], []).append({'categoria': r['categoria'], 'titulo': r['titulo']})
    for r in con.execute(f'SELECT item_id, plataforma, principal FROM plataformas WHERE item_id IN ({qm})', ids):
        plats.setdefault(r['item_id'], []).append((r['plataforma'], r['principal']))
    for r in con.execute(f'SELECT item_id, genero FROM generos WHERE item_id IN ({qm}) ORDER BY item_id, genero', ids):
        gens.setdefault(r['item_id'], []).append(r['genero'])
    try:
        for r in con.execute(f'SELECT from_id, to_id FROM relations '
                             f'WHERE from_id IN ({qm}) OR to_id IN ({qm})', ids + ids):
            # semantica vieja (COUNT por item): una fila cuenta 1 para from y 1 para to,
            # pero SOLO 1 para el item si es auto-relacion (from==to)
            if r['from_id'] in rels:
                rels[r['from_id']] += 1
            if r['to_id'] != r['from_id'] and r['to_id'] in rels:
                rels[r['to_id']] += 1
    except sqlite3.Error:
        pass
    try:
        posters = {r['item_id'] for r in con.execute(f'SELECT item_id FROM posters WHERE item_id IN ({qm})', ids)}
    except sqlite3.Error:
        pass
    for d in ds:
        i = d['id']
        d['titulos'] = titulos.get(i, [])
        pl = plats.get(i, [])
        # orden: principal primero, PC como desempate, alfabetico
        pl.sort(key=lambda x: (0 if x[1] else 1, 0 if x[0].lower() == 'pc' else 1, x[0]))
        d['plataformas'] = [p[0] for p in pl]
        d['plataforma'] = d['plataformas'][0] if d['plataformas'] else None
        d['relaciones_n'] = rels.get(i, 0)
        d['poster'] = 'id' if i in posters else None
        d['generos'] = gens.get(i, [])
    return ds


def decorate(con, row):
    d = dict(row)
    d['titulos'] = [dict(t) for t in con.execute(
        'SELECT categoria, titulo FROM item_titles WHERE item_id=? ORDER BY categoria', (d['id'],))]
    try:
        d['plataformas'] = [r['plataforma'] for r in con.execute(
            'SELECT plataforma FROM plataformas WHERE item_id=? '
            'ORDER BY principal DESC, CASE WHEN LOWER(plataforma)=? THEN 0 ELSE 1 END, plataforma', (d['id'], 'pc'))]
    except sqlite3.Error:
        d['plataformas'] = [r['plataforma'] for r in con.execute(
            'SELECT plataforma FROM plataformas WHERE item_id=? '
            'ORDER BY CASE WHEN LOWER(plataforma)=? THEN 0 ELSE 1 END, plataforma', (d['id'], 'pc'))]
    d['plataforma'] = d['plataformas'][0] if d['plataformas'] else None
    d['relaciones_n'] = con.execute(
        'SELECT COUNT(*) c FROM relations WHERE from_id=? OR to_id=?', (d['id'], d['id'])).fetchone()['c']
    d['poster'] = 'id' if con.execute('SELECT 1 x FROM posters WHERE item_id=?', (d['id'],)).fetchone() else None
    d['generos'] = [r['genero'] for r in con.execute(
        'SELECT genero FROM generos WHERE item_id=? ORDER BY genero', (d['id'],))]
    return d


@app.get('/api/sync-status')
def sync_status(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    try:
        with open(STATUS, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {'state': 'ok', 'detail': '', 'when': ''}


@app.post('/api/sync-retry')
def sync_retry(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    s = os.path.join(ROOT, 'sync.py')
    try:
        r = subprocess.run([sys.executable, s, 'push'], capture_output=True, text=True, timeout=120)
    except Exception as e:
        return {'state': 'no_usb', 'detail': str(e)}
    try:
        with open(STATUS, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {'state': 'ok', 'rc': r.returncode}


@app.post('/api/quit')
def quit_app(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    # cerrar las ventanas del perfil de La Lista (navegador app) y apagarse; el launcher subira el USB y terminara
    if os.name == 'nt':
        for name in ('chrome', 'msedge'):
            cmd = ("$ErrorActionPreference='SilentlyContinue';"
                   "Get-CimInstance Win32_Process -Filter \"Name='" + name + ".exe'\""
                   " | Where-Object { $_.CommandLine -like '*la-lista-window*' }"
                   " | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
            subprocess.Popen(['powershell', '-NoProfile', '-Command', cmd],
                             creationflags=0x08000000)
    import threading
    threading.Timer(1.0, lambda: os._exit(0)).start()
    return {'ok': True}


REL_TIPOS = ['misma-obra', 'adaptacion', 'remake', 'port', 'secuela', 'precuela',
             'spin-off', 'ampliacion', 'edicion']


class RelIn(BaseModel):
    from_id: int
    to_id: int
    tipo: str
    nota: str | None = None


@app.post('/api/relaciones')
def add_relacion(body: RelIn, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    if body.tipo not in REL_TIPOS:
        raise HTTPException(422, f'tipo invalido (validos: {REL_TIPOS})')
    if body.from_id == body.to_id:
        raise HTTPException(400, 'misma entrada')
    con = get_db()
    if not con.execute('SELECT 1 FROM items WHERE id=?', (body.from_id,)).fetchone():
        con.close(); raise HTTPException(404, 'base no existe')
    if not con.execute('SELECT 1 FROM items WHERE id=?', (body.to_id,)).fetchone():
        con.close(); raise HTTPException(404, 'relacionada no existe')
    dup = con.execute('SELECT id FROM relations WHERE (from_id=? AND to_id=?) OR (from_id=? AND to_id=?)',
                      (body.from_id, body.to_id, body.to_id, body.from_id)).fetchone()
    if dup:
        con.close(); raise HTTPException(409, f'ya existe la relacion (id {dup["id"]})')
    nid = (con.execute('SELECT MAX(id) m FROM relations').fetchone()['m'] or 0) + 1
    con.execute('INSERT INTO relations(id, from_id, to_id, tipo, nota) VALUES(?,?,?,?,?)',
                (nid, body.from_id, body.to_id, body.tipo, body.nota))
    con.commit(); con.close()
    touch_sync()
    return {'id': nid}


@app.get('/api/relaciones/{item_id}')
def relaciones(item_id: int, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    rs = con.execute('SELECT * FROM v_relaciones WHERE id_base=? OR id_rel=?', (item_id, item_id)).fetchall()
    con.close()
    return {'relaciones': [dict(r) for r in rs]}


@app.get('/api/notificaciones')
def notificaciones(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    rows = [dict(r) for r in con.execute('SELECT * FROM notifications WHERE leido=0 ORDER BY creado DESC, id DESC LIMIT 50')]
    con.close()
    return {'total': len(rows), 'notificaciones': rows}


@app.post('/api/notificaciones/leer')
def marcar_leidas(body: dict | None = None, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    ids = (body or {}).get('ids')
    con = get_db()
    if ids:
        con.execute('UPDATE notifications SET leido=1 WHERE id IN (%s)' % ','.join('?' * len(ids)), ids)
    else:
        con.execute('UPDATE notifications SET leido=1')
    con.commit(); con.close()
    touch_sync()
    return {'ok': True}


@app.post('/api/notificaciones')
def add_notificacion(body: dict, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    con.execute('INSERT OR IGNORE INTO notifications(clave, tipo, item_id, titulo, detalle, creado) VALUES(?,?,?,?,?,?)',
                (body.get('clave'), body.get('tipo', 'aviso'), body.get('item_id'),
                 body.get('titulo', ''), body.get('detalle'), time.strftime('%Y-%m-%d')))
    con.commit(); con.close()
    touch_sync()
    return {'ok': True}


@app.get('/api/familias')
def familias(x_la_lista_token: str | None = Header(default=None)):
    """Componentes conexas de `relations` (F3 vista familia)."""
    check_token(x_la_lista_token)
    con = get_db()
    rels = con.execute('SELECT from_id, to_id, tipo FROM relations').fetchall()
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for r in rels:
        union(r['from_id'], r['to_id'])
    groups = {}
    for iid in parent:
        groups.setdefault(find(iid), set()).add(iid)
    fams = []
    for root, ids in groups.items():
        if len(ids) < 2:
            continue
        rows = con.execute(
            'SELECT i.* FROM items i WHERE i.id IN (%s) ORDER BY i.anio IS NULL, i.anio, i.id'
            % ','.join('?' * len(ids)), list(ids)).fetchall()
        members = [decorate(con, r) for r in rows]
        rs = [dict(r) for r in con.execute(
            'SELECT * FROM v_relaciones WHERE id_base IN (%s) OR id_rel IN (%s)'
            % (','.join('?' * len(ids)), ','.join('?' * len(ids))), list(ids) + list(ids)).fetchall()]
        fams.append({'miembros': members, 'relaciones': rs})
    con.close()
    fams.sort(key=lambda f: f['miembros'][0]['titulos'][0]['titulo'].lower() if f['miembros'][0]['titulos'] else '')
    return {'total': len(fams), 'familias': fams}


class ListaNew(BaseModel):
    nombre: str


@app.get('/api/listas')
def api_listas(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    _ensure_listas(con)
    out = listas_de(con)
    por = {r[0]: r[1] for r in con.execute('SELECT lista, COUNT(*) FROM items GROUP BY lista')}
    con.close()
    return {'listas': out, 'principal': LISTA_PRINCIPAL, 'por_lista': por}


@app.post('/api/listas')
def api_lista_add(body: ListaNew, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    nombre = (body.nombre or '').strip()
    if not nombre or len(nombre) > 60 or '\n' in nombre or '\r' in nombre:
        raise HTTPException(422, 'nombre invalido')
    con = get_db()
    _ensure_listas(con)
    ya = con.execute('SELECT nombre FROM listas WHERE nombre=? COLLATE NOCASE', (nombre,)).fetchone()
    if ya:
        con.close(); raise HTTPException(409, 'ya existe esa lista')
    con.execute('INSERT INTO listas(nombre) VALUES(?)', (nombre,))
    con.commit()
    out = listas_de(con)
    con.close()
    touch_sync()
    return {'ok': True, 'nombre': nombre, 'listas': out}


@app.delete('/api/listas/{nombre}')
def api_lista_del(nombre: str, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    _ensure_listas(con)
    fila = con.execute('SELECT nombre FROM listas WHERE nombre=? COLLATE NOCASE', (nombre,)).fetchone()
    real = fila['nombre'] if fila else None
    if real is None:
        con.close(); raise HTTPException(404, 'no existe esa lista')
    if real.lower() == LISTA_PRINCIPAL.lower():
        con.close(); raise HTTPException(422, 'la lista principal no se puede borrar')
    n = con.execute('SELECT COUNT(*) c FROM items WHERE lista=?', (real,)).fetchone()['c']
    if n:
        con.close(); raise HTTPException(422, f'la lista tiene {n} entradas; vaciala o cambialas de lista antes')
    con.execute('DELETE FROM listas WHERE nombre=?', (real,))
    con.commit()
    out = listas_de(con)
    con.close()
    touch_sync()
    return {'ok': True, 'listas': out}


@app.get('/api/items')
def items(
    q: str = Query('', max_length=200),
    categoria: str = Query(''),
    prioridad: str = Query(''),
    estado: str = Query(''),
    lista: str = Query('La Lista'),
    genero: str = Query(''),
    director: str = Query(''),
    anio: int = Query(0, ge=0, le=2200),
    plataforma: str = Query(''),
    autor: str = Query(''),
    album: str = Query(''),
    disponible: str = Query(''),
    orden: str = Query('id'),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    x_la_lista_token: str | None = Header(default=None),
):
    check_token(x_la_lista_token)
    con = get_db()
    where, params = [], []
    if lista in listas_de(con):
        where.append('i.lista = ?'); params.append(lista)
    elif lista:
        where.append('i.lista = ?'); params.append(lista)   # lista de usuario (17-12)
    if q:
        like = f'%{q}%'
        where.append("(EXISTS (SELECT 1 FROM item_titles t WHERE t.item_id = i.id AND t.titulo LIKE ?) "
                     "OR IFNULL(i.notas,'') LIKE ? OR IFNULL(i.otros,'') LIKE ?)")
        params += [like, like, like]
    if categoria:
        where.append('EXISTS (SELECT 1 FROM item_titles t2 WHERE t2.item_id = i.id AND t2.categoria = ?)')
        params.append(categoria)
    if prioridad:
        where.append('i.prioridad = ?'); params.append(prioridad)
    if genero:
        where.append('EXISTS (SELECT 1 FROM generos gg WHERE gg.item_id = i.id AND LOWER(gg.genero)=LOWER(?))')
        params.append(genero)
    if director:
        where.append('(i.director LIKE ? COLLATE NOCASE)')
        params.append('%' + director + '%')
    if anio:
        where.append('i.anio = ?'); params.append(anio)
    if plataforma:
        where.append('EXISTS (SELECT 1 FROM plataformas pp WHERE pp.item_id = i.id AND LOWER(pp.plataforma) = LOWER(?))')
        params.append(plataforma)
    if autor:
        where.append('(i.autor LIKE ? COLLATE NOCASE)'); params.append('%' + autor + '%')
    if album:
        where.append('(i.album LIKE ? COLLATE NOCASE)'); params.append('%' + album + '%')
    if disponible:
        where.append('(i.disponible LIKE ? COLLATE NOCASE)'); params.append('%' + disponible + '%')
    if estado == 'abierto':
        where.append("i.estado <> 'Hecho'")
    elif estado:
        where.append('i.estado = ?'); params.append(estado)
    wsql = ('WHERE ' + ' AND '.join(where)) if where else ''
    order = {'id': 'i.id',
             'titulo': '(SELECT MIN(titulo) FROM item_titles t3 WHERE t3.item_id = i.id) COLLATE NOCASE',
             'prioridad': "CASE i.prioridad WHEN 'Principal' THEN 0 WHEN 'Alta' THEN 1 WHEN 'Media / Alta' THEN 2 WHEN 'Media' THEN 3 WHEN 'Media / Baja' THEN 4 WHEN 'Baja' THEN 5 WHEN 'Curiosidad' THEN 6 ELSE 7 END",
             'estado': "CASE i.estado WHEN 'En curso' THEN 0 WHEN 'Pendiente' THEN 1 ELSE 2 END, i.id",
             'fecha': 'i.fecha_anadido DESC, i.id DESC',
             'anio': 'i.anio DESC NULLS LAST, i.id'}.get(orden, 'i.id')

    total = con.execute(f'SELECT COUNT(*) c FROM items i {wsql}', params).fetchone()['c']
    rows = con.execute(f'SELECT i.* FROM items i {wsql} ORDER BY {order} LIMIT ? OFFSET ?',
                       params + [limit, offset]).fetchall()
    out = decorate_many(con, rows)
    con.close()
    return {'total': total, 'offset': offset, 'limit': limit, 'items': out}


@app.get('/api/items/{item_id}')
def item(item_id: int, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    row = con.execute('SELECT * FROM items WHERE id = ?', (item_id,)).fetchone()
    if not row:
        con.close(); raise HTTPException(404, 'no existe')
    d = decorate(con, row)
    d['relaciones'] = [dict(r) for r in con.execute(
        'SELECT * FROM v_relaciones WHERE id_base=? OR id_rel=?', (item_id, item_id))]
    con.close()
    return d


@app.get('/api/similar')
def api_similar(q: str = Query(''), lista: str = Query('La Lista'),
                exclude: int = Query(0), x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    out = similar_titles(con, q, lista if lista in listas_de(con) else LISTA_PRINCIPAL, exclude or None)
    con.close()
    return {'similar': [{'id': s[0], 'categoria': s[1], 'titulo': s[2], 'motivo': s[3]} for s in out]}


@app.post('/api/items')
def create_item(body: ItemNew, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    titulo = body.titulo.strip()
    if not titulo:
        raise HTTPException(422, 'titulo vacio')
    if body.categoria not in CATS:
        raise HTTPException(422, f'categoria invalida (validas: {CATS})')
    # multi-categoria (usuario 16-12): la obra puede vivir en varias; se inserta un titulo por categoria
    cats = []
    for c in [body.categoria] + list(body.categorias or []):
        if not c:
            continue
        if c not in CATS:
            raise HTTPException(422, f'categoria invalida (validas: {CATS})')
        if c not in cats:
            cats.append(c)
    if len(cats) > 10:
        raise HTTPException(422, 'demasiadas categorias (>10)')
    con = get_db()
    _ensure_listas(con)
    lista = (body.lista or '').strip() or LISTA_PRINCIPAL
    if lista not in listas_de(con):
        if len(lista) > 60 or not re.match(r"^[^\r\n]{1,60}$", lista):
            con.close(); raise HTTPException(422, 'nombre de lista invalido')
        con.execute('INSERT OR IGNORE INTO listas(nombre) VALUES(?)', (lista,))
        con.commit()
    dup = con.execute('SELECT t.item_id FROM item_titles t JOIN items i ON i.id=t.item_id '
                      'WHERE t.titulo = ? COLLATE NOCASE AND i.lista = ?', (titulo, lista)).fetchone()
    if dup:
        con.close(); raise HTTPException(409, f'ya existe (item {dup["item_id"]})')
    if not body.force:
        sims = similar_titles(con, titulo, lista)
        if sims:
            lst = ', '.join(f'#{s[0]} «{s[2]}»' for s in sims)
            con.close()
            raise HTTPException(409, f'posible duplicado: {lst}. Si es otra entrada distinta, guarda de nuevo sin más cambios para confirmar.')
    nid = (con.execute('SELECT MAX(id) m FROM items').fetchone()['m'] or 0) + 1
    con.execute('INSERT INTO items(id, prioridad, notas, anio, autor, fecha_anadido, lista, album, director, disponible) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (nid, body.prioridad, (body.notas or '').strip() or None,
                 body.anio, (body.autor or '').strip() or None, today(), lista,
                 (body.album or '').strip() or None, (body.director or '').strip() or None,
                 (body.disponible or '').strip() or None))
    for c in cats:
        con.execute('INSERT INTO item_titles(item_id, categoria, titulo) VALUES(?,?,?)',
                    (nid, c, titulo))
    for i, pl in enumerate(body.plataformas or []):
        pl = norm_plat(con, pl)
        if pl:
            con.execute('INSERT OR IGNORE INTO plataformas(item_id, plataforma, origen, principal) VALUES(?,?,?,?)',
                        (nid, pl, 'alta ' + today(), 1 if i == 0 else 0))
    for g in body.generos or []:
        g = (g or '').strip()
        if g:
            con.execute('INSERT OR IGNORE INTO generos(item_id, genero, origen) VALUES(?,?,?)',
                        (nid, g, 'alta ' + today()))
    con.commit(); con.close()
    touch_sync()
    if body.auto_poster:
        threading.Thread(target=_auto_poster, args=(nid,), daemon=True).start()
    return {'id': nid, 'estado': 'Pendiente'}


# ---------- portada automatica + copias de seguridad (16-12, usuario: «que el proceso sea lo mas automatico posible») ----------
def _auto_poster(item_id):
    """Busca la mejor portada para el item y la aplica si el candidato es claro.
    Prioridad por categoria (igual que el buscador manual): SS (VJ con plataforma),
    TMDB (cine/series), OpenLibrary (libros/comics/manga), Wikimedia fallback.
    Silenciosa si no hay nada decente: el usuario siempre puede abrir el buscador."""
    try:
        con = get_db()
        row = con.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
        if not row:
            con.close(); return
        ts = con.execute('SELECT categoria, titulo FROM item_titles WHERE item_id=? ORDER BY categoria', (item_id,)).fetchall()
        con.close()
        if not ts:
            return
        titulo = ts[0]['titulo']
        cats = {t['categoria'] for t in ts}
        prov = load_providers()
        plat = ''
        con = get_db()
        pr = con.execute('SELECT plataforma FROM plataformas WHERE item_id=? ORDER BY principal DESC LIMIT 1', (item_id,)).fetchone()
        plat = pr['plataforma'] if pr else ''
        anio = row['anio'] or 0
        con.close()
        grupos = []
        if 'Videojuegos' in cats:
            grupos.append(('ss', lambda: search_screenscraper(titulo, 'Videojuegos', plat, anio, prov)))
            grupos.append(('igdb', lambda: search_igdb(titulo, prov)))
        if cats & {'Peliculas', 'Series', 'Anime', 'Documentales', 'Cortometrajes'}:
            grupos.append(('tmdb', lambda: search_tmdb(titulo, 'Peliculas' if 'Peliculas' in cats else 'Series', anio, prov)))
        if cats & {'Libros', 'Comics', 'Manga'}:
            grupos.append(('ol', lambda: search_openlibrary(titulo, 'Libros', anio, prov)))
        grupos.append(('wiki', lambda: search_wikimedia(titulo, sorted(cats)[0] if cats else '', anio, prov)))
        want = normTitulo(titulo)
        wt = want.split(' ')
        for nombre, fn in grupos:
            try:
                res = fn() or []
            except Exception:
                res = []
            for cand in res[:3]:
                # el candidato debe PARECER la obra (16-12: Wikimedia devolvio un
                # edificio para "Dirty Pair Flash" — primer resultado != correcto):
                # mismo normalizado, subsecuencia de tokens o Jaccard >= 0.6
                cands = [normTitulo(cand.get('titulo') or '')] + \
                        [normTitulo(a) for a in (cand.get('alias') or []) if isinstance(a, str)]
                ok_cand = False
                for ct in cands:
                    if not ct:
                        continue
                    ctk = ct.split(' ')
                    wa, wb = set(wt), set(ctk)
                    jac = len(wa & wb) / max(1, len(wa | wb))
                    if ct == want or _is_seq(wt, ctk) or _is_seq(ctk, wt) or jac >= 0.6:
                        ok_cand = True
                        break
                if not ok_cand:
                    continue
                url = cand.get('url')
                if not url:
                    continue
                try:
                    data = _fetch_image_bytes(url=url)
                    _store_poster(item_id, data)
                    return
                except Exception:
                    continue
    except Exception as e:
        print('auto_poster:', e)


@app.post('/api/items/{item_id}/poster/auto')
def api_poster_auto(item_id: int, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    if not con.execute('SELECT 1 FROM items WHERE id=?', (item_id,)).fetchone():
        con.close(); raise HTTPException(404, 'no existe')
    con.close()
    _auto_poster(item_id)
    con = get_db()
    ok = con.execute('SELECT 1 FROM posters WHERE item_id=?', (item_id,)).fetchone()
    con.close()
    return {'ok': bool(ok), 'poster': bool(ok)}


@app.get('/api/backup-dests')
def api_backup_dests(x_la_lista_token: str | None = Header(default=None)):
    """Destinos de copia disponibles: letras con espacio libre + ruta por defecto.
    H: suele ser BitLocker (XTS-AES128): transparente mientras el disco esta montado;
    si no, simplemente no aparece y el backup gracefulmente avisa."""
    check_token(x_la_lista_token)
    import string
    try:
        import shutil
    except ImportError:
        shutil = None
    dests = []
    for L in string.ascii_uppercase:
        root = L + ':\\'
        try:
            if not os.path.isdir(root):
                continue
            free = total = 0
            if shutil:
                s = shutil.disk_usage(root)
                free, total = s.free, s.total
            dests.append({'raiz': root, 'libre_gb': round(free / 2**30, 1), 'total_gb': round(total / 2**30, 1)})
        except OSError:
            continue
    default = None
    for cand in (os.environ.get('LA_LISTA_BACKUP', ''), os.path.join(ROOT, 'backup')):
        try:
            os.makedirs(cand, exist_ok=True)
            default = cand
            break
        except OSError:
            continue
    usb = os.environ.get('LA_LISTA_USB', r'\\192.168.1.1\G\La Lista')
    return {'dests': dests, 'default': default, 'usb': usb, 'usb_ok': os.path.isdir(usb)}


@app.post('/api/backup')
def api_backup(body: dict, x_la_lista_token: str | None = Header(default=None)):
    """Copia puntual de la base al destino elegido por el usuario (menu Ajustes).
    checkpoint WAL primero -> snapshot consistente; nunca toca el arbitro."""
    check_token(x_la_lista_token)
    dest = (body or {}).get('dest') or ''
    if not dest or not os.path.isdir(dest):
        raise HTTPException(422, 'destino inexistente (elige una carpeta del servidor)')
    checkpoint_ok = False
    try:
        con = get_db()
        con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        con.close()
        checkpoint_ok = True
    except sqlite3.Error:
        pass
    ts = time.strftime('%Y%m%d-%H%M%S')
    dst = os.path.join(dest, f'la-lista-copia-{ts}.db')
    try:
        import shutil as _sh
        _sh.copy2(DB, dst + '.tmp')
        os.replace(dst + '.tmp', dst)
        kb = round(os.path.getsize(dst) / 1024, 1)
    except OSError as e:
        try:
            os.remove(dst + '.tmp')
        except OSError:
            pass
        raise HTTPException(500, f'no se pudo escribir en {dest}: {e.strerror or e}')
    return {'ok': True, 'archivo': dst, 'kb': kb, 'checkpoint': checkpoint_ok}


class TitleIn(BaseModel):
    categoria: str
    titulo: str


@app.post('/api/items/{item_id}/titles')
def add_title(item_id: int, body: TitleIn, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    t = body.titulo.strip()
    if not t:
        raise HTTPException(422, 'titulo vacio')
    if body.categoria not in CATS:
        raise HTTPException(422, 'categoria invalida')
    con = get_db()
    if not con.execute('SELECT 1 FROM items WHERE id=?', (item_id,)).fetchone():
        con.close(); raise HTTPException(404, 'no existe')
    n = con.execute('SELECT COUNT(*) c FROM item_titles WHERE item_id=?', (item_id,)).fetchone()['c']
    if n == 0:
        con.close(); raise HTTPException(400, 'item sin titulos (estado raro), arreglar directo en BD')
    if n > 10:
        con.close(); raise HTTPException(422, 'demasiadas categorias (>10)')
    if con.execute('SELECT 1 FROM item_titles WHERE item_id=? AND categoria=?',
                   (item_id, body.categoria)).fetchone():
        con.close(); raise HTTPException(409, 'esa categoria ya existe en la entrada')
    dup = con.execute('SELECT item_id FROM item_titles WHERE titulo = ? COLLATE NOCASE', (t,)).fetchone()
    if dup and dup['item_id'] != item_id:
        con.close(); raise HTTPException(409, f'ese titulo ya esta en la entrada {dup["item_id"]}')
    con.execute('INSERT INTO item_titles(item_id,categoria,titulo) VALUES(?,?,?)',
                (item_id, body.categoria, t))
    con.commit(); con.close()
    return {'ok': True}


@app.delete('/api/items/{item_id}/titles/{categoria}')
def del_title(item_id: int, categoria: str, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    n = con.execute('SELECT COUNT(*) c FROM item_titles WHERE item_id=?', (item_id,)).fetchone()['c']
    if n <= 1:
        con.close(); raise HTTPException(400, 'ultima categoria: no se puede quedar sin titulo')
    con.execute('DELETE FROM item_titles WHERE item_id=? AND categoria=?', (item_id, categoria))
    con.commit(); con.close()
    return {'ok': True}


@app.patch('/api/items/{item_id}')
def patch_item(item_id: int, body: ItemPatch, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    row = con.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
    if not row:
        con.close(); raise HTTPException(404, 'no existe')
    upd, params = [], []
    if body.estado is not None:
        if body.estado not in ESTADOS:
            con.close(); raise HTTPException(422, 'estado invalido')
        upd.append('estado=?'); params.append(body.estado)
        if body.estado == 'Hecho' and row['estado'] != 'Hecho':
            upd.append('fecha_consumido=?'); params.append(today())
        elif body.estado != 'Hecho':
            upd.append('fecha_consumido=NULL')
    if body.prioridad is not None:
        upd.append('prioridad=?'); params.append(body.prioridad or None)
    if body.notas is not None:
        upd.append('notas=?'); params.append(body.notas.strip() or None)
    if body.anio is not None:
        upd.append('anio=?'); params.append(body.anio or None)
    if body.autor is not None:
        upd.append('autor=?'); params.append(body.autor.strip() or None)
    if body.poster is not None:
        upd.append('poster=?'); params.append(body.poster.strip() or None)
    if 'valoracion' in body.model_fields_set:
        v = body.valoracion
        if v is not None and v not in range(0, 11):
            con.close(); raise HTTPException(422, 'valoracion 0-10')
        upd.append('valoracion=?'); params.append(v)
    if 'resena' in body.model_fields_set:
        upd.append('resena=?'); params.append((body.resena or '').strip() or None)
    if 'album' in body.model_fields_set:
        upd.append('album=?'); params.append((body.album or '').strip() or None)
    if 'director' in body.model_fields_set:
        upd.append('director=?'); params.append((body.director or '').strip() or None)
    if 'disponible' in body.model_fields_set:
        upd.append('disponible=?'); params.append((body.disponible or '').strip() or None)
    if body.lista is not None:
        upd.append('lista=?'); params.append((body.lista or '').strip() or LISTA_PRINCIPAL)
    if body.plataformas is not None:
        plats = [norm_plat(con, p) for p in body.plataformas]
        plats = [p for p in dict.fromkeys(plats) if p][:6]
        cur = [r['plataforma'] for r in con.execute(
            'SELECT plataforma FROM plataformas WHERE item_id=? ORDER BY principal DESC, plataforma', (item_id,))]
        if [p.lower() for p in cur] != [p.lower() for p in plats]:
            con.execute('DELETE FROM plataformas WHERE item_id=?', (item_id,))
            for i, p in enumerate(plats):
                con.execute('INSERT INTO plataformas(item_id, plataforma, origen, principal) VALUES(?,?,?,?)',
                            (item_id, p, 'editar 26-11', 1 if i == 0 else 0))
    if body.generos is not None:
        gens = [(g or '').strip() for g in body.generos][:6]
        gens = [g for g in dict.fromkeys(gens) if g]
        cur = sorted(r['genero'].lower() for r in con.execute('SELECT genero FROM generos WHERE item_id=?', (item_id,)))
        if cur != sorted(g.lower() for g in gens):
            con.execute('DELETE FROM generos WHERE item_id=?', (item_id,))
            for g in gens:
                con.execute('INSERT INTO generos(item_id, genero, origen) VALUES(?,?,?)', (item_id, g, 'editar 26-11'))
    if upd:
        con.execute(f'UPDATE items SET {",".join(upd)} WHERE id=?', params + [item_id])
    if body.titulo is not None and body.categoria:
        t = body.titulo.strip()
        if t and body.categoria in CATS:
            exist = con.execute('SELECT titulo FROM item_titles WHERE item_id=? AND categoria=?',
                                (item_id, body.categoria)).fetchone()
            dup = con.execute('SELECT t2.item_id FROM item_titles t2 JOIN items i2 ON i2.id=t2.item_id '
                              'WHERE t2.titulo = ? COLLATE NOCASE AND i2.lista = ?',
                              (t, row['lista'] or 'La Lista')).fetchone()
            if dup and dup['item_id'] != item_id:
                con.close(); raise HTTPException(409, f'ese titulo ya esta en la entrada {dup["item_id"]}')
            if not body.force and (not exist or exist[0] != t):
                sims = [s for s in similar_titles(con, t, row['lista'] or 'La Lista', exclude_id=item_id)
                        if s[3] == 'parecido']
                if sims:
                    lst = ', '.join(f'#{s[0]} «{s[2]}»' for s in sims)
                    con.close()
                    raise HTTPException(409, f'posible duplicado: {lst}. Guarda de nuevo sin más cambios para confirmar que es otra entrada.')
            if exist:
                con.execute('UPDATE item_titles SET titulo=? WHERE item_id=? AND categoria=?',
                            (t, item_id, body.categoria))
            else:
                con.execute('INSERT INTO item_titles(item_id,categoria,titulo) VALUES(?,?,?)',
                            (item_id, body.categoria, t))
    con.commit()
    out = decorate(con, con.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone())
    con.close()
    touch_sync()
    return out


@app.delete('/api/items/{item_id}')
def delete_item(item_id: int, confirm: int = Query(0), x_la_lista_token: str | None = Header(default=None)):
    """Borrado DEFINITIVO de una entrada. Requiere confirm=1 (segundo toque en el frontal).
    Purga titulos, relaciones, plataformas, generos, posters, notificaciones y snapshot.
    El merge de sync.py respeta el borrado (no resucita: base la tenia -> no se trae)."""
    check_token(x_la_lista_token)
    if confirm != 1:
        raise HTTPException(422, 'falta confirm=1 (borrado definitivo)')
    con = get_db()
    if not con.execute('SELECT 1 FROM items WHERE id=?', (item_id,)).fetchone():
        con.close(); raise HTTPException(404, 'no existe')
    for t, col in (('item_titles', 'item_id'), ('plataformas', 'item_id'), ('generos', 'item_id'),
                   ('posters', 'item_id'), ('notifications', 'item_id'), ('snapshot_local', 'item_id')):
        try:
            con.execute(f'DELETE FROM {t} WHERE {col}=?', (item_id,))
        except sqlite3.Error:
            pass
    con.execute('DELETE FROM relations WHERE from_id=? OR to_id=?', (item_id, item_id))
    con.execute('DELETE FROM items WHERE id=?', (item_id,))
    con.commit(); con.close()
    touch_sync()
    return {'ok': True, 'borrado': item_id}


# ---- Portadas: buscador multi-proveedor + BYOK (06-12) ----
PROVFILE = os.path.join(ROOT, 'providers.json')
SS_DEV = (os.environ.get("LA_LISTA_SS_ID", ""), os.environ.get("LA_LISTA_SS_PASS", ""), "LaLista/1.0")  # claves gratis en screenscraper.fr
SSCFG_PLAYNITE = None  # (sin integracion con otras apps)
IMG_HOSTS = ('upload.wikimedia.org', 'screenscraper.fr', 'neoclone.screenscraper.fr',
             'image.tmdb.org', 'api.themoviedb.org', 'images.igdb.com', 'covers.openlibrary.org')
SS_SYS = {'PC': '138', 'DOS': '135', 'PSX': '57', 'PS2': '58', 'PS3': '59', 'PS4': '65', 'PS5': '167',
          'PSP': '61', 'PS Vita': '62', 'Xbox': '84', 'Xbox 360': '86', 'Xbox One': '165',
          'Xbox Series': '167', 'Switch': '225', '3DS': '69', 'NDS': '68', 'GB': '9', 'GBA': '12',
          'GBC': '10', 'SNES': '4', 'NES': '3', 'N64': '14', 'Wii': '71', 'Wii U': '166',
          'MD': '1', 'SMS': '2', 'Atari ST': '11', 'Amiga': '91', '3DO': '27', 'Arcade': '23',
          'ScummVM': '138'}


def load_providers():
    p = {}
    try:
        with open(PROVFILE, encoding='utf-8') as f:
            p = json.load(f)
    except (OSError, ValueError):
        pass
    ss = p.get('screenscraper') or {}
    p['screenscraper'] = ss
    return p


def _http_json(url, headers=None, data=None, timeout=12):
    req = urllib.request.Request(url, headers=headers or {'User-Agent': SS_DEV[2]}, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _ss_names(j):
    out = [j.get('nom') or '']
    for n in (j.get('noms') or []):
        t = n.get('text') or n.get('nom') or ''
        if t and t not in out:
            out.append(t)
    return [x for x in out if x]


def _ss_year(j):
    ds = j.get('dates') or []
    ds.sort(key=lambda d: 0 if (d.get('region') or '').lower() in ('es', 'wor') else 1)
    for d in ds:
        m = re.search(r'(19|20)\d{2}', str(d.get('text') or d.get('date') or ''))
        if m:
            return m.group(0)
    return ''


PLAT_SYSNAME = {'pc': ['pc', 'windows'], 'dos': ['dos', 'pc dos'], 'psx': ['psx', 'playstation 1', 'psone'],
                'ps2': ['playstation 2', 'ps2'], 'ps3': ['playstation 3', 'ps3'], 'ps4': ['playstation 4', 'ps4'],
                'ps5': ['playstation 5', 'ps5'], 'psp': ['playstation portable', 'psp'],
                'ps vita': ['ps vita', 'playstation vita'], 'xbox': ['xbox '], 'xbox 360': ['xbox 360', 'xb360'],
                'xbox one': ['xbox one', 'xbone', 'xb1'], 'xbox series': ['xbox series', 'xsx', 'xss'],
                'switch': ['switch'], '3ds': ['3ds'], 'nds': ['ds', 'nds'], 'gb': ['game boy'],
                'gba': ['game boy advance', 'gba'], 'gbc': ['game boy color', 'gbc'],
                'snes': ['super nintendo', 'snes', 'super famicom'], 'nes': ['nintendo ent', 'nes', 'famicom'],
                'n64': ['64'], 'wii': ['wii'], 'wii u': ['wii u'], 'md': ['mega drive', 'genesis'],
                'sms': ['master system'], 'atari st': ['atari st'], 'amiga': ['amiga'], '3do': ['3do'],
                'arcade': ['arcade', 'neogeo', 'naomi', 'mame'], 'scummvm': ['pc', 'dos']}


def search_screenscraper(q, cat, plataforma, anio, prov):
    if cat not in ('Videojuegos', 'Otros'):
        return []   # cine/series no accesibles con par dev: TMDB/Wikimedia cubren eso
    ss = prov.get('screenscraper') or {}
    pars = {'devid': SS_DEV[0], 'devpassword': SS_DEV[1], 'softname': SS_DEV[2], 'output': 'json',
            'recherche': q, 'ssid': ss.get('ssid') or '', 'sspassword': ss.get('sspassword') or ''}
    d = _http_json('https://www.screenscraper.fr/api2/jeuRecherche.php?' + urllib.parse.urlencode(pars), timeout=25)
    je = (d.get('response') or {}).get('jeux') or []
    want = None
    if plataforma:
        want = [s for s in PLAT_SYSNAME.get(plataforma.lower(), [plataforma.lower()])]
    out, out_any = [], []
    for j in je[:12]:
        sysd = (j.get('systeme') or {}).get('text') or ''
        media = [m for m in (j.get('medias') or []) if (m.get('type') or '').lower() == 'box-2d']
        media.sort(key=lambda m: 0 if (m.get('region') or '').lower() in ('es', 'wor') else 1)
        if not media:
            continue
        names = _ss_names(j)
        item = {'fuente': 'screenscraper', 'id_prov': str(j.get('id')),
                'titulo': names[0] if names else q, 'alias': names[1:3],
                'extra': sysd, 'anio': _ss_year(j), 'url': media[0]['url'],
                'alts': [m['url'] for m in media[:4]]}
        if want and any(w in sysd.lower() for w in want):
            out.append(item)
        out_any.append(item)
        if len(out) >= 8:
            break
    return out if out else out_any[:8]   # si la plataforma no casa, enseña lo que hay (la extra indica sistema)


def search_wikimedia(q, cat, anio, prov):
    if cat in ('Videojuegos', 'Libros'):
        return []
    for host in ('es.wikipedia.org', 'en.wikipedia.org'):
        pars = {'action': 'query', 'format': 'json', 'generator': 'search',
                'gsrsearch': (str(anio) + ' ' if anio else '') + q, 'gsrlimit': 5,
                'gsrnamespace': 0, 'prop': 'pageimages', 'piprop': 'original|thumbnail', 'pithumbsize': 300}
        try:
            d = _http_json(f'https://{host}/w/api.php?' + urllib.parse.urlencode(pars))
        except Exception:
            continue
        out = []
        pages = (d.get('query') or {}).get('pages') or {}
        for p in sorted(pages.values(), key=lambda x: x.get('index', 99)):
            orig = (p.get('original') or {}).get('source') or (p.get('thumbnail') or {}).get('source')
            if not orig:
                continue
            out.append({'fuente': 'wikimedia', 'id_prov': str(p.get('title')),
                        'titulo': p.get('title', ''), 'alias': [host.split('.')[0]],
                        'extra': '', 'anio': '', 'url': orig, 'alts': [orig]})
        if out:
            return out[:5]
    return []


def search_openlibrary(q, cat, anio, prov):
    if cat not in ('Libros', 'Comics', 'Manga'):
        return []
    pars = {'title': q, 'limit': 5, 'fields': 'title,author_name,first_publish_year,cover_i'}
    try:
        d = _http_json('https://openlibrary.org/search.json?' + urllib.parse.urlencode(pars))
    except Exception:
        return []
    out = []
    for r in (d.get('docs') or [])[:5]:
        cid = r.get('cover_i')
        if not cid:
            continue
        url = f'https://covers.openlibrary.org/b/id/{cid}-L.jpg'
        out.append({'fuente': 'openlibrary', 'id_prov': str(cid),
                    'titulo': r.get('title', q),
                    'alias': [(a or '') for a in (r.get('author_name') or [])[:1]],
                    'extra': '', 'anio': str(r.get('first_publish_year') or ''),
                    'url': url, 'alts': [url, url.replace('-L.jpg', '-M.jpg')]})
    return out


def search_tmdb(q, cat, anio, prov):
    tm = prov.get('tmdb') or {}
    key, tok = tm.get('api_key'), tm.get('token_v4')
    if not (key or tok):
        return []
    typ = {'Peliculas': 'movie', 'Cortometrajes': 'movie', 'Documentales': 'movie',
           'Series': 'tv', 'Anime': 'tv'}.get(cat)
    if not typ:
        return []
    pars = {'query': q, 'language': 'es-ES', 'include_adult': 'false'}
    if not tok:
        pars['api_key'] = key
    if anio:
        pars['year' if typ == 'movie' else 'first_air_date_year'] = str(anio)
    hdr = {'Authorization': 'Bearer ' + tok} if tok else None
    d = _http_json(f'https://api.themoviedb.org/3/search/{typ}?' + urllib.parse.urlencode(pars), headers=hdr)
    out = []
    for r in (d.get('results') or [])[:6]:
        pp = r.get('poster_path')
        if not pp:
            continue
        fecha = r.get('release_date') or r.get('first_air_date') or ''
        names = [r.get('title') or r.get('name') or q]
        orig = r.get('original_title') or r.get('original_name') or ''
        if orig and orig != names[0]:
            names.append(orig)
        out.append({'fuente': 'tmdb', 'id_prov': str(r.get('id')), 'titulo': names[0],
                    'alias': names[1:2], 'extra': '', 'anio': fecha[:4],
                    'url': 'https://image.tmdb.org/t/p/w500' + pp,
                    'alts': ['https://image.tmdb.org/t/p/w500' + pp, 'https://image.tmdb.org/t/p/w300' + pp]})
    return out


def search_igdb(q, prov):
    ig = prov.get('igdb') or {}
    cid, tok = ig.get('client_id'), ig.get('access_token')
    if not cid or not tok:
        return []
    safe = q[:60].replace('"', '').replace(';', '')
    # IGDB 2026: `covers` (lista) paso a `cover` (objeto) y `alternative_name` a `alternative_names`
    body = (f'fields name, alternative_names, first_release_date, cover.image_id, cover.url; '
            f'search "{safe}"; limit 6;').encode()
    try:
        d = _http_json('https://api.igdb.com/v4/games/', data=body, headers={
            'Client-ID': cid, 'Authorization': 'Bearer ' + tok, 'Content-Type': 'text/plain'})
    except Exception:
        return []
    import datetime
    out = []
    for g in (d if isinstance(d, list) else []):
        cov = g.get('cover') or g.get('covers')
        if isinstance(cov, list):
            cov = cov[0] if cov else {}
        if isinstance(cov, int):
            cov = {}
        iid = (cov or {}).get('image_id')
        if not iid:
            continue
        y = ''
        if g.get('first_release_date'):
            y = str(datetime.datetime.utcfromtimestamp(g['first_release_date']).year)
        curl = (cov or {}).get('url') or ''
        if curl.startswith('//'):
            url = 'https:' + curl.replace('t_thumb', 't_cover_big')
        else:
            url = f'https://images.igdb.com/igdb/image/upload/t_cover_big/{iid}.png'
        names = [g.get('name') or q]
        # alternative_names son IDs de registro, NO nombres: filtrar solo cadenas
        alts = [x for x in (g.get('alternative_names') or []) if isinstance(x, str)]
        out.append({'fuente': 'igdb', 'id_prov': str(g.get('id')), 'titulo': names[0],
                    'alias': alts[:1], 'extra': '', 'anio': y,
                    'url': url, 'alts': [url]})
    return out


@app.get('/api/proveedores')
def api_proveedores(x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    p = load_providers()
    tm = p.get('tmdb') or {}
    return {'tmdb': bool(tm.get('api_key') or tm.get('token_v4')),
            'igdb': bool((p.get('igdb') or {}).get('client_id') and (p.get('igdb') or {}).get('access_token')),
            'screenscraper': bool((p.get('screenscraper') or {}).get('ssid'))}


class ProvIn(BaseModel):
    tmdb_key: str | None = None
    tmdb_token_v4: str | None = None   # token de aplicacion v4 (leer); manda sobre la v3 si existe
    igdb_client_id: str | None = None
    igdb_token: str | None = None
    ss_ssid: str | None = None
    ss_sspassword: str | None = None


@app.post('/api/proveedores')
def api_set_proveedores(body: ProvIn, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    p = {}
    try:
        with open(PROVFILE, encoding='utf-8') as f:
            p = json.load(f)
    except (OSError, ValueError):
        pass
    if body.tmdb_key is not None:
        p.setdefault('tmdb', {})['api_key'] = body.tmdb_key.strip() or None
    if body.tmdb_token_v4 is not None:
        p.setdefault('tmdb', {})['token_v4'] = body.tmdb_token_v4.strip() or None
    if body.igdb_client_id is not None or body.igdb_token is not None:
        ig = p.setdefault('igdb', {})
        if body.igdb_client_id is not None:
            ig['client_id'] = body.igdb_client_id.strip() or None
        if body.igdb_token is not None:
            ig['access_token'] = body.igdb_token.strip() or None
    if body.ss_ssid is not None or body.ss_sspassword is not None:
        ss = p.setdefault('screenscraper', {})
        if body.ss_ssid is not None:
            ss['ssid'] = body.ss_ssid.strip() or None
        if body.ss_sspassword is not None:
            ss['sspassword'] = body.ss_sspassword.strip() or None
    with open(PROVFILE, 'w', encoding='utf-8') as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    try:
        os.chmod(PROVFILE, 0o600)
    except OSError:
        pass
    return {'ok': True}


@app.get('/api/carteles')
def api_carteles(q: str = Query(''), categoria: str = Query(''), plataforma: str = Query(''),
                 anio: int = Query(0), x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    q = q.strip()
    if len(q) < 2:
        raise HTTPException(422, 'escribe al menos 2 caracteres')
    prov = load_providers()
    res, errores = {}, []

    def worker(name, fn):
        try:
            res[name] = fn()
        except Exception as e:
            res[name] = []
            errores.append(f'{name}: {str(e)[:90]}')

    ths = []
    for name, fn in (('ss', lambda: search_screenscraper(q, categoria, plataforma, anio, prov)),
                     ('wiki', lambda: search_wikimedia(q, categoria, anio, prov)),
                     ('ol', lambda: search_openlibrary(q, categoria, anio, prov)),
                     ('tmdb', lambda: search_tmdb(q, categoria, anio, prov)),
                     ('igdb', lambda: search_igdb(q, prov))):
        t = threading.Thread(target=worker, args=(name, fn), daemon=True)
        t.start()
        ths.append((name, t))
    deadline = time.time() + 28
    for name, t in ths:
        t.join(max(0.1, deadline - time.time()))
        res.setdefault(name, [])
    out = []
    for k in ('ss', 'tmdb', 'wiki', 'ol', 'igdb'):
        out.extend(res.get(k) or [])
    return {'resultados': out, 'errores': errores,
            'claves': {'tmdb': bool((prov.get('tmdb') or {}).get('api_key')),
                       'igdb': bool((prov.get('igdb') or {}).get('client_id'))}}


def _safe_img_url(url):
    u = urllib.parse.urlsplit(url)
    host = u.hostname or ''
    return u.scheme == 'https' and any(host == h or host.endswith('.' + h) for h in IMG_HOSTS)


@app.get('/api/carteles/proxy')
def api_carteles_proxy(url: str = Query(''), w: int = Query(0, ge=0, le=600),
                       x_la_lista_token: str | None = Header(default=None)):
    """Miniatura servida local: valida dominio, redimensiona (cache en memoria)."""
    check_token(x_la_lista_token)
    if not _safe_img_url(url):
        raise HTTPException(422, 'dominio no permitido')
    key = (url, w)
    hit = _thumb_cache.get(key)
    now = time.time()
    if hit and now - hit[1] < 3600:
        from fastapi.responses import Response
        return Response(hit[0], media_type='image/jpeg', headers={'Cache-Control': 'max-age=3600'})
    req = urllib.request.Request(url, headers={'User-Agent': SS_DEV[2]})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(8 * 1024 * 1024)
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert('RGB')
        target = w or (500 if 'covers.openlibrary.org' in url else 300)
        if im.width > target:
            im = im.resize((target, int(im.height * target / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=80)
        data = buf.getvalue()
    except Exception:
        pass
    if len(_thumb_cache) > 300:
        _thumb_cache.clear()
    _thumb_cache[key] = (data, now)
    from fastapi.responses import Response
    return Response(data, media_type='image/jpeg', headers={'Cache-Control': 'max-age=3600'})


_thumb_cache = {}


class PosterIn(BaseModel):
    url: str | None = None
    b64: str | None = None


def _fetch_image_bytes(url=None, b64=None):
    if b64:
        return b64m.b64decode(b64.split(',', 1)[-1])
    if not url:
        raise HTTPException(422, 'sin url ni imagen')
    if not _safe_img_url(url):
        raise HTTPException(422, 'dominio no permitido (sube la imagen como archivo si es de otro sitio)')
    req = urllib.request.Request(url, headers={'User-Agent': SS_DEV[2]})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(8 * 1024 * 1024)


def _store_poster(item_id, data):
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert('RGB')
        if im.width > 360:
            im = im.resize((360, int(im.height * 360 / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=78)
        data = buf.getvalue()
    except ImportError:
        pass
    con = get_db()
    con.execute('CREATE TABLE IF NOT EXISTS posters(item_id INTEGER PRIMARY KEY, jpg BLOB)')
    con.execute('INSERT OR REPLACE INTO posters(item_id, jpg) VALUES(?,?)', (item_id, data))
    con.commit(); con.close()
    touch_sync()
    return round(len(data) / 1024, 1)


@app.post('/api/items/{item_id}/poster')
def api_set_poster(item_id: int, body: PosterIn, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    if not con.execute('SELECT 1 FROM items WHERE id=?', (item_id,)).fetchone():
        con.close(); raise HTTPException(404, 'no existe')
    con.close()
    data = _fetch_image_bytes(body.url, body.b64)
    kb = _store_poster(item_id, data)
    return {'ok': True, 'kb': kb}


@app.delete('/api/items/{item_id}/poster')
def api_del_poster(item_id: int, x_la_lista_token: str | None = Header(default=None)):
    check_token(x_la_lista_token)
    con = get_db()
    try:
        con.execute('DELETE FROM posters WHERE item_id=?', (item_id,))
    except sqlite3.Error:
        pass
    con.commit(); con.close()
    touch_sync()
    return {'ok': True}


# ---- PWA estatica ----
@app.get('/')
def index():
    return FileResponse(os.path.join(HERE, 'static', 'index.html'), headers={'Cache-Control': 'no-cache'})


@app.get('/posters/id/{item_id}')
def poster_blob(item_id: int):
    con = get_db()
    r = con.execute('SELECT jpg FROM posters WHERE item_id=?', (item_id,)).fetchone()
    con.close()
    if not r:
        return JSONResponse({'detail': 'not found'}, 404)
    from fastapi.responses import Response
    return Response(r['jpg'], media_type='image/jpeg', headers={'Cache-Control': 'max-age=86400'})


@app.get('/posters/file/{fname}')
def poster_file(fname: str):
    if not re.fullmatch(r'[0-9a-zA-Z_.-]+\.(webp|jpg)', fname):
        return JSONResponse({'detail': 'mal'}, 404)
    full = os.path.normpath(os.path.join(ROOT, 'posters', fname))
    if not full.startswith(os.path.join(ROOT, 'posters')) or not os.path.isfile(full):
        return JSONResponse({'detail': 'not found'}, 404)
    return FileResponse(full, headers={'Cache-Control': 'max-age=86400'})


@app.get('/{path:path}')
def static(path: str):
    base = os.path.join(HERE, 'static')
    full = os.path.normpath(os.path.join(base, path))
    if not full.startswith(base) or not os.path.isfile(full):
        return JSONResponse({'detail': 'not found'}, 404)
    return FileResponse(full, headers={'Cache-Control': 'no-cache'})
