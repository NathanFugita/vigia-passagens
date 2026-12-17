"""Radar dos caçadores de promoção: erro de tarifa, promoção relâmpago,
milhas baratas, bônus de transferência e pontos qualificáveis LATAM.

Lê as postagens novas de cada fonte (feed RSS ou, se não houver, a página
inicial), filtra só o que interessa e manda o aviso na hora.
"""

import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import timedelta

import comum
from comum import sem_acento, html_para_texto, numero_br, reais

ARQUIVO = "radar.json"

# ----------------------------------------------------------------- palavras

ERRO = ["erro de tarifa", "error fare", "tarifa com erro", "tarifa errada",
        "mistake fare", "glitch", "tarifa bugada", "passagem bugada", "bug ",
        " bug", "⚠"]
RELAMPAGO = ["relampago", "flash sale", "so hoje", "somente hoje", "apenas hoje",
             "por poucas horas", "corre!", "corra!", "24 horas"]
SUPER = ["imperdivel", "absurd", "inacreditavel", "menor preco da historia",
         "preco historico", "precos historicos", "nunca vimos", "baratissim",
         "mais barat", "recorde", "insano", "surreal", "preco de banana"]
RUIDO = ["cartao de credito", "cartoes de credito", "conta global", "cupom",
         "seguro viagem", "hotel", "hoteis", "pacote", "cruzeiro",
         "aluguel de carro", "locacao de carro", "chip ", "esim", "cashback",
         "anuidade", "parceria", "publi", "patrocinado", "ingresso", "resort",
         "black friday de compras"]
PROGRAMAS = {
    "smiles": ["smiles"],
    "latam": ["latam pass", "latampass"],
    "azul": ["azul fidelidade", "tudoazul", "tudo azul", "da azul", "azul tem", "azul:", "pontos azul"],
}
SP = ["sao paulo", "guarulhos", "congonhas", "(gru)", "(cgh)", " gru ", " cgh ",
      "gru-", "cgh-", "-gru", "-cgh", "gru/", "cgh/"]


# ------------------------------------------------------------------- coleta

def _filhos(no, nome):
    return [c for c in no.iter() if c.tag.split("}")[-1] == nome]


def _texto(no, *nomes):
    for nome in nomes:
        for c in no:
            if c.tag.split("}")[-1] == nome:
                if nome == "link" and c.get("href"):
                    return c.get("href")
                if c.text and c.text.strip():
                    return c.text.strip()
    return ""


def ler_feed(xml):
    """RSS ou Atom -> lista de itens. Lista vazia se não for um feed válido."""
    try:
        raiz = ET.fromstring(xml.encode("utf-8"))
    except ET.ParseError:
        return []
    itens = []
    for no in _filhos(raiz, "item") + _filhos(raiz, "entry"):
        titulo = html_para_texto(_texto(no, "title"))
        link = _texto(no, "link")
        guid = _texto(no, "guid", "id") or link
        corpo = _texto(no, "encoded") + " " + _texto(no, "content") + " " + _texto(no, "description", "summary")
        if titulo and link:
            itens.append({"id": guid, "titulo": titulo, "link": link,
                          "texto": html_para_texto(corpo)[:8000]})
    return itens


def ler_pagina(h, base, padrao):
    """Links de posts numa página HTML, usando o padrão de endereço da fonte."""
    achados = {}
    for href, dentro in re.findall(r'(?is)<a\b[^>]*?href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', h):
        url = urllib.parse.urljoin(base, html_para_texto(href))
        url = url.split("?")[0].rstrip("/")
        if not re.search(padrao, url):
            continue
        txt = html_para_texto(dentro)
        if len(txt) > len(achados.get(url, "")):
            achados[url] = txt
    return [{"id": u, "titulo": t, "link": u, "texto": ""} for u, t in achados.items()]


def _normalizar_link(url):
    return url.split("?")[0].split("#")[0].rstrip("/")


def _limpar_titulo(t):
    return re.sub(r"^h[áa] \d+ (minutos?|horas?|dias?)\s+", "", t.strip(), flags=re.I)


def coletar(fonte):
    """Junta os posts de todos os feeds e páginas da fonte. Retorna (itens, metodo, erro)."""
    erros, metodos, por_link = [], [], {}
    for tipo, chave in (("feed", "feeds"), ("pagina", "paginas")):
        for url in fonte.get(chave, []):
            st, txt, err = comum.baixar(url)
            if st != 200 or not txt:
                erros.append(f"{url}: {err or st}")
                continue
            itens = ler_feed(txt) if tipo == "feed" else ler_pagina(txt, url, fonte["padrao_link"])
            if not itens:
                erros.append(f"{url}: nada encontrado")
                continue
            metodos.append(tipo)
            for i in itens:
                i["link"] = _normalizar_link(i["link"])
                i["id"] = i["link"]
                i["titulo"] = _limpar_titulo(i["titulo"])
                atual = por_link.get(i["id"])
                if not atual or len(i["texto"]) + len(i["titulo"]) > len(atual["texto"]) + len(atual["titulo"]):
                    por_link[i["id"]] = i
    if por_link:
        return list(por_link.values()), "+".join(sorted(set(metodos))), None
    return [], None, "; ".join(erros) or "sem dados"


def detalhar(item):
    """Abre o post quando o feed/página trouxe pouco texto."""
    if len(item["texto"]) >= 400 and item["titulo"]:
        return
    st, h, _ = comum.baixar(item["link"], timeout=20, tentativas=1)
    if st != 200 or not h:
        return
    m = re.search(r'(?is)<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', h) \
        or re.search(r"(?is)<title>(.*?)</title>", h)
    if m:  # título limpo do próprio post (a página inicial mistura autor e resumo)
        titulo = re.sub(r"\s*[|–-]\s*(Melhores Destinos|Secret Flying|Passageiro de Primeira|Pontos pra Voar).*$",
                        "", html_para_texto(m.group(1)))
        if len(titulo) > 15:
            item["titulo"] = titulo
    m = re.search(r"(?is)<article\b.*?</article>", h)
    item["texto"] = html_para_texto(m.group(0) if m else h)[:8000]


# ------------------------------------------------------------ classificação

def origem_sp(titulo, texto):
    tt, t = sem_acento(titulo), sem_acento(texto)
    # Títulos em inglês, formato "Sao Paulo, Brazil to Lisbon"
    if " to " in tt and re.search(r"\$|usd|€|roundtrip|one-way|return", tt):
        origem = tt.split(" to ", 1)[0]
        if "sao paulo" in origem:
            return "sim"
        if "brazil" in origem or "brasil" in origem:
            return "talvez"
        return "nao"
    tudo = tt + " \n " + t
    lista = r"(?:[a-z ]{2,25}(?:,| e | ou | / )\s*){0,8}"
    if re.search(r"(saindo|partindo|saidas?|embarque|voando|voos) (de|do|da|desde) " + lista +
                 r"(sao paulo|guarulhos|congonhas|sp)\b", tudo):
        return "sim"
    if re.search(r"(saindo|partindo) (de|do|da) [a-z ]{2,30}\bpara (sao paulo|sp)\b", tudo) \
            and not re.search(r"(sao paulo|guarulhos|congonhas)\s*[:(–-]", tudo):
        return "nao"
    if re.search(r"\b(de|desde) (sao paulo|sp|guarulhos)\b", tudo):
        return "sim"
    if re.search(r"\b(sp|sao paulo|gru|cgh)\s*[-–/x]\s*[a-z]|[a-z]\s*[-–/x]\s*(sp|sao paulo|gru|cgh)\b", tt):
        return "sim"  # trechos tipo "Rio-SP" (ida e volta ou nos dois sentidos)
    if any(k in " " + tudo + " " for k in SP) and not re.search(r"\bpara (sao paulo|sp)\b", tt):
        return "sim"
    if re.search(r"(varias|diversas|todas as|muitas|principais) (cidades|capitais)|saindo do brasil|de todo o brasil|brazilian cities|from brazil|do brasil para", tudo):
        return "talvez"
    return "nao"


def classe_viagem(t):
    if re.search(r"primeira classe|first class", t):
        return "primeira classe"
    if re.search(r"executiva|business class|classe business", t):
        return "executiva"
    if "premium economy" in t or "premium economica" in t:
        return "premium economy"
    return None


def programa(t):
    for nome, chaves in PROGRAMAS.items():
        if any(k in t for k in chaves):
            return nome
    return None


def extrair_milhas(tt):
    m = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d+(?:[.,]\d+)?)\s*(mil\s+)?(milhas|pontos)", tt)
    if not m:
        return None
    valor = numero_br(m.group(1).replace(" ", "."))
    if valor is None:
        return None
    if m.group(2) or valor < 300:
        valor *= 1000
    return int(valor)


def extrair_taxas(t):
    m = re.search(r"\+\s*r\$\s*([\d.]+(?:,\d{1,2})?)", t) or \
        re.search(r"taxas?[^.\n]{0,25}r\$\s*([\d.]+(?:,\d{1,2})?)", t)
    return numero_br(m.group(1)) if m else None


def extrair_preco(t):
    m = re.search(r"r\$\s*([\d.]+(?:,\d{1,2})?)", t)
    return numero_br(m.group(1)) if m else None


def extrair_destino(tt):
    m = re.search(r"\bpara (?:o |a |os |as )?([a-z][a-z .'-]{2,40}?)(?=\s+(?:a partir|por|com|desde|saindo|partindo|em|de|no|na|ida|e volta|-|–)\b|[,:(!]|$)", tt)
    if m:
        return m.group(1).strip()
    m = re.search(r" to ([a-z][a-z .'-]{2,40}?)(?:,| for | from |$)", tt)
    if m:
        return m.group(1).strip()
    m = re.search(r":\s*(?:voos |passagens |emissoes )?(?:para )?([a-z][a-z .'-]{2,30}?)\s+(?:a partir|por|desde)\b", tt)
    return m.group(1).strip() if m else None


def classificar(item, cfg, fonte=None):
    """Retorna dict com a categoria e detalhes, ou None se não interessa."""
    tt = sem_acento(item["titulo"])
    t = sem_acento(item["texto"])
    inicio = tt + " \n " + t[:1500]
    tudo = tt + " \n " + t

    # 1) pontos qualificáveis LATAM
    if "qualific" in tudo and "latam" in tudo and ("ponto" in tt or "qualific" in tt):
        return {"cat": "qualificaveis"}

    # 2) bônus de transferência
    if ("bonus" in tt or "transfer" in tt) and "transfer" in inicio:
        origem = next((o for o in cfg["bonus"]["programas_origem"] if o in inicio), None)
        destino = programa(inicio)
        if origem and destino:
            pcts = [int(p) for p in re.findall(r"(\d{2,3})\s*%", inicio) if 10 <= int(p) <= 400]
            pct = max(pcts) if pcts else None
            if pct is None or pct >= cfg["bonus"]["minimo_percentual"]:
                return {"cat": "bonus", "pct": pct, "origem": origem, "destino": destino}
        return None

    # 3) passagens
    eh_milhas = "/milhas/" in item["link"] or (
        re.search(r"milhas|pontos", tt) and programa(tudo) and extrair_milhas(tt))
    if any(k in inicio for k in ERRO):
        cat = "erro"
    elif eh_milhas:
        cat = "milhas"
    elif any(k in tt for k in RELAMPAGO):
        cat = "relampago"
    elif any(k in tt for k in SUPER):
        cat = "super"
    elif fonte and fonte.get("tudo_eh_promo"):
        cat = "promo"
    else:
        return None

    if cat != "erro" and any(k in tt for k in RUIDO):
        return None
    origem = origem_sp(item["titulo"], item["texto"])
    if origem == "nao":
        return None

    info = {"cat": cat, "origem": origem, "classe": classe_viagem(tudo[:3000]),
            "destino": extrair_destino(tt), "preco": extrair_preco(tt)}
    if cat == "milhas":
        m = re.search(r"r\$\s*([\d.]+(?:,\d{1,2})?)\s*ou\s*[\d.,]+\s*(mil\s+)?(milhas|pontos)", tt)
        info["preco"] = numero_br(m.group(1)) if m else None
        info.update(programa=programa(tudo), milhas=extrair_milhas(tt) or extrair_milhas(t[:1500]),
                    taxas=extrair_taxas(tudo[:3000]),
                    so_ida=bool(re.search(r"trecho|so ida|somente ida|one-way|\bida\b(?! e volta)", tt)))
    if re.search(r"poucos assentos|ultimos assentos|assentos limitados|disponibilidade limitada|limited availability", tudo):
        info["assentos"] = "Assentos: poucos, segundo o post. Pode não dar pra 2."
    return info


# ---------------------------------------------------- milhas x dinheiro

def avaliar_milhas(info, precos_dinheiro, cfg):
    """Milhas x dinheiro. Retorna (texto, vale_a_pena) — vale_a_pena None se não deu pra calcular."""
    milhas, prog, destino = info.get("milhas"), info.get("programa"), info.get("destino")
    if not milhas:
        return None, None
    trecho = " o trecho" if info.get("so_ida") else " ida e volta"
    dinheiro = info.get("preco")  # o próprio post às vezes traz "R$ 87 ou 6.580 pontos"
    if not dinheiro and destino:
        alvo = sem_acento(destino)
        for chave, dados in precos_dinheiro.items():
            if chave == alvo or (len(alvo) > 4 and (alvo in chave or chave in alvo)):
                dinheiro = dados["preco"] / 2 if info.get("so_ida") else dados["preco"]
                break
    if not dinheiro:
        return ("Sem preço em dinheiro pra comparar ainda.", None)
    taxas = info.get("taxas") or 0
    valor = (dinheiro - taxas) / (milhas / 1000)
    ref = cfg["milhas"]["valor_milheiro"].get(prog or "", cfg["milhas"]["valor_milheiro"]["padrao"])
    if valor <= 0:
        return f"Em dinheiro sai {reais(dinheiro)}{trecho}: pague em dinheiro.", False
    info["milheiro_x_ref"] = valor / ref
    vale = valor >= ref * cfg["milhas"]["alertar_se_milheiro_vale_mais_que_ref_vezes"]
    veredito = "use milhas" if valor >= ref else "pague em dinheiro"
    return (f"Em dinheiro: {reais(dinheiro)}{trecho}. Milheiro rende R$ {valor:.0f} "
            f"(sua ref. R$ {ref:.0f}): {veredito}."), vale


def milhas_interessa(item, info, precos_dinheiro, cfg):
    texto, vale = avaliar_milhas(info, precos_dinheiro, cfg)
    info["comparacao"] = texto
    tt = sem_acento(item["titulo"])
    if any(k in tt for k in SUPER + RELAMPAGO) or any(k in tt for k in ERRO):
        return True
    if vale is not None:
        return vale
    m = info.get("milhas")
    limite = cfg["milhas"]["max_milhas_sem_comparacao"]
    return bool(m) and m <= (limite if info.get("so_ida") else limite * 2)


# ------------------------------------------------------------------ aviso

COMPRE = "COMPRE JÁ"
OLHE = "VALE OLHAR"
SABER = "SÓ PRA SABER"


def _curto(t, n=90):
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def montar_aviso(item, info, fonte, precos_dinheiro, cfg):
    """Veredito na frente do título e no máximo 3 linhas."""
    cat = info["cat"]
    post = _curto(item["titulo"], 110)
    linhas = []
    if cat == "erro":
        veredito, prio, tags = COMPRE, 5, ["rotating_light"]
        titulo = post if re.search(r"erro de tarifa|error fare", sem_acento(post)) else "Erro de tarifa: " + post
    elif cat == "relampago":
        veredito, prio, tags, titulo = COMPRE, 5, ["zap"], post
    elif cat == "super":
        veredito, prio, tags, titulo = OLHE, 4, ["airplane"], post
    elif cat == "milhas":
        forte = (info.get("milheiro_x_ref") or 0) >= 2
        veredito, prio, tags, titulo = (COMPRE, 5, ["ticket"], post) if forte else (OLHE, 4, ["ticket"], post)
    elif cat == "promo":
        veredito, prio, tags, titulo = SABER, 2, ["airplane"], post
    elif cat == "bonus":
        pct = f"{info['pct']}% " if info.get("pct") else ""
        titulo = f"Bônus {pct}{info['origem'].title()} → {info['destino'].title()}"
        veredito, prio, tags = OLHE, 4, ["moneybag"]
    else:  # qualificaveis
        veredito, prio, tags, titulo = SABER, 3, ["star"], "LATAM com pontos qualificáveis em promoção"

    # linha 1: o que decide (milhas x dinheiro, ou classe e lugares)
    if cat == "milhas" and info.get("comparacao"):
        linhas.append(info["comparacao"])
    elif cat in ("erro", "relampago", "super", "promo"):
        partes = []
        if info.get("classe"):
            partes.append(info["classe"].capitalize())
        partes.append("poucos lugares, talvez só 1" if info.get("assentos") else "confira se tem 2 lugares")
        if info.get("origem") == "talvez":
            partes.append("veja se sai de SP")
        linha = " · ".join(partes)
        linhas.append(linha[0].upper() + linha[1:])
    # linha 2: aviso de risco, só no erro de tarifa
    if cat == "erro":
        linhas.append("Pode ser cancelado: não marque hotel antes de emitir.")
    # linha 3: fonte
    linhas.append(fonte)
    return f"{veredito} · {titulo}", "\n".join(linhas[:3]), prio, tags


# ------------------------------------------------------------------ rodada

def assinatura(item, info):
    nums = re.findall(r"\d+", sem_acento(item["titulo"]))
    return f"{info['cat']}|{info.get('destino') or ''}|{'-'.join(nums[:3])}"


def rodar(cfg, precos_dinheiro, salvar=True):
    estado = comum.carregar(ARQUIVO, {"fontes": {}, "assinaturas": {}})
    agora = comum.agora()
    limite_vistos = (agora - timedelta(days=30)).isoformat()
    enviados = 0
    detalhes_restantes = cfg["radar"]["max_posts_abertos_por_rodada"]

    for nome, fonte in cfg["radar"]["fontes"].items():
        if not fonte.get("ativa", True):
            continue
        est = estado["fontes"].setdefault(nome, {"vistos": {}, "falhas": 0, "avisou_falha": False, "iniciada": False})
        itens, metodo, erro = coletar(fonte)
        if not itens:
            est["falhas"] += 1
            print(f"- {nome}: falhou ({erro}) [{est['falhas']} seguidas]")
            if est["falhas"] >= cfg["radar"]["avisar_fonte_fora_apos_falhas"] and not est["avisou_falha"]:
                comum.notificar(f"Fonte fora do ar: {fonte['nome']}",
                                f"Não consigo ler {fonte['nome']} há algumas horas ({erro}). "
                                "As outras fontes continuam funcionando.", prioridade=2, tags=["warning"])
                est["avisou_falha"] = True
            continue
        if est["avisou_falha"]:
            comum.notificar(f"{fonte['nome']} voltou", "A fonte voltou a funcionar.", prioridade=1, tags=["white_check_mark"])
        est.update(falhas=0, avisou_falha=False)

        novos = [i for i in itens if i["id"] not in est["vistos"]]
        print(f"- {nome}: {len(itens)} posts via {metodo}, {len(novos)} novos")
        if not est["iniciada"]:
            # primeira leitura: só memoriza, pra não disparar avisos antigos
            for i in itens:
                est["vistos"][i["id"]] = agora.isoformat()
            est["iniciada"] = True
            continue

        for item in novos:
            if detalhes_restantes > 0:
                detalhar(item)
                detalhes_restantes -= 1
            elif not item["titulo"]:
                continue  # fica pra próxima rodada
            est["vistos"][item["id"]] = agora.isoformat()
            info = classificar(item, cfg, fonte)
            if not info:
                continue
            if info["cat"] == "milhas" and not milhas_interessa(item, info, precos_dinheiro, cfg):
                print(f"  milhas sem vantagem: {item['titulo']}")
                continue
            ass = assinatura(item, info)
            if ass in estado["assinaturas"]:
                print(f"  repetido em outra fonte: {item['titulo']}")
                continue
            titulo, msg, prio, tags = montar_aviso(item, info, fonte["nome"], precos_dinheiro, cfg)
            if comum.notificar(titulo, msg, item["link"], prio, tags):
                estado["assinaturas"][ass] = agora.isoformat()
                enviados += 1

        est["vistos"] = {k: v for k, v in est["vistos"].items() if v >= limite_vistos}

    limite_ass = (agora - timedelta(days=3)).isoformat()
    estado["assinaturas"] = {k: v for k, v in estado["assinaturas"].items() if v >= limite_ass}
    if salvar:
        comum.salvar(ARQUIVO, estado)
    print(f"Radar: {enviados} avisos enviados.")


def diagnostico(cfg):
    linhas = []
    for nome, fonte in cfg["radar"]["fontes"].items():
        if not fonte.get("ativa", True):
            linhas.append(f"– {fonte['nome']}: desligada no config")
            continue
        itens, metodo, erro = coletar(fonte)
        if not itens:
            linhas.append(f"✗ {fonte['nome']}: {erro[:200]}")
            continue
        amostra = itens[:12]
        for i in amostra[:4]:
            detalhar(i)
        uteis = sum(1 for i in amostra if i["titulo"] and classificar(i, cfg, fonte))
        exemplos = "; ".join(i["titulo"][:60] for i in itens[:2] if i["titulo"])
        linhas.append(f"✓ {fonte['nome']}: {len(itens)} posts ({metodo}), {uteis} passariam no filtro entre os 12 últimos. Ex.: {exemplos}")
    return linhas
