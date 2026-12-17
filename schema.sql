CREATE TABLE item_titles(
  item_id INTEGER NOT NULL REFERENCES items(id),
  categoria TEXT NOT NULL CHECK(categoria IN
    ('Videojuegos','Peliculas','Comics','Libros','Series','Manga','Anime','Documentales','Cortometrajes','Otros')),
  titulo TEXT NOT NULL,
  PRIMARY KEY(item_id, categoria)
);
CREATE TABLE mirror_table(id INTEGER PRIMARY KEY, campo1 TEXT, campo2 TEXT);
CREATE TABLE musica(id INTEGER PRIMARY KEY, titulo TEXT, grupo_autor TEXT);
CREATE TABLE meta(clave TEXT PRIMARY KEY, valor TEXT);
CREATE INDEX idx_tit_titulo ON item_titles(titulo);
CREATE TABLE relations(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  from_id INTEGER NOT NULL REFERENCES items(id),
  to_id INTEGER NOT NULL REFERENCES items(id),
  tipo TEXT NOT NULL CHECK(tipo IN ('secuela','precuela','spin-off','ampliacion',
        'port','remake','adaptacion','edicion','misma-obra')),
  nota TEXT
);
CREATE INDEX idx_rel_from ON relations(from_id);
CREATE INDEX idx_rel_to ON relations(to_id);
CREATE TABLE "items" (
  id INTEGER PRIMARY KEY,
  prioridad TEXT,
  notas TEXT,
  otros TEXT,
  fecha_anadido TEXT NOT NULL DEFAULT (date('now')),
  estado TEXT NOT NULL DEFAULT 'Pendiente' CHECK(estado IN ('Pendiente','En curso','Hecho')),
  fecha_consumido TEXT
, anio INTEGER, autor TEXT, poster TEXT, valoracion INTEGER, resena TEXT, lista TEXT NOT NULL DEFAULT 'La Lista', album TEXT, disponible TEXT, director TEXT);
CREATE INDEX idx_items_prioridad ON items(prioridad);
CREATE INDEX idx_items_estado ON items(estado);
CREATE VIEW v_relaciones AS
SELECT r.id, f.id AS id_base,
  (SELECT MIN(titulo) FROM item_titles WHERE item_id=f.id) AS base,
  r.tipo, t.id AS id_rel,
  (SELECT MIN(titulo) FROM item_titles WHERE item_id=t.id) AS relacionado,
  (SELECT GROUP_CONCAT(categoria, ',') FROM item_titles WHERE item_id=t.id) AS cats_rel,
  r.nota
FROM relations r JOIN items f ON f.id=r.from_id JOIN items t ON t.id=r.to_id
ORDER BY r.id;
CREATE TABLE sagas(
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL UNIQUE,
  nota TEXT
);
CREATE TABLE saga_items(
  saga_id INTEGER NOT NULL REFERENCES sagas(id),
  item_id INTEGER NOT NULL REFERENCES items(id),
  orden INTEGER,
  PRIMARY KEY(saga_id, item_id)
);
CREATE INDEX idx_saga_items_item ON saga_items(item_id);
CREATE TABLE posters(
  item_id INTEGER PRIMARY KEY REFERENCES items(id),
  jpg BLOB NOT NULL
);
CREATE TABLE generos(
  item_id INTEGER NOT NULL REFERENCES items(id),
  genero TEXT NOT NULL,
  origen TEXT,
  PRIMARY KEY(item_id, genero)
);
CREATE TABLE notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  clave TEXT UNIQUE,
  tipo TEXT NOT NULL,
  item_id INTEGER,
  titulo TEXT NOT NULL,
  detalle TEXT,
  creado TEXT NOT NULL,
  leido INTEGER DEFAULT 0
);
CREATE TABLE snapshot_local(
  item_id INTEGER PRIMARY KEY,
  estado TEXT,
  hash TEXT
);
CREATE TABLE "plataformas"(
  item_id INTEGER NOT NULL REFERENCES items(id),
  plataforma TEXT NOT NULL,
  origen TEXT NOT NULL DEFAULT 'nota destilada 17-11', principal INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(item_id, plataforma)
);
CREATE VIEW v_lista AS
SELECT i.id,
  (SELECT GROUP_CONCAT(t.categoria || ': ' || t.titulo, ' | ')
     FROM item_titles t WHERE t.item_id = i.id) AS titulos,
  (SELECT GROUP_CONCAT(plataforma, ' / ') FROM (
     SELECT plataforma FROM plataformas p WHERE p.item_id = i.id
     ORDER BY p.principal DESC,
              CASE WHEN LOWER(p.plataforma) IN ('pc','dos') THEN 0 ELSE 1 END,
              p.plataforma)) AS plataforma,
  i.prioridad, i.anio, i.autor, i.estado, i.fecha_consumido, i.fecha_anadido, i.notas
FROM items i;
CREATE TABLE aliases(
  kind TEXT NOT NULL,
  nombre TEXT NOT NULL COLLATE NOCASE,
  canon TEXT NOT NULL,
  PRIMARY KEY(kind, nombre)
);
CREATE INDEX idx_tit_titulo_nc ON item_titles(titulo COLLATE NOCASE);
CREATE INDEX idx_items_lista_estado ON items(lista, estado);
CREATE INDEX idx_plat_nombre ON plataformas(plataforma COLLATE NOCASE);
CREATE INDEX idx_gen_nombre ON generos(genero COLLATE NOCASE);
CREATE INDEX idx_notif_leido ON notifications(leido, creado DESC);
-- listas de usuario (17-12): la principal 'La Lista' es fija; las demas las crea el usuario.
CREATE TABLE listas(
  nombre TEXT PRIMARY KEY COLLATE NOCASE,
  creada TEXT NOT NULL DEFAULT (datetime('now'))
);
