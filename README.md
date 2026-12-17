# La Lista

Tu lista de deseos multimedia: videojuegos, películas, series, libros, cómics,
manga, anime, documentales, cortometrajes y música. Una base SQLite, una API
FastAPI y una PWA — sin cuentas, sin nube, sin dependencias externas: tus datos
viven donde tú decidas.

## Qué hace

- **Listas propias**: la principal **La Lista** es fija; crea tantas listas como quieras
  (selector de lista → botón +, o Ajustes → Listas) y añade cada entrada a la suya.
- **Alta rápida** con título, categoría (una o varias por obra), prioridad, año,
  autor/director, plataformas y géneros con vocabulario reutilizable.
- **Estado por entrada**: Pendiente → En curso → Hecho (con fecha automática y
  reseña/valoración al consumirla). Tachado visual y filtros por todo.
- **Relaciones entre obras**: adaptaciones, secuelas, ports, remakes, sagas…
  con vista de "familias" (la misma obra en libro + película + anime).
- **Anti-duplicados difusos**: avisa si «X (título invertido)» ya existe; los
  números de secuela no cuentan como duplicado.
- **Buscador de portadas multi-fuente** (estilo biblioteca): ScreenScraper,
  TMDB, IGDB, Wikimedia, OpenLibrary, subida de archivo propio o URL, y
  portada automática al crear si hay un candidato claro.
- **Copias de seguridad** a cualquier carpeta/disco desde el menú de ajustes.
- **Sincronización por USB de red** (patrón ping-pong con merge a 3 bandas:
  árbitro = el pendrive del router) pensada para varios PCs y móviles de
  confianza. Opcional: si no tienes router con USB, simplemente usa un
  directorio compartido o una sola máquina.

## Requisitos

Python 3.11+ con:

```bash
pip install fastapi uvicorn pillow
```

## Arranque

```bash
# 1) crear la base vacia (una vez)
python -c "import sqlite3; sqlite3.connect('la-lista.db').executescript(open('schema.sql', encoding='utf-8').read())"

# 2) servir
python -m uvicorn app.app:app --app-dir app --host 127.0.0.1 --port 8802
```

Abre <http://127.0.0.1:8802/> — es una PWA instalable. Para exponerla en tu
LAN: `--host 0.0.0.0` (y pon `LA_LISTA_TOKEN` si hay redes que no controlas).

## Configuración (variables de entorno, todas opcionales)

| Variable | Para qué |
|---|---|
| `LA_LISTA_DB` | Ruta de la base SQLite (por defecto `la-lista.db` junto al proyecto) |
| `LA_LISTA_TOKEN` | Token de API (cabecera `X-LaLista-Token`); vacío = sin auth |
| `LA_LISTA_USB` | Carpeta compartida árbitro para `sync.py` (UNC o ruta local) |
| `LA_LISTA_SMB_CRED` | Fichero `usuario:contraseña` para montar el share (si usas sync USB) |
| `LA_LISTA_PULL=1` | Solo en el servidor: vigía que refresca la copia servida cuando el árbitro cambia |
| `LA_LISTA_SS_ID` / `LA_LISTA_SS_PASS` | Credenciales de desarrollador ScreenScraper (registro gratuito) |
| `LA_LISTA_BACKUP` | Destino por defecto del menú de copias |

### Claves de proveedores (BYOK)

TMDB e IGDB requieren **tus propias claves** (gratuitas para uso personal):
regístrate en <https://www.themoviedb.org/settings/api> y
<https://api.igdb.com/>, y pégalas en la app: ficha de una entrada →
🖼 *Portada* → *Tus claves de proveedor*. Se guardan solo en tu servidor
(`providers.json`, nunca viajan con la sync ni se suben a ningún sitio).

## Estructura

```
app/app.py            API FastAPI + PWA (HTML/CSS/JS vanilla en app/static)
app/static/           interfaz web (service worker con cache shell)
schema.sql            esquema SQLite (base inicial vacia)
sync.py               ping-pong con el arbitro USB (merge 3 bandas, checkpoint WAL)
notify.py             motor de novedades (Wikidata: estrenos/continuations)
lista_app.py          lanzador de ventana en PC (sync + servidor embebido + ventana)
lista_client.py       cliente PC contra un servidor remoto (LAN/VPN)
```

## Licencias y contenido

- Código: MIT.
- **Las carátulas/pósters no son redistribuibles**: las imágenes de
  ScreenScraper/TMDB/IGDB/Wikimedia son copyright de sus distribuidoras y cada
  usuario debe descargarlas bajo su uso personal (la app las guarda en tu
  base, no en el repositorio).
- Los datos que creas son solo tuyos: esta app no envía nada a ningún sitio
  salvo las búsquedas de metadatos que tú actives.

## Hoja de ruta

- App Android (Cordova/Capacitor) sincronizada con el mismo formato de base.
- Integraciones opcionales por API (p. ej. captura exprés desde tu propio bot).
- Export/import (CSV/JSON).
