"""Cliente da API Ninjas: a Copa Sul-Americana e os buracos do Brasileirão na CBF.

Uma consulta por liga e temporada (`/v1/soccermatches?league=…&team=…&season=…`).
A consulta só pelo time traz apenas a liga nacional, por isso cada liga é pedida
à parte. A API não tem transmissão: os jogos daqui vêm com "Não informado".

Precisa da chave em APININJAS_KEY (plano grátis, 100 requisições/dia; o sync
gasta 6). Qualquer resposta fora do formato esperado vira ErroNinjas, que o
`sync` transforma em aviso no Telegram.
"""

from __future__ import annotations

import logging
import os
import re
import time
import unicodedata
from datetime import date, datetime

import requests

from . import config
from .espera import espera as calcular_espera
from .models import Jogo, Time

log = logging.getLogger(__name__)

PERNAS = {1: "ida", 2: "volta"}
# A API devolve no máximo isto por página; com mais, pede a seguinte (offset).
POR_PAGINA = 50


class ErroNinjas(RuntimeError):
    """A API Ninjas não respondeu de forma utilizável."""


def _get(sessao: requests.Session, params: dict) -> list:
    """GET com retry e backoff exponencial. Erro 4xx não é retentado, salvo o 429."""
    ultimo: Exception | None = None
    liga = params.get("league")
    for tentativa in range(config.TENTATIVAS):
        try:
            resposta = sessao.get(config.NINJAS_URL, params=params, timeout=config.TIMEOUT)
            if resposta.status_code == 429:
                raise requests.HTTPError(f"HTTP 429 ({liga})", response=resposta)
            if 400 <= resposta.status_code < 500:
                raise ErroNinjas(f"HTTP {resposta.status_code} ({liga}): {_motivo(resposta)}")
            resposta.raise_for_status()
            corpo = resposta.json()
            if not isinstance(corpo, list):
                raise ErroNinjas(f"Resposta inesperada ({liga}): {type(corpo).__name__}")
            return corpo
        except ErroNinjas:
            raise
        except (requests.RequestException, ValueError) as erro:
            ultimo = erro
            if tentativa < config.TENTATIVAS - 1:
                espera = calcular_espera(erro, tentativa)
                log.warning("Falha na API Ninjas (%s); nova tentativa em %ss", erro, espera)
                time.sleep(espera)
    raise ErroNinjas(f"{liga} falhou após {config.TENTATIVAS} tentativas: {ultimo}")


def _motivo(resposta: requests.Response) -> str:
    """A mensagem de erro da API ({"error": …}), sem nunca ecoar a chave."""
    try:
        return str(resposta.json().get("error"))[:200]
    except (ValueError, AttributeError):
        return "sem detalhe"


def _jogos_da_liga(sessao: requests.Session, liga: str, temporada: int) -> list[dict]:
    jogos: list[dict] = []
    while True:
        params = {"league": liga, "team": config.NINJAS_VASCO_ID, "season": temporada}
        if jogos:
            params["offset"] = len(jogos)
        pagina = _get(sessao, params)
        jogos += pagina
        if len(pagina) < POR_PAGINA:
            return jogos


# --- nomes ------------------------------------------------------------------
_SUFIXOS = {"saf", "fc", "ec", "sc", "ac", "afc"}


def chave_time(nome: str) -> str:
    """Nome comparável entre fontes: 'Coritiba SAF' e 'Coritiba' -> 'coritiba'."""
    nome = config.NINJAS_TIMES.get(nome, nome)
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    palavras = re.findall(r"[a-z0-9]+", sem_acento.lower())
    return " ".join(p for p in palavras if p not in _SUFIXOS)


def _slug(texto: str) -> str:
    return chave_time(texto).replace(" ", "-")


def _id_time(bruto: dict) -> str:
    return str(bruto["team_id"]).removeprefix("soccer-")


def _time(bruto: dict) -> Time:
    id_ninjas = str(bruto["team_id"])
    # O Vasco ganha o ID da CBF para que filtros e "em casa" funcionem igual; os
    # outros levam prefixo para nunca colidir com um ID da CBF.
    if id_ninjas == config.NINJAS_VASCO_ID:
        return Time(id=config.VASCO_ID, nome=bruto["name"])
    nome = bruto["name"]
    return Time(id=f"ninjas:{id_ninjas}", nome=config.NINJAS_TIMES.get(nome, nome))


# --- jogo -------------------------------------------------------------------
def _fase(bruto: dict) -> str:
    rodada = (bruto.get("round") or "").strip()
    if grupo := re.fullmatch(r"Group\s+(\w+)", rodada):
        fase = f"Fase de grupos · Grupo {grupo.group(1)}"
    else:
        fase = config.NINJAS_FASES.get(rodada, rodada)
    perna = PERNAS.get(bruto.get("leg"))
    return f"{fase} · {perna}" if fase and perna else fase


def _quando(bruto: dict) -> tuple[str, str]:
    """(data, hora) no horário de Brasília; vazios se o jogo foi adiado sem data."""
    if bruto.get("status") == "postponed":
        return "", ""
    if inicio := bruto.get("start_time"):
        utc = datetime.fromisoformat(str(inicio).replace("Z", "+00:00"))
        local = utc.astimezone(config.FUSO)
        return f"{local:%d/%m/%Y}", f"{local:%H:%M}"
    dia = date.fromisoformat(bruto["date"])
    return f"{dia:%d/%m/%Y}", ""


def _local(bruto: dict) -> str:
    estadio = bruto.get("venue") or {}
    nome = (estadio.get("name") or "").strip()
    cidade = (estadio.get("city") or "").strip()
    # O " - " é o separador que models.formatar_local entende.
    return f"{nome} - {cidade}" if nome and cidade else nome


def jogo_from_api(bruto: dict, liga: str) -> Jogo:
    data, hora = _quando(bruto)
    mandante, visitante = _time(bruto["home_team"]), _time(bruto["away_team"])
    temporada = bruto["season"]
    if liga in config.NINJAS_COMPLEMENTO:
        # Vestido de jogo da CBF, para render, filtros e troca de fonte não
        # precisarem saber de onde ele veio. A API não dá a rodada.
        campeonato_id, campeonato_nome, categoria_id, categoria_nome = config.NINJAS_COMPLEMENTO[liga]
        rodada = ""
        partes = [liga, temporada]
    else:
        campeonato_id, campeonato_nome = f"ninjas-{liga}", config.NINJAS_LIGAS[liga]
        categoria_id, categoria_nome = config.CATEGORIA_NINJAS, ""
        rodada = _fase(bruto)
        # A fase entra no id: o mesmo mandante x visitante pode se repetir no
        # mata-mata (em 2026, Vasco x Olimpia no grupo e nas oitavas). O id da
        # API traz a data, que muda quando o jogo é remarcado.
        partes = [liga, temporada, _slug(bruto.get("round") or "")]
    # O team_id da API ("soccer-boca-juniors") muda menos que o nome exibido.
    partes += [_id_time(bruto["home_team"]), _id_time(bruto["away_team"])]
    return Jogo(
        id_jogo="ninjas-" + "-".join(str(p) for p in partes if p),
        data=data,
        hora=hora,
        local=_local(bruto),
        rodada=rodada,
        grupo="",
        num_jogo="",
        mandante=mandante,
        visitante=visitante,
        transmissoes=(),
        campeonato_id=campeonato_id,
        campeonato_nome=campeonato_nome,
        categoria_id=categoria_id,
        categoria_nome=categoria_nome,
    )


def _temporadas(data_inicio: date, data_fim: date) -> range:
    """No máximo a temporada do início da janela e a seguinte.

    A janela de 400 dias chega a dois anos à frente, e a API recusa temporada
    tão distante ("season 2028 is out of range", HTTP 400). Nenhuma liga daqui
    publica a tabela com mais de um ano de antecedência.
    """
    return range(data_inicio.year, min(data_fim.year, data_inicio.year + 1) + 1)


def _na_janela(jogo: Jogo, data_inicio: date, data_fim: date) -> bool:
    # Adiado sem data nova continua: sumir com ele viraria "saiu do calendário".
    return jogo.dia is None or data_inicio <= jogo.dia <= data_fim


def buscar_todos(
    data_inicio: date,
    data_fim: date,
    sessao: requests.Session | None = None,
    chave: str | None = None,
) -> list[Jogo]:
    """Jogos do Vasco nas ligas de NINJAS_LIGAS e NINJAS_COMPLEMENTO na janela.

    Os do complemento vêm todos; quem descarta o que a CBF já tem é
    cli._unir_fontes.
    """
    chave = chave or os.environ.get("APININJAS_KEY", "").strip()
    if not chave:
        raise ErroNinjas("APININJAS_KEY não configurada")
    propria = sessao is None
    sessao = sessao or requests.Session()
    sessao.headers.update({"X-Api-Key": chave, "User-Agent": config.USER_AGENT})
    try:
        jogos: list[Jogo] = []
        for liga in (*config.NINJAS_LIGAS, *config.NINJAS_COMPLEMENTO):
            for temporada in _temporadas(data_inicio, data_fim):
                for bruto in _jogos_da_liga(sessao, liga, temporada):
                    if bruto.get("status") == "canceled":
                        continue
                    try:
                        jogo = jogo_from_api(bruto, liga)
                    except (KeyError, TypeError, ValueError) as erro:
                        raise ErroNinjas(
                            f"Formato inesperado do jogo {bruto.get('game_id')}: {erro!r}"
                        ) from erro
                    if _na_janela(jogo, data_inicio, data_fim):
                        jogos.append(jogo)
        log.info("API Ninjas: %d jogo(s) do Vasco na janela", len(jogos))
        return jogos
    finally:
        if propria:
            sessao.close()
