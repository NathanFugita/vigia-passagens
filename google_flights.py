"""Vigia de preço ao vivo no Google Flights (via SerpApi).

Faz o "explorar" saindo de Guarulhos e Congonhas, guarda o preço de cada
destino e, quando um preço cai muito abaixo do normal, confirma a rota exata
(com a faixa de preço típica do Google) e checa o preço pra 2 pessoas.
"""

import os
import statistics
from datetime import datetime, timedelta

import comum
from comum import reais, sem_acento, data_curta, duracao

ARQUIVO = "google.json"
API = "https://serpapi.com/search.json"
CLASSES = {"economica": 1, "executiva": 3}


def _chave():
    return os.environ.get("SERPAPI_KEY", "").strip()


def _base(cfg):
    g = cfg["google_flights"]
    return {"api_key": _chave(), "currency": "BRL", "hl": "pt-BR", "gl": "br",
            "departure_id": ",".join(g["aeroportos"])}


def conta():
    """Buscas restantes no plano (não gasta busca)."""
    st, dados, erro = comum.baixar_json("https://serpapi.com/account.json", {"api_key": _chave()})
    if dados and "total_searches_left" in dados:
        return dados
    return None


def explorar(cfg, classe, area):
    p = _base(cfg)
    p.update(engine="google_travel_explore", travel_class=CLASSES[classe],
             travel_duration=cfg["google_flights"]["duracao_viagem"])
    if cfg["google_flights"]["max_escalas"] == 0:
        p["stops"] = 1
    elif cfg["google_flights"]["max_escalas"] == 1:
        p["stops"] = 2
    if area.get("id"):
        p["arrival_area_id"] = area["id"]
    st, dados, erro = comum.baixar_json(API, p)
    if not dados or dados.get("error"):
        return None, (dados or {}).get("error") or erro or f"HTTP {st}"
    return dados.get("destinations") or [], None


def rota(cfg, classe, destino, ida, volta, adultos):
    p = _base(cfg)
    p.update(engine="google_flights", arrival_id=destino, outbound_date=ida,
             return_date=volta, type=1, travel_class=CLASSES[classe], adults=adultos)
    st, dados, erro = comum.baixar_json(API, p)
    if not dados or dados.get("error"):
        return None
    voos = (dados.get("best_flights") or []) + (dados.get("other_flights") or [])
    voos = [v for v in voos if isinstance(v.get("price"), (int, float))]
    melhor = min(voos, key=lambda v: v["price"]) if voos else None
    return {"preco": melhor["price"] if melhor else None, "voo": melhor,
            "insights": dados.get("price_insights") or {},
            "url": (dados.get("search_metadata") or {}).get("google_flights_url")}


def texto_duas_pessoas(p1, p2):
    if not p2:
        return "Pra 2 pessoas: não encontrei 2 lugares nessa busca, pode ter só 1 assento nesse preço."
    r = p2 / p1
    if r <= 1.12:      # Google devolveu preço por pessoa, e é o mesmo
        return f"Pra 2 pessoas: mesmo preço, {reais(p2 * 2)} no total."
    if 1.85 <= r <= 2.2:  # preço total, igual a 2x
        return f"Pra 2 pessoas: mesmo preço, {reais(p2)} no total."
    total = p2 if r > 2.2 else p2 * 2
    return f"Pra 2 pessoas o preço sobe: {reais(total)} no total. Nesse valor pode ter só 1 assento."


def _mediana_anterior(obs):
    precos = [p for _, p in obs]
    return statistics.median(precos) if len(precos) >= 1 else None


def rodar(cfg, simular=False, salvar=True, forcar=None):
    g = cfg["google_flights"]
    estado = comum.carregar(ARQUIVO, {"historico": {}, "avisos": {}, "precos_dinheiro": {},
                                      "ultima": {}, "rotacao": {}, "uso": {}})
    if not _chave():
        print("Google Flights: sem SERPAPI_KEY, pulando.")
        return estado.get("precos_dinheiro", {})

    agora = comum.agora()
    mes = agora.strftime("%Y-%m")
    usadas_local = estado["uso"].get(mes, 0)
    info_conta = None if simular else conta()
    restantes = info_conta["total_searches_left"] if info_conta else g["limite_mensal"] - usadas_local

    tarefas = []
    ult_eco = estado["ultima"].get("economica")
    if forcar == "economica" or not ult_eco or \
            agora - datetime.fromisoformat(ult_eco) >= timedelta(hours=g["intervalo_economica_horas"], minutes=-5):
        tarefas.append("economica")
    ult_exe = estado["ultima"].get("executiva", "")
    if forcar == "executiva" or (g["buscar_executiva"] and ult_exe[:10] != agora.date().isoformat()
                                  and agora.hour >= g["hora_executiva"]):
        tarefas.append("executiva")
    if not tarefas:
        return estado["precos_dinheiro"]

    gastas = 0
    candidatos = []
    for classe in tarefas:
        if restantes - gastas <= g["reserva_confirmacoes"]:
            print(f"Google Flights: cota baixa ({restantes - gastas} buscas), pulando {classe}.")
            continue
        idx = estado["rotacao"].get(classe, 0) % len(g["areas"])
        area = g["areas"][idx]
        destinos, erro = explorar(cfg, classe, area)
        gastas += 1
        estado["ultima"][classe] = agora.isoformat()
        estado["rotacao"][classe] = idx + 1
        if destinos is None:
            print(f"Google Flights {classe}/{area['nome']}: erro {erro}")
            continue
        print(f"Google Flights {classe}/{area['nome']}: {len(destinos)} destinos")
        for d in destinos:
            preco = d.get("flight_price")
            nome = d.get("name")
            aero = (d.get("destination_airport") or {}).get("code")
            if not isinstance(preco, (int, float)) or not nome or not aero:
                continue
            chave = f"{classe}|{sem_acento(nome)}"
            obs = estado["historico"].setdefault(chave, [])
            anterior = list(obs)
            obs.append([agora.isoformat(), preco])
            limite = (agora - timedelta(days=g["janela_historico_dias"])).isoformat()
            estado["historico"][chave] = [o for o in obs if o[0] >= limite][-80:]
            if classe == "economica":
                estado["precos_dinheiro"][sem_acento(nome)] = {
                    "nome": nome, "preco": preco, "quando": agora.isoformat()}
            if len(anterior) < g["min_observacoes"]:
                continue
            normal = _mediana_anterior(anterior)
            queda = 1 - preco / normal
            if queda < g["desconto_minimo"]:
                continue
            aviso = estado["avisos"].get(chave)
            if aviso and agora - datetime.fromisoformat(aviso["quando"]) < timedelta(days=7) \
                    and preco > aviso["preco"] * 0.95:
                continue
            candidatos.append({"classe": classe, "chave": chave, "nome": nome, "pais": d.get("country"),
                               "aero": aero, "preco": preco, "normal": normal, "queda": queda,
                               "ida": d.get("start_date"), "volta": d.get("end_date"),
                               "cia": d.get("airline"), "escalas": d.get("number_of_stops"),
                               "duracao": d.get("flight_duration"), "link": d.get("link")})

    candidatos.sort(key=lambda c: c["queda"], reverse=True)
    enviados = 0
    for c in candidatos[: g["max_confirmacoes_por_rodada"]]:
        conf = None
        if c["ida"] and c["volta"] and restantes - gastas > 1:
            conf = rota(cfg, c["classe"], c["aero"], c["ida"], c["volta"], 1)
            gastas += 1
        preco = c["preco"]
        linhas = []
        if conf and conf["preco"]:
            preco = conf["preco"]
            queda = 1 - preco / c["normal"]
            if queda < g["desconto_minimo"] * 0.8:
                print(f"  {c['nome']}: na confirmação subiu pra {reais(preco)}, sem aviso")
                continue
            c["queda"] = queda
            ins = conf["insights"]
            faixa = ins.get("typical_price_range")
            if ins.get("price_level") == "high":
                print(f"  {c['nome']}: Google diz que o preço está alto, sem aviso")
                continue
            if faixa and len(faixa) == 2:
                linhas.append(f"Pro Google, o normal dessa rota é {reais(faixa[0])} a {reais(faixa[1])}.")
        elif conf is not None:
            print(f"  {c['nome']}: confirmação sem resultado, sem aviso")
            continue

        rotulo = "" if c["classe"] == "economica" else " em executiva"
        titulo = f"{c['nome']} por {reais(preco)} ida e volta{rotulo}"
        corpo = [f"Ida {data_curta(c['ida'])}, volta {data_curta(c['volta'])}",
                 f"{round(c['queda'] * 100)}% abaixo do normal (costuma {reais(c['normal'])})"]
        corpo += linhas
        detalhes = [c.get("cia") or ""]
        if c.get("escalas") is not None:
            detalhes.append("direto" if c["escalas"] == 0 else f"{c['escalas']} escala" + ("s" if c["escalas"] > 1 else ""))
        detalhes.append(duracao(c.get("duracao")))
        corpo.append(" · ".join(x for x in detalhes if x))

        if g["checar_duas_pessoas"] and restantes - gastas > 1 and c["ida"] and c["volta"]:
            dois = rota(cfg, c["classe"], c["aero"], c["ida"], c["volta"], 2)
            gastas += 1
            corpo.append(texto_duas_pessoas(preco, dois["preco"] if dois else None))
        else:
            corpo.append("Pra 2 pessoas: não chequei (cota do mês acabando).")
        corpo.append("Saindo de Guarulhos ou Congonhas. Confira o aeroporto no link.")

        link = (conf or {}).get("url") or c["link"]
        prio = 5 if c["queda"] >= 0.5 else 4
        tags = ["rotating_light", "airplane"] if prio == 5 else ["airplane"]
        if comum.notificar(titulo, "\n".join(corpo), link, prio, tags):
            estado["avisos"][c["chave"]] = {"preco": preco, "quando": agora.isoformat()}
            enviados += 1

    estado["uso"][mes] = usadas_local + gastas
    estado["uso"] = {k: v for k, v in estado["uso"].items() if k >= (agora - timedelta(days=62)).strftime("%Y-%m")}
    limite_aviso = (agora - timedelta(days=30)).isoformat()
    estado["avisos"] = {k: v for k, v in estado["avisos"].items() if v["quando"] >= limite_aviso}
    limite_preco = (agora - timedelta(days=10)).isoformat()
    estado["precos_dinheiro"] = {k: v for k, v in estado["precos_dinheiro"].items() if v["quando"] >= limite_preco}
    if salvar:
        comum.salvar(ARQUIVO, estado)
    print(f"Google Flights: {gastas} buscas usadas, {len(candidatos)} candidatos, {enviados} avisos.")
    return estado["precos_dinheiro"]


def precos_dinheiro():
    return comum.carregar(ARQUIVO, {}).get("precos_dinheiro", {})


def diagnostico(cfg):
    if not _chave():
        return ["✗ Google Flights: falta o segredo SERPAPI_KEY."]
    info = conta()
    linhas = []
    if info:
        linhas.append(f"✓ SerpApi: plano {info.get('plan_name', '?')}, {info['total_searches_left']} buscas restantes.")
    else:
        return ["✗ SerpApi: a chave não funcionou (confira o SERPAPI_KEY)."]
    destinos, erro = explorar(cfg, "economica", g_area(cfg))
    if destinos is None:
        linhas.append(f"✗ Google Flights explorar: {erro}")
    else:
        ex = "; ".join(f"{d.get('name')} {reais(d['flight_price'])}" for d in destinos[:3]
                       if isinstance(d.get("flight_price"), (int, float)))
        linhas.append(f"✓ Google Flights explorar: {len(destinos)} destinos saindo de São Paulo. Ex.: {ex}")
    return linhas


def g_area(cfg):
    return cfg["google_flights"]["areas"][0]
