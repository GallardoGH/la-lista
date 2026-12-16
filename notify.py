# -*- coding: utf-8 -*-
"""La Lista — motor de novedades (F13). Se ejecuta al ABRIR la app en PC (lista_app.py)
y a mano: python notify.py [--dry] [--max N].

Para cada item 'En curso' (y sus relaciones):
  A) cambia el numero de episodios/volumenes/temporadas o el anio en Wikidata -> 'novedad'
  B) una secuela/spin-off pendiente de ese item ya tiene fecha de estreno -> 'estreno'
Dedupe por clave UNIQUE + snapshot_local (viaja en la BD, sincroniza entre aparatos).
Sin cros ni red: silencio graceful. Presupuesto max ~75s por ejecucion.
"""
import hashlib
import io
import json
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request

DRY = '--dry' in sys.argv
MAX_ITEMS = 30
for a in sys.argv:
    if a.startswith('--max'):
        MAX_ITEMS = int(sys.argv[sys.argv.index(a) + 1].split('=')[1]) if '=' in a else int(sys.argv[sys.argv.index(a) + 1])

import os
DB = os.environ.get('LA_LISTA_DB', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'la-lista.db'))
UA = {'User-Agent': 'LaLista-notify/1.0 (avisos wish-list personal; uso personal)'}
T0 = time.time()
BUDGET = 75

TERM_BY_CAT = {
    'Peliculas': 'film', 'Series': 'TV series', 'Anime': 'anime film',
    'Documentales': 'documentary film', 'Cortometrajes': 'short film',
    'Videojuegos': 'video game', 'Libros': 'book', 'Comics': 'comics series',
    'Manga': 'manga', 'Otros': '',
}

def wapi(params):
    if time.time() - T0 > BUDGET:
        raise TimeoutError('presupuesto agotado')
    url = 'https://www.wikidata.org/w/api.php?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                return json.loads(r.read().decode())
        except Exception:
            time.sleep(1 + attempt * 2)
    return None

def find_qid(titulo, anio, cat):
    term = TERM_BY_CAT.get(cat, '')
    variants = []
    if anio:
        variants.append('"%s" %d %s' % (titulo, anio, term))
    variants.append('"%s" %s' % (titulo, term))
    for q in variants:
        d = wapi({'action': 'query', 'list': 'search', 'srsearch': q.strip(), 'srlimit': '5', 'format': 'json'})
        hits = [h['title'] for h in ((d or {}).get('query') or {}).get('search', [])]
        if hits:
            return hits[0]
    return None

def claims_of(qid):
    d = wapi({'action': 'wbgetentities', 'ids': qid, 'props': 'claims', 'format': 'json'})
    return ((d or {}).get('entities') or {}).get(qid, {}).get('claims', {})

def nums(claims, prop):
    out = []
    for c in claims.get(prop, []):
        try:
            out.append(int(c['mainsnak']['datavalue']['value']['amount']))
        except Exception:
            pass
    return out

def years(claims, prop):
    out = []
    for c in claims.get(prop, []):
        try:
            out.append(int(c['mainsnak']['datavalue']['value']['time'][1:5]))
        except Exception:
            pass
    return out

def main():
    con = sqlite3.connect(DB, timeout=30)
    items = con.execute("SELECT id, estado FROM items WHERE estado='En curso' AND lista='La Lista' ORDER BY id").fetchall()
    items = items[:MAX_ITEMS]
    hoy = time.strftime('%Y-%m-%d')
    nuevas = 0
    for iid, _ in items:
        if time.time() - T0 > BUDGET:
            break
        t0 = con.execute("SELECT t.titulo, t.categoria, i.anio FROM item_titles t JOIN items i ON i.id=t.item_id WHERE t.item_id=? ORDER BY t.categoria LIMIT 1", (iid,)).fetchone()
        if not t0:
            continue
        titulo, cat, anio = t0
        qid = find_qid(re.sub(r'\s*\(\d{4}\)\s*$', '', titulo), anio, cat)
        if not qid:
            continue
        cl = claims_of(qid)
        snap = {
            'ep': max(nums(cl, 'P1104'), default=0),
            'sea': max(nums(cl, 'P2473'), default=0),
            'y': max(years(cl, 'P577'), default=0),
        }
        old = con.execute('SELECT hash FROM snapshot_local WHERE item_id=?', (iid,)).fetchone()
        sh = json.dumps(snap, sort_keys=True)
        if old is None:
            if not DRY:
                con.execute('INSERT OR IGNORE INTO snapshot_local(item_id, estado, hash) VALUES(?,?,?)', (iid, 'base', sh))
        elif old[0] != sh:
            try:
                o = json.loads(old[0])
            except Exception:
                o = {}
            diffs = []
            if snap['ep'] and snap['ep'] != o.get('ep'):
                diffs.append('episodios/volumenes %s->%s' % (o.get('ep', '?'), snap['ep']))
            if snap['sea'] and snap['sea'] != o.get('sea'):
                diffs.append('temporadas %s->%s' % (o.get('sea', '?'), snap['sea']))
            if snap['y'] and snap['y'] != o.get('y'):
                diffs.append('fecha %s' % snap['y'])
            if diffs:
                clave = 'nov:%d:%s' % (iid, hashlib.md5(sh.encode()).hexdigest()[:8])
                if not DRY:
                    con.execute('INSERT OR IGNORE INTO notifications(clave, tipo, item_id, titulo, detalle, creado) VALUES(?,?,?,?,?,?)',
                                (clave, 'novedad', iid, titulo, ' · '.join(diffs), hoy))
                    con.execute('UPDATE snapshot_local SET hash=? WHERE item_id=?', (sh, iid))
                nuevas += 1
                print('NOVEDAD', iid, titulo, diffs, flush=True)
        # B) secuelas/spin-offs pendientes del item con fecha ya conocida
        rels = con.execute('SELECT id_rel FROM v_relaciones WHERE id_base=?', (iid,)).fetchall()
        for (rid,) in rels:
            st = con.execute("SELECT estado, anio FROM items WHERE id=?", (rid,)).fetchone()
            if not st or st[0] != 'Pendiente':
                continue
            ya = con.execute('SELECT 1 FROM notifications WHERE clave=?', ('est:%d' % rid,)).fetchone()
            if ya:
                continue
            rt = con.execute('SELECT titulo, categoria FROM item_titles WHERE item_id=? ORDER BY categoria LIMIT 1', (rid,)).fetchone()
            rq = find_qid(re.sub(r'\s*\(\d{4}\)\s*$', '', rt[0]), st[1], rt[1])
            if not rq:
                continue
            ry = max(years(claims_of(rq), 'P577'), default=0)
            if ry and ry <= int(hoy[:4]):
                if not DRY:
                    con.execute('INSERT OR IGNORE INTO notifications(clave, tipo, item_id, titulo, detalle, creado) VALUES(?,?,?,?,?,?)',
                                ('est:%d' % rid, 'estreno', rid, rt[0], 'ya disponible (%d) — relacionada con %s' % (ry, titulo), hoy))
                nuevas += 1
                print('ESTRENO', rid, rt[0], ry, flush=True)
    con.commit()
    total = con.execute("SELECT COUNT(*) FROM notifications WHERE leido=0").fetchone()[0]
    con.close()
    print('nuevas: %d | sin leer: %d' % (nuevas, total))
    if not DRY and nuevas:
        subprocess.run([sys.executable, os.path.join(os.path.dirname(DB), 'sync.py'), 'push'], timeout=180)

if __name__ == '__main__':
    main()
