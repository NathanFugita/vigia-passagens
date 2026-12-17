"""Funções compartilhadas: rede, arquivos de memória, texto e notificação."""

import gzip
import html
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
DADOS = RAIZ / "data"
FUSO_SP = timezone(timedelta(hours=-3))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

SIMULAR = False  # quando True, notificações só são impressas


def agora():
    return datetime.now(FUSO_SP)


# ------------------------------------------------------------------ memória

def carregar(nome, padrao):
    try:
        return json.loads((DADOS / nome).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def salvar(nome, dados):
    DADOS.mkdir(parents=True, exist_ok=True)
    (DADOS / nome).write_text(
        json.dumps(dados, ensure_ascii=False, sort_keys=True, indent=1),
        encoding="utf-8")


def carregar_config():
    return json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------- rede

def baixar(url, params=None, timeout=25, tentativas=2):
    """Retorna (status, texto, erro). Nunca levanta exceção."""
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    cab = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
    }
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers=cab)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                corpo = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    corpo = gzip.decompress(corpo)
                elif enc == "deflate":
                    corpo = zlib.decompress(corpo, -zlib.MAX_WBITS)
                charset = r.headers.get_content_charset() or "utf-8"
                return r.status, corpo.decode(charset, errors="replace"), None
        except urllib.error.HTTPError as e:
            erro = f"HTTP {e.code}"
            try:
                corpo = e.read().decode("utf-8", errors="replace")
            except Exception:
                corpo = None
            if e.code in (429, 500, 502, 503, 504) and i < tentativas - 1:
                time.sleep(4)
                continue
            return e.code, corpo, erro
        except Exception as e:  # rede, timeout, SSL
            erro = f"{type(e).__name__}: {e}"
            if i < tentativas - 1:
                time.sleep(3)
    return None, None, erro


def baixar_json(url, params=None, timeout=40):
    st, txt, erro = baixar(url, params, timeout=timeout)
    if txt:
        try:
            return st, json.loads(txt), erro
        except json.JSONDecodeError:
            return st, None, erro or "resposta não é JSON"
    return st, None, erro


# -------------------------------------------------------------------- texto

def sem_acento(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def html_para_texto(h):
    h = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", h or "")
    h = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</tr>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    h = html.unescape(h)
    h = re.sub(r"[ \t\r\f\v\xa0]+", " ", h)
    return re.sub(r"\n\s*\n+", "\n", h).strip()


def reais(v):
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def numero_br(s):
    """'1.234,56' -> 1234.56 ; '5.900' -> 5900"""
    s = s.strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def data_curta(texto):
    try:
        d = datetime.strptime(texto[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return texto or ""
    return f"{DIAS[d.weekday()]}, {d.day:02d}/{MESES[d.month - 1]}"


def duracao(minutos):
    try:
        m = int(minutos)
    except (TypeError, ValueError):
        return ""
    return f"{m // 60}h{m % 60:02d}"


# -------------------------------------------------------------- notificação

def notificar(titulo, mensagem, link=None, prioridade=3, tags=None, acoes=None):
    titulo = titulo[:200]
    if SIMULAR:
        print(f"\n[aviso p{prioridade}] {titulo}\n{mensagem}\n{link or ''}")
        return True
    topico = os.environ.get("NTFY_TOPIC", "").strip()
    if not topico:
        print("! NTFY_TOPIC não configurado; aviso não enviado:", titulo)
        return False
    servidor = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    corpo = {"topic": topico, "title": titulo, "message": mensagem[:3500],
             "priority": prioridade, "tags": tags or ["airplane"]}
    if link:
        corpo["click"] = link
    if acoes:
        corpo["actions"] = acoes[:3]
    req = urllib.request.Request(
        servidor, data=json.dumps(corpo).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    for i in range(2):
        try:
            with urllib.request.urlopen(req, timeout=20):
                return True
        except Exception as e:
            print(f"! falha ao enviar aviso ({e})")
            time.sleep(3)
    return False
