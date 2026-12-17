#!/usr/bin/env python3
"""
Vigia de passagens: procura passagens baratas saindo de Guarulhos (GRU)
e Congonhas (CGH) para qualquer destino e manda um push no celular
(app ntfy) quando encontra um preço bem abaixo do normal da rota.

Fonte dos preços: Aviasales Data API (Travelpayouts), gratuita.
Roda de hora em hora pelo GitHub Actions (ver .github/workflows/vigia.yml).

Uso:
  python vigia.py            -> rodada normal (busca, compara, avisa)
  python vigia.py --teste    -> só manda uma notificação de teste
  python vigia.py --simular  -> busca e mostra os alertas, sem enviar
"""

import argparse
import gzip
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
DADOS = RAIZ / "data"
API = "https://api.travelpayouts.com"
FUSO_SP = timezone(timedelta(hours=-3))

NOMES_ORIGEM = {"GRU": "Guarulhos", "CGH": "Congonhas", "VCP": "Viracopos"}
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun",
         "jul", "ago", "set", "out", "nov", "dez"]


# ---------------------------------------------------------------- utilidades

def carregar_json(caminho, padrao):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def salvar_json(caminho, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(
        json.dumps(dados, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )


def http_json(url, params=None, token=None, tentativas=3):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    cabecalhos = {"Accept-Encoding": "gzip", "User-Agent": "vigia-passagens/1.0"}
    if token:
        cabecalhos["X-Access-Token"] = token
    for tentativa in range(tentativas):
        try:
            req = urllib.request.Request(url, headers=cabecalhos)
            with urllib.request.urlopen(req, timeout=30) as resp:
                corpo = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    corpo = gzip.decompress(corpo)
                return json.loads(corpo)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and tentativa < tentativas - 1:
                time.sleep(5 * (tentativa + 1))
                continue
            print(f"  ! HTTP {e.code} em {url.split('?')[0]}", file=sys.stderr)
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if tentativa < tentativas - 1:
                time.sleep(3)
                continue
            print(f"  ! falha em {url.split('?')[0]}: {e}", file=sys.stderr)
            return None
    return None


def parse_data(texto):
    if not texto:
        return None
    try:
        return date.fromisoformat(str(texto)[:10])
    except ValueError:
        return None


def reais(valor):
    return "R$ " + f"{valor:,.0f}".replace(",", ".")


def data_curta(d):
    return f"{DIAS_SEMANA[d.weekday()]}, {d.day:02d}/{MESES[d.month - 1]}"


def duracao(minutos):
    if not minutos:
        return ""
    return f"{int(minutos) // 60}h{int(minutos) % 60:02d}"


def escalas_txt(n):
    if n is None:
        return ""
    return "direto" if n == 0 else f"{n} escala" + ("s" if n > 1 else "")


# ------------------------------------------------------- nomes de cidades/cias

def nomes_referencia():
    cidades = carregar_json(DADOS / "cidades.json", None)
    if not cidades:
        cidades = {}
        bruto = http_json(f"{API}/data/pt/cities.json") or http_json(f"{API}/data/en/cities.json") or []
        for c in bruto:
            trad = c.get("name_translations") or {}
            nome = trad.get("pt") or c.get("name") or trad.get("en")
            if c.get("code") and nome:
                cidades[c["code"]] = nome
        if cidades:
            salvar_json(DADOS / "cidades.json", cidades)

    cias = carregar_json(DADOS / "companhias.json", None)
    if not cias:
        cias = {}
        bruto = http_json(f"{API}/data/en/airlines.json") or []
        for a in bruto:
            trad = a.get("name_translations") or {}
            nome = a.get("name") or trad.get("en")
            if a.get("code") and nome:
                cias[a["code"]] = nome
        if cias:
            salvar_json(DADOS / "companhias.json", cias)
    return cidades, cias


# ------------------------------------------------------------------- busca

def proximos_meses(hoje, quantos):
    ano, mes, saida = hoje.year, hoje.month, []
    for _ in range(quantos):
        saida.append(f"{ano:04d}-{mes:02d}")
        mes += 1
        if mes > 12:
            mes, ano = 1, ano + 1
    return saida


def normalizar(item, origem, tipo, fonte):
    try:
        preco = float(item.get("price") or item.get("value"))
    except (TypeError, ValueError):
        return None
    destino = item.get("destination")
    ida = item.get("departure_at") or item.get("depart_date")
    if not destino or not ida or preco <= 0:
        return None
    aero_origem = item.get("origin_airport") or origem
    if aero_origem != origem:
        return None
    return {
        "origem": origem,
        "destino": destino,
        "aeroporto_destino": item.get("destination_airport") or destino,
        "tipo": tipo,
        "preco": preco,
        "cia": item.get("airline"),
        "voo": item.get("flight_number"),
        "ida": ida,
        "volta": item.get("return_at") or item.get("return_date") or None,
        "escalas": item.get("transfers", item.get("number_of_changes")),
        "escalas_volta": item.get("return_transfers"),
        "duracao_ida": item.get("duration_to") or item.get("duration"),
        "link": item.get("link"),
        "fonte": fonte,
    }


def buscar_ofertas(cfg, token, hoje):
    ofertas, chamadas_ok = [], 0
    one_way = {"ida_e_volta": "false", "so_ida": "true"}
    for origem in cfg["origens"]:
        for tipo in cfg["tipos"]:
            for mes in proximos_meses(hoje, cfg["meses_a_frente"]):
                resp = http_json(f"{API}/aviasales/v3/prices_for_dates", {
                    "origin": origem,
                    "departure_at": mes,
                    "one_way": one_way[tipo],
                    "direct": "false",
                    "sorting": "price",
                    "unique": "false",
                    "limit": 1000,
                    "currency": cfg["moeda"],
                    "market": cfg["mercado"],
                }, token)
                time.sleep(0.4)
                if resp and resp.get("success"):
                    chamadas_ok += 1
                    for item in resp.get("data") or []:
                        o = normalizar(item, origem, tipo, "calendario")
                        if o:
                            ofertas.append(o)

        if cfg.get("usar_ofertas_especiais", True):
            resp = http_json(f"{API}/aviasales/v3/get_special_offers", {
                "origin": origem,
                "currency": cfg["moeda"],
                "market": cfg["mercado"],
                "locale": "pt",
            }, token)
            if resp and resp.get("success"):
                chamadas_ok += 1
                for item in resp.get("data") or []:
                    tipo = "ida_e_volta" if item.get("return_at") else "so_ida"
                    if tipo in cfg["tipos"]:
                        o = normalizar(item, origem, tipo, "oferta_especial")
                        if o:
                            ofertas.append(o)
    return ofertas, chamadas_ok


def passa_filtros(o, cfg, hoje):
    d_ida = parse_data(o["ida"])
    if d_ida is None or (d_ida - hoje).days < cfg["antecedencia_minima_dias"]:
        return False
    for n in (o["escalas"], o["escalas_volta"]):
        if n is not None and n > cfg["max_escalas"]:
            return False
    if o["destino"] in cfg.get("destinos_ignorados", []):
        return False
    if o["tipo"] == "ida_e_volta":
        d_volta = parse_data(o["volta"])
        if d_volta is None:
            return False
        noites = (d_volta - d_ida).days
        if not cfg["estadia_min_dias"] <= noites <= cfg["estadia_max_dias"]:
            return False
    return True


# ------------------------------------------------------------ comparação

def preco_normal(chave, historico, por_mes, hoje_txt, cfg):
    dias = [p for d, p in historico.get(chave, {}).items() if d != hoje_txt]
    if len(dias) >= cfg["min_dias_historico"]:
        return statistics.median(dias), "historico"
    meses = list(por_mes.get(chave, {}).values())
    if len(meses) >= cfg["min_meses_comparacao"]:
        return statistics.median(meses), "outros_meses"
    return None, None


# ------------------------------------------------------------ notificação

def notificar(topico, titulo, mensagem, link=None, acoes=None, prioridade=4, tags=None):
    servidor = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    payload = {
        "topic": topico,
        "title": titulo,
        "message": mensagem,
        "priority": prioridade,
        "tags": tags or ["airplane"],
    }
    if link:
        payload["click"] = link
    if acoes:
        payload["actions"] = acoes
    req = urllib.request.Request(
        servidor,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20):
            return True
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"  ! não consegui enviar a notificação: {e}", file=sys.stderr)
        return False


def link_aviasales(link):
    if not link:
        return None
    if not link.startswith("/"):
        link = "/" + link
    if link.startswith("/search"):
        return "https://www.aviasales.com" + link
    return "https://www.aviasales.com/search" + link


def link_google(o):
    ida = str(o["ida"])[:10]
    if o["tipo"] == "ida_e_volta" and o["volta"]:
        q = f"Flights from {o['origem']} to {o['destino']} on {ida} through {str(o['volta'])[:10]}"
    else:
        q = f"One way flights from {o['origem']} to {o['destino']} on {ida}"
    return "https://www.google.com/travel/flights?" + urllib.parse.urlencode(
        {"q": q, "hl": "pt-BR", "curr": "BRL"})


def montar_alerta(o, normal, base, queda, cidades, cias):
    destino = cidades.get(o["destino"], o["destino"])
    origem = NOMES_ORIGEM.get(o["origem"], o["origem"])
    d_ida = parse_data(o["ida"])
    titulo = f"{destino} por {reais(o['preco'])} saindo de {origem}"

    if o["tipo"] == "ida_e_volta":
        d_volta = parse_data(o["volta"])
        noites = (d_volta - d_ida).days
        linha_datas = f"Ida {data_curta(d_ida)}, volta {data_curta(d_volta)} ({noites} noites)"
    else:
        linha_datas = f"Só ida, {data_curta(d_ida)}"

    comparacao = "do normal da rota" if base == "historico" else "dos outros meses"
    linha_preco = f"{round(queda * 100)}% abaixo {comparacao} (costuma {reais(normal)})"

    detalhes = [cias.get(o["cia"], o["cia"] or "")]
    if o["cia"] and o["voo"]:
        detalhes.append(f"{o['cia']}{o['voo']}")
    detalhes.append(escalas_txt(o["escalas"]))
    detalhes.append(duracao(o["duracao_ida"]))
    linha_voo = " · ".join(x for x in detalhes if x)

    mensagem = "\n".join(x for x in (linha_datas, linha_preco, linha_voo) if x)
    mensagem += "\nPreço visto por outros viajantes nas últimas 48h, confira antes de comprar."

    acoes = [{"action": "view", "label": "Google Flights", "url": link_google(o)}]
    prioridade = 5 if queda >= 0.5 else 4
    tags = ["airplane", "rotating_light"] if queda >= 0.5 else ["airplane"]
    return titulo, mensagem, link_aviasales(o["link"]) or link_google(o), acoes, prioridade, tags


# ------------------------------------------------------------------ rodada

def rodada(cfg, token, topico, simular):
    agora = datetime.now(FUSO_SP)
    hoje = agora.date()
    hoje_txt = hoje.isoformat()

    ofertas, chamadas_ok = buscar_ofertas(cfg, token, hoje)
    if chamadas_ok == 0:
        print("Nenhuma chamada à API deu certo. Confira o TRAVELPAYOUTS_TOKEN.", file=sys.stderr)
        return 1

    validas = [o for o in ofertas if passa_filtros(o, cfg, hoje)]

    melhores, por_mes = {}, {}
    for o in validas:
        chave = f"{o['origem']}-{o['destino']}-{o['tipo']}"
        if chave not in melhores or o["preco"] < melhores[chave]["preco"]:
            melhores[chave] = o
        mes = str(o["ida"])[:7]
        atual = por_mes.setdefault(chave, {}).get(mes)
        if atual is None or o["preco"] < atual:
            por_mes[chave][mes] = o["preco"]

    historico = carregar_json(DADOS / "historico.json", {})
    alertas = carregar_json(DADOS / "alertas.json", {})

    candidatos = []
    for chave, o in melhores.items():
        normal, base = preco_normal(chave, historico, por_mes, hoje_txt, cfg)
        if not normal:
            continue
        queda = 1 - o["preco"] / normal
        limite = cfg["desconto_minimo"] if base == "historico" else cfg["desconto_minimo_sem_historico"]
        if queda < limite:
            continue
        anterior = alertas.get(chave)
        if anterior:
            idade = agora - datetime.fromisoformat(anterior["quando"])
            caiu_mais = o["preco"] <= anterior["preco"] * (1 - cfg["nova_queda_para_realertar"])
            if not caiu_mais and idade < timedelta(days=cfg["realertar_apos_dias"]):
                continue
        candidatos.append((queda, chave, o, normal, base))

    # Um aviso por destino por rodada (o de maior desconto, entre GRU/CGH e ida/ida e volta).
    candidatos.sort(key=lambda c: c[0], reverse=True)
    vistos, unicos = set(), []
    for c in candidatos:
        if c[2]["destino"] not in vistos:
            vistos.add(c[2]["destino"])
            unicos.append(c)
    unicos = unicos[: cfg["max_alertas_por_rodada"]]

    cidades, cias = nomes_referencia() if unicos else ({}, {})
    enviados = 0
    for queda, chave, o, normal, base in unicos:
        titulo, msg, link, acoes, prio, tags = montar_alerta(o, normal, base, queda, cidades, cias)
        print(f"\n>>> {titulo}\n{msg}\n{link}")
        if simular:
            continue
        if notificar(topico, titulo, msg, link, acoes, prio, tags):
            enviados += 1
            alertas[chave] = {"preco": o["preco"], "ida": o["ida"], "quando": agora.isoformat()}

    # Atualiza o histórico com o menor preço do dia de cada rota.
    limite_hist = (hoje - timedelta(days=cfg["janela_historico_dias"])).isoformat()
    for chave, o in melhores.items():
        dias = historico.setdefault(chave, {})
        dias[hoje_txt] = min(dias.get(hoje_txt, o["preco"]), o["preco"])
    for chave in list(historico):
        historico[chave] = {d: p for d, p in historico[chave].items() if d >= limite_hist}
        if not historico[chave]:
            del historico[chave]

    limite_alerta = agora - timedelta(days=30)
    alertas = {k: v for k, v in alertas.items()
               if datetime.fromisoformat(v["quando"]) >= limite_alerta}

    if not simular:
        salvar_json(DADOS / "historico.json", historico)
        salvar_json(DADOS / "alertas.json", alertas)

    print(f"\n{len(ofertas)} preços lidos, {len(validas)} dentro dos filtros, "
          f"{len(melhores)} rotas, {len(unicos)} ofertas boas, {enviados} notificações enviadas.")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--teste", action="store_true", help="só envia uma notificação de teste")
    ap.add_argument("--simular", action="store_true", help="busca e mostra, sem enviar nem salvar")
    args = ap.parse_args()

    cfg = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
    token = os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip()
    topico = os.environ.get("NTFY_TOPIC", "").strip()

    if not topico and not args.simular:
        print("Falta o NTFY_TOPIC.", file=sys.stderr)
        return 1

    if args.teste:
        ok = notificar(topico, "Vigia de passagens ligado",
                       "Se chegou aqui, as notificações estão funcionando.")
        print("Teste enviado." if ok else "Teste falhou.")
        return 0 if ok else 1

    if not token:
        print("Falta o TRAVELPAYOUTS_TOKEN.", file=sys.stderr)
        return 1

    return rodada(cfg, token, topico, args.simular)


if __name__ == "__main__":
    sys.exit(main())
