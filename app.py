# -*- coding: utf-8 -*-
"""Backend Flask — Árvore de fluxo interativa (caminhos mais comuns).

Versão AUTÔNOMA: lê direto o ``processos_consolidados.json`` (gerado por
``processar_processos.py``) e monta a árvore sozinho.
"""
import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
PROJ_DIR = BASE_DIR.parent
NOME_JSON = "processos_consolidados.json"
CONCLUSAO = "Conclusão"
MAX_GATILHOS = 8

app = Flask(__name__, static_folder=None)


@app.after_request
def _sem_cache(resp):
    if request.path == "/" or request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp


def achar_json():
    candidatos = []
    if len(sys.argv) > 1:
        candidatos.append(Path(sys.argv[1]))
    if os.environ.get("PROCESSOS_JSON"):
        candidatos.append(Path(os.environ["PROCESSOS_JSON"]))
    candidatos += [PROJ_DIR / NOME_JSON, BASE_DIR / NOME_JSON, Path.cwd() / NOME_JSON]
    for c in candidatos:
        if c.is_file():
            return c
    raise FileNotFoundError(
        f"Não achei {NOME_JSON}. Procurei em: "
        + " | ".join(str(c) for c in candidatos))


def _data(s):
    return datetime.strptime(s, "%d/%m/%Y").toordinal()


def montar_trilha(movimentacoes):
    eventos = []
    for dia, lista in (movimentacoes or {}).items():
        try:
            d = _data(dia)
        except (ValueError, TypeError):
            continue
        for item in reversed(lista or []):
            nome = (item[0] if item else "") or ""
            nome = " ".join(str(nome).split())
            if nome:
                eventos.append((d, nome))
    eventos.sort(key=lambda e: e[0])

    trilha = []
    for d, nome in eventos:
        if trilha and trilha[-1][0] == nome:
            continue
        trilha.append((nome, d))
    return trilha


class No:
    __slots__ = ("nome", "n", "fim", "dsum", "dcnt", "filhos")

    def __init__(self, nome):
        self.nome = nome
        self.n = 0
        self.fim = 0
        self.dsum = 0
        self.dcnt = 0
        self.filhos = {}


class ArvoreAssunto:
    def __init__(self, trilhas):
        self.total = len(trilhas)
        self.media_pos = (sum(len(t) for t in trilhas) / self.total) if self.total else 0
        self.raiz = No("Início do processo")
        for t in trilhas:
            self._inserir(t)
        self.tempo, self.gatilhos = self._conclusao(trilhas)

    def _inserir(self, trilha):
        no = self.raiz
        no.n += 1
        prev = None
        for nome, dia in trilha:
            filho = no.filhos.get(nome)
            if filho is None:
                filho = no.filhos[nome] = No(nome)
            filho.n += 1
            if prev is not None:
                filho.dsum += dia - prev
                filho.dcnt += 1
            prev = dia
            no = filho
        no.fim += 1

    @staticmethod
    def _conclusao(trilhas):
        tempos = []
        gat = {}
        for t in trilhas:
            idx = next((i for i, (nome, _) in enumerate(t) if nome == CONCLUSAO), None)
            if not idx:
                continue
            tempos.append(t[idx][1] - t[0][1])
            nome_g = t[idx - 1][0]
            g = gat.setdefault(nome_g, [0, 0, 0])
            g[0] += 1
            g[1] += t[idx][1] - t[idx - 1][1]
            g[2] += idx
        tempo = {"media": round(sum(tempos) / len(tempos), 1), "n": len(tempos)} \
            if tempos else {"media": None, "n": 0}
        gatilhos = [{"movimento": nome, "n": n, "dias": s / n, "prof": p / n}
                    for nome, (n, s, p) in gat.items()]
        gatilhos.sort(key=lambda g: (-g["n"], g["movimento"]))
        return tempo, gatilhos[:MAX_GATILHOS]


_LOCK = threading.Lock()
_DADOS = {"por_assunto": None, "ranking": None, "lidos": 0, "erros": 0,
          "arvores": {}, "arquivo": None}


def _normalizar_assunto(a):
    return " ".join(str(a or "").split()) or "Não especificado"


def carregar_dados(forcar=False):
    with _LOCK:
        if _DADOS["por_assunto"] is not None and not forcar:
            return _DADOS

        arquivo = achar_json()
        bruto = json.loads(arquivo.read_text(encoding="utf-8"))

        por_assunto, lidos, erros = {}, 0, 0
        vistos = {}
        for assunto_bruto, processos in bruto.items():
            assunto = _normalizar_assunto(assunto_bruto)
            lista = por_assunto.setdefault(assunto, [])
            for p in processos:
                trilha = montar_trilha(p.get("movimentacoes"))
                if not trilha:
                    erros += 1
                    continue
                chave = (assunto, p.get("num_processo"))
                if p.get("num_processo") and chave in vistos:
                    i = vistos[chave]
                    if len(trilha) > len(lista[i]):
                        lista[i] = trilha
                    continue
                vistos[chave] = len(lista)
                lista.append(trilha)
                lidos += 1
        por_assunto = {a: t for a, t in por_assunto.items() if t}

        ranking = sorted(((a, len(t)) for a, t in por_assunto.items()),
                         key=lambda kv: (-kv[1], kv[0].casefold()))
        _DADOS.update(por_assunto=por_assunto, ranking=ranking, lidos=lidos,
                      erros=erros, arvores={}, arquivo=str(arquivo))
        return _DADOS


def arvore_do_assunto(assunto):
    d = carregar_dados()
    with _LOCK:
        if assunto not in _DADOS["arvores"]:
            _DADOS["arvores"][assunto] = ArvoreAssunto(d["por_assunto"][assunto])
        return _DADOS["arvores"][assunto]


def montar_payload(assunto, arv, min_n, max_depth):
    total = arv.total

    def pct(v):
        return round(100.0 * v / total, 1) if total else 0.0

    def fmt_prob(p):
        return f"{p:.0f}%" if abs(p - round(p)) < 0.05 else f"{p:.1f}%"

    nos, arestas = [], []
    filhos_ids = {}

    def particionar(no):
        filhos = sorted(no.filhos.values(), key=lambda c: (-c.n, c.nome))
        return ([c for c in filhos if c.n >= min_n], [c for c in filhos if c.n < min_n])

    def rotulo_outros(k):
        return f"Outros ({k} rota{'s' if k != 1 else ''} rara{'s' if k != 1 else ''})"

    def dias_medio(c):
        return round(c.dsum / c.dcnt, 1) if c.dcnt else None

    def emitir(no, prof, pai_id, peso_aresta, dias_aresta, outros=False, extra=None):
        nid = len(nos)
        grandes, raros = ([], []) if outros else particionar(no)
        truncado = bool(max_depth) and prof >= max_depth and bool(no.filhos)
        n_no = no.n
        p_saida = ((n_no - no.fim) / n_no) if n_no else 0.0
        nodo = {
            "id": nid,
            "label": no.nome if not outros else extra,
            "n": n_no, "pct": pct(n_no), "depth": prof,
            "conclusao": (no.nome == CONCLUSAO) and prof > 0 and not outros,
            "desfecho": (prof > 0 and not outros and not truncado and n_no > 0
                         and no.fim / n_no >= 0.5),
            "outros": outros, "truncado": truncado,
            "p_saida": round(p_saida, 4),
            "p_parada": round(max(0.0, 1.0 - p_saida), 4),
            "rotas_seguintes": [],
        }
        nos.append(nodo)
        if pai_id is not None:
            arestas.append({"from": pai_id, "to": nid, "peso": peso_aresta,
                            "dias": dias_aresta})
            if not outros:
                filhos_ids.setdefault(pai_id, []).append(nid)

        if outros:
            return nid

        rotas = [{"destino_id": None, "destino_label": c.nome, "peso": c.n,
                  "dias": dias_medio(c), "_c": c} for c in grandes]
        if raros:
            rotas.append({"destino_id": None, "destino_label": rotulo_outros(len(raros)),
                          "peso": sum(c.n for c in raros),
                          "dias": _dias_agregado(raros), "_c": None})
        nodo["_rotas"] = rotas

        if truncado:
            return nid
        ids = {}
        for c in grandes:
            ids[id(c)] = emitir(c, prof + 1, nid, c.n, dias_medio(c))
        if raros:
            oid = emitir(_agregar(raros), prof + 1, nid, sum(c.n for c in raros),
                         _dias_agregado(raros), outros=True,
                         extra=rotulo_outros(len(raros)))
            ids["outros"] = oid
        for r in rotas:
            r["destino_id"] = ids.get(id(r["_c"]) if r["_c"] else "outros")
        return nid

    def _dias_agregado(lista):
        s = sum(c.dsum for c in lista)
        k = sum(c.dcnt for c in lista)
        return round(s / k, 1) if k else None

    def _agregar(lista):
        a = No("Outros")
        a.n = sum(c.n for c in lista)
        a.fim = sum(c.fim for c in lista)
        return a

    emitir(arv.raiz, 0, None, None, None)

    dominantes, nid = set(), 0
    while filhos_ids.get(nid):
        nxt = max(filhos_ids[nid], key=lambda f: nos[f]["n"])
        dominantes.add((nid, nxt))
        nid = nxt

    prob_entrada = {}
    for e in arestas:
        n_u = nos[e["from"]]["n"] or 0
        e["prob"] = min(1.0, max(0.0, (e["peso"] / n_u) if n_u else 0.0))
        prob_entrada[e["to"]] = e["prob"]

    for nodo in nos:
        pe = prob_entrada.get(nodo["id"], 1.0 if nodo["depth"] == 0 else 0.0)
        nodo["prob_entrada"] = round(pe, 4)
        nodo["prob_entrada_label"] = fmt_prob(100.0 * pe)
        rotas = nodo.pop("_rotas", [])
        n_u = nodo["n"] or 0
        nodo["rotas_seguintes"] = [{
            "destino_id": r["destino_id"],
            "destino_label": r["destino_label"],
            "peso": r["peso"],
            "prob": round(r["peso"] / n_u, 4) if n_u else 0.0,
            "prob_pct": round(100.0 * r["peso"] / n_u, 1) if n_u else 0.0,
            "dias": r["dias"],
            "gatilho": r["destino_label"] == CONCLUSAO,
        } for r in rotas]

    arestas_json = []
    for e in arestas:
        v = nos[e["to"]]
        arestas_json.append({
            "from": e["from"], "to": e["to"],
            "peso": e["peso"], "pct": pct(e["peso"]),
            "prob": round(e["prob"], 4),
            "prob_pct": round(100.0 * e["prob"], 1),
            "prob_label": fmt_prob(100.0 * e["prob"]),
            "p_parada": nos[e["from"]]["p_parada"],
            "dias": e["dias"],
            "dominante": (e["from"], e["to"]) in dominantes,
            "gatilho": bool(v["conclusao"]),
        })

    prof_max_absoluta = max(n["depth"] for n in nos) if nos else 0

    return {
        "assunto": assunto, "total": total,
        "profundidade_max": prof_max_absoluta,
        "media_pos": round(arv.media_pos, 1),
        "tempo": arv.tempo if arv.tempo["n"] else None,
        "gatilhos": arv.gatilhos,
        "modelo": "markov-1",
        "nodes": nos, "edges": arestas_json,
    }


@app.get("/")
def raiz():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/api/assuntos")
def api_assuntos():
    try:
        d = carregar_dados()
    except Exception as e:
        return jsonify({"erro": str(e)}), 500
    return jsonify({
        "lidos": d["lidos"],
        "erros": d["erros"],
        "assuntos": [{"assunto": a, "processos": n} for a, n in d["ranking"]],
    })


@app.get("/api/arvore")
def api_arvore():
    assunto = (request.args.get("assunto") or "").strip()
    try:
        min_n = max(1, int(request.args.get("min_n", 2)))
        max_depth = int(request.args.get("max_depth", 0)) or None
    except ValueError:
        return jsonify({"erro": "min_n/max_depth devem ser números"}), 400

    try:
        d = carregar_dados()
    except Exception as e:
        return jsonify({"erro": str(e)}), 500
    if not assunto:
        if not d["ranking"]:
            return jsonify({"erro": "Nenhum processo encontrado"}), 404
        assunto = d["ranking"][0][0]
    assunto = _normalizar_assunto(assunto)
    if assunto not in d["por_assunto"]:
        return jsonify({"erro": f"Assunto não encontrado: {assunto}"}), 404

    return jsonify(montar_payload(assunto, arvore_do_assunto(assunto), min_n, max_depth))


@app.post("/api/recarregar")
def api_recarregar():
    try:
        d = carregar_dados(forcar=True)
    except Exception as e:
        return jsonify({"erro": str(e)}), 500
    return jsonify({"ok": True, "assuntos": len(d["ranking"])})


if __name__ == "__main__":
    print("[app] Lendo o JSON...")
    d = carregar_dados()
    print(f"[app] Arquivo: {d['arquivo']}")
    print(f"[app] {d['lidos']} processos | {len(d['ranking'])} assuntos"
          f" | {d['erros']} ignorados (sem movimentações)")
    print("[app] Abra http://localhost:5005")
    app.run(host="127.0.0.1", port=5005, debug=False)