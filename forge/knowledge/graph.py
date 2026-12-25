"""Engineering knowledge graph in SQLite: documents, requirements, values, equations, results and how they depend on each other."""
from __future__ import annotations
import json, sqlite3
from pathlib import Path


class Graph:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path))
        self.db.executescript("""create table if not exists node(id text primary key,type text,label text,data text);
          create table if not exists edge(src text,dst text,rel text,primary key(src,dst,rel));
          create index if not exists e_dst on edge(dst);""")

    def add(self, id, type, label, **data):
        self.db.execute("insert or replace into node values(?,?,?,?)", (id, type, label, json.dumps(data, default=str)))
        return id

    def link(self, src, dst, rel):
        self.db.execute("insert or ignore into edge values(?,?,?)", (src, dst, rel))

    def _walk(self, start, a, b):
        q = f"""with recursive r(id) as (select ? union select edge.{b} from edge join r on edge.{a}=r.id)
                select node.id,node.type,node.label from node join r on node.id=r.id where node.id<>?"""
        return self.db.execute(q, (start, start)).fetchall()

    def impact(self, id): return self._walk(id, "src", "dst")      # everything that must be redone if `id` changes
    def basis(self, id): return self._walk(id, "dst", "src")       # everything `id` rests on

    def orphans(self):
        """Results with no recorded basis. Should always be empty."""
        return [r[0] for r in self.db.execute("select id from node where type='result' and id not in (select dst from edge)")]

    def counts(self): return dict(self.db.execute("select type,count(*) from node group by type"))
    def save(self): self.db.commit()
