"""Tabela do Campeonato Carioca (Série A profissional), lida do PDF da FERJ.

A FERJ não tem API: publica a tabela em PDF na página de documentos e troca o
arquivo (com outro endereço) a cada versão. O bot entra na página, acha o link
"Tabela" da edição e lê o PDF.

Há dois tipos de PDF:
- o preliminar (o de 2027, publicado em 12/2026) é imagem escaneada com texto de
  OCR: data em par ("13-14/Jan", um dos dois dias), sem horário nem TV, e com
  erros de leitura ("Iguaçи" com letra cirílica, ☑ no lugar do x, número de
  jogo faltando);
- o definitivo (como o de 2026) é texto de verdade: "15/jan Qui 21:30", siglas
  de TV ("TVG GETV SPO PRE") e o placar dos jogos já disputados.
Só no modo "layout" do pypdf o primeiro sai em linhas; só no modo simples, o
segundo. Cada página é lida dos dois jeitos e fica a leitura com mais jogos.

Linha que menciona o Vasco e não é entendida vira erro (e aviso no Telegram):
melhor avisar do que sumir com um jogo em silêncio.
"""

from __future__ import annotations

import html
import io
import logging
import re
import time
import unicodedata
import warnings
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlparse

import requests

from . import config
from .espera import espera as calcular_espera
from .models import Jogo, Time

log = logging.getLogger(__name__)


class ErroFERJ(RuntimeError):
    """A página ou a tabela da FERJ não veio de forma utilizável."""


# --- rede -------------------------------------------------------------------

def _get(sessao: requests.Session, url: str) -> requests.Response:
    """GET com retry e backoff exponencial. Erro 4xx não é retentado, salvo o 429."""
    ultimo: Exception | None = None
    for tentativa in range(config.TENTATIVAS):
        try:
            resposta = sessao.get(url, timeout=config.TIMEOUT)
            if resposta.status_code == 429:
                raise requests.HTTPError(f"HTTP 429 em {url}", response=resposta)
            if 400 <= resposta.status_code < 500:
                raise ErroFERJ(f"HTTP {resposta.status_code} em {url}")
            resposta.raise_for_status()
            return resposta
        except ErroFERJ:
            raise
        except requests.RequestException as erro:
            ultimo = erro
            if tentativa < config.TENTATIVAS - 1:
                espera = calcular_espera(erro, tentativa)
                log.warning("Falha na FERJ (%s); nova tentativa em %ss", erro, espera)
                time.sleep(espera)
    raise ErroFERJ(f"{url} falhou após {config.TENTATIVAS} tentativas: {ultimo}")


# --- página de documentos ---------------------------------------------------

_ARTIGO = re.compile(r"<article\b[^>]*documents-competition[^>]*>(.*?)</article>", re.S)
_LINK = re.compile(r"<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", re.S)


def _texto(trecho: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", trecho)).split())


def tabelas_por_ano(pagina: str) -> dict[int, str]:
    """{temporada -> URL do PDF "Tabela"} da Série A profissional."""
    tabelas: dict[int, str] = {}
    for artigo in _ARTIGO.findall(pagina):
        nome = re.search(r'class="match-competition"[^>]*>(.*?)</div>', artigo, re.S)
        temporada = re.search(r"Temporada\s+(\d{4})", artigo)
        if not nome or not temporada or _texto(nome.group(1)) != config.FERJ_COMPETICAO:
            continue
        for href, rotulo in _LINK.findall(artigo):
            # O rótulo traz o nome do ícone antes: "calendar_month Tabela".
            if _texto(re.sub(r"<span\b.*?</span>", "", rotulo, flags=re.S)) == "Tabela":
                tabelas.setdefault(int(temporada.group(1)), html.unescape(href))
    return tabelas


def anos_de_interesse(hoje: date) -> set[int]:
    """O Carioca vai de janeiro a abril; depois de junho, só a edição seguinte."""
    anos = {hoje.year + 1}
    if hoje.month <= 6:
        anos.add(hoje.year)
    return anos


# --- texto ------------------------------------------------------------------

# Letras cirílicas que o OCR confunde com latinas ("Nova Iguaçи").
_CIRILICO = str.maketrans("аеорсхиіјАВЕНКМОРСТХІ", "aeopcxuijABEHKMOPCTXI")


def _limpar(texto: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", texto.translate(_CIRILICO)).split())


def _chave(texto: str) -> str:
    """Sem acento e em minúsculas, com o MESMO tamanho do texto (casa índices)."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[:1] or c for c in texto)


MESES = {
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}
_DIA_SEMANA = r"(?:seg|ter|qua|qui|sex|s[áa]b|dom)"
_MES = r"(?:[a-zç]{3}|\d{1,2})"
_LINHA_JOGO = re.compile(
    rf"""^(?:(?P<ref>\d{{1,3}})\s+)?
    (?P<data>\d{{1,2}}(?:/{_MES})?\s*-\s*\d{{1,2}}/{_MES}|\d{{1,2}}/{_MES}|a\s+definir)\s+
    (?:{_DIA_SEMANA}(?:\s*/\s*{_DIA_SEMANA})?\s+)?
    (?:(?P<hora>\d{{1,2}}(?:[:h]\d{{2}}|h))\s+)?
    (?P<resto>.+)$""",
    re.I | re.X,
)
# Entre os times: placar opcional e o "x" (que o OCR às vezes lê como ☑ ou
# outro símbolo solto).
_ENTRE_TIMES = re.compile(r"\s*(?:\d+\s*)?(?:(?:[xX×]|[^\w\s])(?=\s|\d))?\s*(?:\d+\s+)?")
_SIGLA_TV = re.compile(r"^[A-Z0-9]{2,6}(?:/[A-Z0-9]{2,6})*$")


def _mes(texto: str) -> int:
    if texto.isdigit():
        return int(texto)
    mes = MESES.get(_chave(texto))
    if mes is None:
        raise ValueError(f"mês desconhecido: {texto!r}")
    return mes


def _datas(texto: str, ano: int) -> tuple[str, str]:
    """'13-14/Jan' -> ('13/01/AAAA', '14/01/AAAA'); '15/jan' -> ('15/01/AAAA', '')."""
    if _chave(texto).replace(" ", "") == "adefinir":
        return "", ""
    par = re.fullmatch(r"(\d{1,2})(?:/(\w+))?\s*-\s*(\d{1,2})/(\w+)", texto)
    if par:
        d1, m1, d2, m2 = par.groups()
        mes2 = _mes(m2)
        primeiro = date(ano, _mes(m1) if m1 else mes2, int(d1))
        ultimo = date(ano, mes2, int(d2))
        return f"{primeiro:%d/%m/%Y}", f"{ultimo:%d/%m/%Y}"
    dia, mes = texto.split("/")
    return f"{date(ano, _mes(mes), int(dia)):%d/%m/%Y}", ""


def _hora(texto: str | None) -> str:
    if not texto:
        return ""
    hora, _, minuto = texto.lower().replace("h", ":").partition(":")
    return f"{int(hora):02d}:{int(minuto or 0):02d}"


_CLUBES = sorted(config.FERJ_CLUBES, key=len, reverse=True)


def _clube_no_inicio(texto: str) -> tuple[str, str] | None:
    """(clube, resto do texto) se o texto começa com um clube conhecido."""
    chave = _chave(texto)
    for clube in _CLUBES:
        alvo = _chave(clube)
        fim = len(alvo)
        if chave.startswith(alvo) and (fim == len(chave) or not chave[fim].isalnum()):
            return clube, texto[fim:]
    return None


def _separar_tv(texto: str) -> tuple[str, tuple[str, ...]]:
    """'São Januário GETV SPO PRE' -> ('São Januário', ('Premiere', 'SporTV', 'ge tv'))."""
    canais: list[str] = []
    resto = texto.strip()
    while resto:
        frases = [f for f in config.FERJ_TV if " " in f and _chave(resto).endswith(_chave(f))]
        if frases:
            canais.append(config.FERJ_TV[frases[0]])
            resto = resto[: -len(frases[0])].rstrip()
            continue
        antes, _, ultimo = resto.rpartition(" ")
        if not antes or not _SIGLA_TV.match(ultimo):
            break
        canais.extend(config.FERJ_TV.get(sigla, sigla) for sigla in ultimo.split("/"))
        resto = antes.rstrip()
    return resto, tuple(sorted(set(canais)))


def _estadio(texto: str) -> str:
    nome = " ".join(texto.replace("*", " ").split())
    if not nome or _chave(nome) == "a definir":
        return "A definir"
    for grafia, certa in config.FERJ_ESTADIOS.items():
        if _chave(nome) == _chave(grafia):
            return certa
    return nome


# --- tabela -----------------------------------------------------------------

@dataclass
class Linha:
    """Um jogo da tabela, ainda sem fase/rodada."""

    ref: int | None
    data: str
    data_ate: str
    hora: str
    mandante: str
    visitante: str
    estadio: str
    canais: tuple[str, ...]


def ler_linha(texto: str, ano: int) -> Linha | None:
    """Uma linha de jogo da tabela, ou None se a linha não é de jogo."""
    texto = _limpar(texto.replace("|", " "))
    achou = _LINHA_JOGO.match(texto)
    if not achou:
        return None
    menciona_vasco = "vasco" in _chave(texto)
    try:
        primeiro = _clube_no_inicio(achou["resto"])
        segundo = primeiro and _clube_no_inicio(_ENTRE_TIMES.sub("", primeiro[1], count=1))
        if not primeiro or not segundo:
            if menciona_vasco:
                raise ValueError("time não reconhecido (falta em config.FERJ_CLUBES?)")
            return None
        estadio, canais = _separar_tv(segundo[1])
        data, data_ate = _datas(achou["data"], ano)
        return Linha(
            ref=int(achou["ref"]) if achou["ref"] else None,
            data=data,
            data_ate=data_ate,
            hora=_hora(achou["hora"]),
            mandante=primeiro[0],
            visitante=segundo[0],
            estadio=_estadio(estadio),
            canais=canais,
        )
    except ValueError as erro:
        if menciona_vasco:
            raise ErroFERJ(f"Linha do Vasco ilegível ({erro}): {texto!r}") from erro
        return None


def fase_da_pagina(texto: str) -> str:
    chave = _chave(_limpar(texto))
    if re.search(r"\bgrupo x\b", chave):
        return "Grupo X"
    if "taca rio" in chave:
        return "Taça Rio, semifinal" if "semifinal" in chave else "Taça Rio, final"
    if "quartas de final" in chave:
        return "Quartas de final"
    if "semifinal" in chave:
        return "Semifinal"
    if re.search(r"\bfinal\b", chave):
        return "Final"
    if "taca guanabara" in chave:
        return "Taça Guanabara"
    return ""


def textos_do_pdf(conteudo: bytes) -> list[list[str]]:
    """Por página, o texto nos dois modos do pypdf (layout e simples)."""
    # O import fica aqui: só o sync precisa de PDF.
    from pypdf import PdfReader

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            textos = []
            for pagina in PdfReader(io.BytesIO(conteudo)).pages:
                da_pagina = []
                for modo in ("layout", "plain"):
                    try:
                        da_pagina.append(pagina.extract_text(extraction_mode=modo) or "")
                    except Exception as erro:  # pypdf tropeça de jeitos variados
                        log.warning("FERJ: extração %s falhou: %r", modo, erro)
                textos.append(da_pagina)
            return textos
    except Exception as erro:
        raise ErroFERJ(f"PDF da tabela ilegível: {erro!r}") from erro


def _linhas_da_pagina(textos: list[str], ano: int) -> tuple[list[Linha], str]:
    """Os jogos da página (pela leitura que achou mais) e o texto todo dela."""
    melhor: list[Linha] = []
    tudo = ""
    for texto in textos:
        tudo += "\n" + texto
        linhas = [linha for t in texto.splitlines() if (linha := ler_linha(t, ano))]
        if len(linhas) > len(melhor):
            melhor = linhas
    return melhor, tudo


def _completar_refs(linhas: list[Linha]) -> None:
    """O OCR às vezes perde o número do jogo; na tabela eles são sequenciais."""
    for i, linha in enumerate(linhas):
        if linha.ref is None:
            if i > 0 and linhas[i - 1].ref is not None:
                linha.ref = linhas[i - 1].ref + 1
            elif i + 1 < len(linhas) and linhas[i + 1].ref is not None:
                linha.ref = linhas[i + 1].ref - 1


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _chave(texto)).strip("-")


def _time(nome: str) -> Time:
    if _chave(nome) == _chave("Vasco da Gama"):
        return Time(id=config.VASCO_ID, nome=nome)
    return Time(id=f"ferj-{_slug(nome)}", nome=nome)


def ler_tabela(conteudo: bytes, ano: int) -> list[Jogo]:
    """Todos os jogos do Vasco no PDF da tabela."""
    return ler_textos(textos_do_pdf(conteudo), ano)


def ler_textos(paginas: list[list[str]], ano: int) -> list[Jogo]:
    """Todos os jogos do Vasco, a partir do texto de cada página (ver textos_do_pdf)."""
    lidas = [_linhas_da_pagina(textos, ano) for textos in paginas]

    titulo = re.search(r"PROFISSIONAIS\s*-?\s*(\d{4})", _limpar(lidas[0][1]) if lidas else "")
    if titulo and int(titulo.group(1)) != ano:
        raise ErroFERJ(f"A tabela da temporada {ano} é de {titulo.group(1)}")

    por_fase: list[tuple[str, list[Linha]]] = []
    for linhas, texto in lidas:
        if linhas:
            _completar_refs(linhas)
            # Pela numeração: num jogo de ida e volta, a ida tem o número menor.
            linhas.sort(key=lambda l: (l.ref is None, l.ref or 0))
            por_fase.append((fase_da_pagina(texto), linhas))
    if not por_fase:
        raise ErroFERJ("Nenhum jogo reconhecido no PDF da tabela")

    guanabara = [linha for fase, linhas in por_fase if fase == "Taça Guanabara" for linha in linhas]
    jogos_por_rodada = len({c for l in guanabara for c in (l.mandante, l.visitante)}) // 2
    _conferir_vasco(guanabara)

    jogos: list[Jogo] = []
    vistos: set[str] = set()
    for fase, linhas in por_fase:
        confrontos: dict[frozenset, int] = {}
        for linha in linhas:
            par = frozenset((linha.mandante, linha.visitante))
            confrontos[par] = confrontos.get(par, 0) + 1
            if "Vasco da Gama" not in par:
                continue
            etapa = _etapa(fase, linha, jogos_por_rodada, confrontos[par], _repetido(linhas, par))
            id_jogo = f"ferj-{ano}-{_slug(fase or 'fase')}-{_slug(linha.mandante)}-{_slug(linha.visitante)}"
            if id_jogo in vistos:
                id_jogo += f"-{linha.ref or len(vistos)}"
            vistos.add(id_jogo)
            jogos.append(
                Jogo(
                    id_jogo=id_jogo,
                    data=linha.data,
                    hora=linha.hora,
                    local=linha.estadio,
                    rodada=etapa,
                    grupo="",
                    num_jogo=str(linha.ref or ""),
                    mandante=_time(linha.mandante),
                    visitante=_time(linha.visitante),
                    transmissoes=linha.canais,
                    campeonato_id=config.FERJ_CAMPEONATO_ID,
                    campeonato_nome=config.FERJ_CAMPEONATO_NOME,
                    categoria_id=config.CATEGORIA_FERJ,
                    categoria_nome="",
                    data_ate=linha.data_ate,
                )
            )
    return jogos


def _repetido(linhas: list[Linha], par: frozenset) -> bool:
    return sum(frozenset((l.mandante, l.visitante)) == par for l in linhas) > 1


def _etapa(fase: str, linha: Linha, jogos_por_rodada: int, vez: int, ida_e_volta: bool) -> str:
    if fase == "Taça Guanabara" and linha.ref and jogos_por_rodada:
        return f"Taça Guanabara, {(linha.ref - 1) // jogos_por_rodada + 1}ª rodada"
    base = fase or (f"jogo {linha.ref}" if linha.ref else "")
    if ida_e_volta:
        return f"{base} (ida)" if vez == 1 else f"{base} (volta)"
    return base


def _conferir_vasco(guanabara: list[Linha]) -> None:
    """Na Taça Guanabara todo mundo joga o mesmo número de vezes.

    Se o Vasco aparece menos que o clube que mais aparece, alguma linha dele
    não foi lida (o OCR comeu a data, por exemplo): melhor parar e avisar.
    """
    if not guanabara:
        return
    contagem: dict[str, int] = {}
    for linha in guanabara:
        for clube in (linha.mandante, linha.visitante):
            contagem[clube] = contagem.get(clube, 0) + 1
    if contagem.get("Vasco da Gama", 0) < max(contagem.values()):
        raise ErroFERJ(
            f"Taça Guanabara com {contagem.get('Vasco da Gama', 0)} jogo(s) do Vasco "
            f"lidos, mas outro clube tem {max(contagem.values())}: alguma linha não foi lida"
        )


# --- entrada ----------------------------------------------------------------

def _na_janela(jogo: Jogo, inicio: date, fim: date) -> bool:
    if jogo.dia is None:
        return True  # data a definir: ainda vai acontecer
    return jogo.dia <= fim and jogo.dia_ate >= inicio


def _baixar_pdf(sessao: requests.Session, url: str) -> bytes:
    partes = urlparse(url)
    host = partes.hostname or ""
    if partes.scheme != "https" or not (
        host == config.FERJ_HOST_PDF or host.endswith("." + config.FERJ_HOST_PDF)
    ):
        raise ErroFERJ(f"Link da tabela fora do site da FERJ: {url}")
    conteudo = _get(sessao, url).content
    if len(conteudo) > config.FERJ_PDF_MAXIMO or not conteudo.startswith(b"%PDF"):
        raise ErroFERJ(f"A tabela não é um PDF válido ({len(conteudo)} bytes): {url}")
    return conteudo


def buscar_todos(
    data_inicio: date,
    data_fim: date,
    sessao: requests.Session | None = None,
    hoje: date | None = None,
) -> list[Jogo]:
    """Jogos do Vasco no Carioca dentro da janela (data a definir também entra)."""
    hoje = hoje or date.today()
    propria = sessao is None
    sessao = sessao or requests.Session()
    sessao.headers.update({"User-Agent": config.USER_AGENT})
    try:
        pagina = _get(sessao, config.FERJ_DOCUMENTOS_URL).text
        tabelas = tabelas_por_ano(pagina)
        if not tabelas and config.FERJ_COMPETICAO not in _texto(pagina):
            raise ErroFERJ("A página de documentos mudou: a Série A profissional não aparece")
        jogos: list[Jogo] = []
        for ano in sorted(anos_de_interesse(hoje) & tabelas.keys()):
            url = tabelas[ano]
            log.info("FERJ: lendo a tabela %d (%s)", ano, url)
            do_ano = ler_tabela(_baixar_pdf(sessao, url), ano)
            jogos.extend(j for j in do_ano if _na_janela(j, data_inicio, data_fim))
        log.info("FERJ: %d jogo(s) do Vasco na janela", len(jogos))
        return jogos
    finally:
        if propria:
            sessao.close()
