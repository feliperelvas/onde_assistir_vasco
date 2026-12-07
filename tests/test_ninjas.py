"""Leitura das respostas da API Ninjas, sem tocar na rede."""

import copy
import json
from datetime import date

import pytest
import requests

from vascotv import config, ninjas
from vascotv.filtros import jogos_do_vasco
from vascotv.render import mensagem_lembrete

from .conftest import FIXTURES

TODO_2026 = (date(2026, 1, 1), date(2026, 12, 31))


class RespostaFalsa:
    def __init__(self, corpo, status=200):
        self._corpo = corpo
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 500:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        if isinstance(self._corpo, Exception):
            raise self._corpo
        return self._corpo


class SessaoFalsa:
    """Responde por (liga, temporada); o que não estiver lá vem como []."""

    def __init__(self, respostas: dict):
        self.headers = {}
        self.respostas = respostas
        self.chamadas = []

    def get(self, url, params=None, timeout=None):
        assert url == config.NINJAS_URL
        self.chamadas.append(dict(params))
        resposta = self.respostas.get((params["league"], params["season"]), [])
        if callable(resposta):
            return resposta(params)
        return resposta if isinstance(resposta, RespostaFalsa) else RespostaFalsa(resposta)

    def close(self):
        pass


@pytest.fixture
def gravado() -> dict:
    """Respostas reais de 07/12/2026: a Sul-Americana inteira e parte do Brasileirão."""
    return json.loads((FIXTURES / "ninjas_api.json").read_text(encoding="utf-8"))


def _buscar(respostas, janela=TODO_2026, **kw):
    sessao = SessaoFalsa(respostas)
    jogos = ninjas.buscar_todos(*janela, sessao=sessao, chave="chave-de-teste", **kw)
    return jogos, sessao


def _por_id(jogos):
    return {jogo.id_jogo: jogo for jogo in jogos}


# --- leitura ----------------------------------------------------------------
def test_sul_americana_de_2026(gravado):
    jogos, _ = _buscar({("sudamericana", 2026): gravado["sudamericana"]})

    assert len(jogos) == 14
    volta = _por_id(jogos)["ninjas-sudamericana-2026-semifinals-vasco-da-gama-boca-juniors"]
    assert volta.confronto == "Vasco x Boca Juniors"
    # 00:30 UTC do dia 21 é 21:30 de Brasília do dia 20.
    assert volta.data_hora_curta == "20/10 (ter) 21:30"
    assert volta.competicao_e_etapa == "Copa Sul-Americana — Semifinal · volta"
    assert volta.local_formatado == "Estadio do Maracana — Rio de Janeiro"
    assert volta.onde_assistir == "Não informado"
    assert volta.em_casa


def test_fases_de_grupo_e_mata_mata(gravado):
    jogos, _ = _buscar({("sudamericana", 2026): gravado["sudamericana"]})
    etapas = [jogo.etapa for jogo in sorted(jogos, key=lambda j: j.ordem)]

    assert etapas[:6] == ["Fase de grupos · Grupo G"] * 6
    assert etapas[6:] == [
        "Playoffs das oitavas · ida",
        "Playoffs das oitavas · volta",
        "Oitavas de final · ida",
        "Oitavas de final · volta",
        "Quartas de final · ida",
        "Quartas de final · volta",
        "Semifinal · ida",
        "Semifinal · volta",
    ]


def test_ids_nao_repetem_quando_o_confronto_volta_no_mata_mata(gravado):
    """Em 2026 foi Vasco x Olimpia no grupo e de novo nas oitavas."""
    jogos, _ = _buscar({("sudamericana", 2026): gravado["sudamericana"]})

    assert len(_por_id(jogos)) == 14
    assert "ninjas-sudamericana-2026-group-g-vasco-da-gama-club-olimpia" in _por_id(jogos)
    assert "ninjas-sudamericana-2026-round-of-16-vasco-da-gama-club-olimpia" in _por_id(jogos)


def test_id_nao_muda_quando_o_jogo_e_remarcado(gravado):
    """O game_id da API traz a data; o nosso não, para o diff ver 'remarcado'."""
    bruto = gravado["sudamericana"][-1]
    remarcado = dict(bruto, date="2026-10-27", start_time="2026-10-28T00:30:00Z")

    antes = ninjas.jogo_from_api(bruto, "sudamericana")
    depois = ninjas.jogo_from_api(remarcado, "sudamericana")

    assert antes.id_jogo == depois.id_jogo
    assert depois.data == "27/10/2026"


def test_vasco_ganha_o_id_da_cbf(gravado):
    jogos, _ = _buscar({("sudamericana", 2026): gravado["sudamericana"]})

    assert jogos_do_vasco(jogos) == sorted(jogos, key=lambda j: (j.ordem.timestamp(), j.id_jogo))
    assert all(config.VASCO_ID in (j.mandante.id, j.visitante.id) for j in jogos)
    assert all(j.categoria_id == config.CATEGORIA_NINJAS for j in jogos)


def test_brasileirao_vem_vestido_de_cbf(gravado):
    jogos, _ = _buscar({("brasileirao", 2026): gravado["brasileirao"]})

    chape = _por_id(jogos)["ninjas-brasileirao-2026-chapecoense-vasco-da-gama"]
    assert (chape.campeonato_id, chape.categoria_id) == ("42", "1")
    assert chape.competicao_e_etapa == "Brasileirão · Série A"
    assert chape.data_hora_curta == "14/11 (sáb) 20:30"
    # A grafia da CBF, para a mensagem e para casar com o jogo de lá.
    galo = _por_id(jogos)["ninjas-brasileirao-2026-atletico-mg-vasco-da-gama"]
    assert galo.mandante.nome == "Atlético Mineiro"


@pytest.mark.parametrize(
    "nome, chave",
    [
        ("Coritiba SAF", "coritiba"),
        ("Santos FC", "santos"),
        ("Atlético-MG", "atletico mineiro"),
        ("Atlético Mineiro", "atletico mineiro"),
        ("Grêmio", "gremio"),
        ("Red Bull Bragantino", "red bull bragantino"),
    ],
)
def test_chave_time_casa_as_grafias_da_cbf(nome, chave):
    assert ninjas.chave_time(nome) == chave


def test_jogo_adiado_fica_sem_data(gravado):
    bruto = dict(gravado["sudamericana"][0], status="postponed")

    jogo = ninjas.jogo_from_api(bruto, "sudamericana")

    assert (jogo.data, jogo.hora) == ("", "")
    assert jogo.data_hora_curta == "data a definir"


def test_sem_horario_usa_so_o_dia(gravado):
    bruto = dict(gravado["sudamericana"][0], start_time=None)

    jogo = ninjas.jogo_from_api(bruto, "sudamericana")

    assert (jogo.data, jogo.hora) == ("07/04/2026", "")


def test_jogo_cancelado_nao_entra(gravado):
    lista = copy.deepcopy(gravado["sudamericana"])
    lista[0]["status"] = "canceled"

    jogos, _ = _buscar({("sudamericana", 2026): lista})

    assert len(jogos) == 13


def test_mensagem_de_lembrete(gravado):
    jogos, _ = _buscar({("sudamericana", 2026): gravado["sudamericana"]})
    volta = _por_id(jogos)["ninjas-sudamericana-2026-semifinals-vasco-da-gama-boca-juniors"]

    mensagem = mensagem_lembrete([volta])

    assert "Copa Sul-Americana — Semifinal · volta" in mensagem
    assert "Não informado" in mensagem


# --- consultas --------------------------------------------------------------
def test_pede_cada_liga_em_cada_ano_da_janela(gravado):
    # A janela real (400 dias) chega a 2028, que a API recusa.
    _, sessao = _buscar({}, janela=(date(2026, 11, 30), date(2028, 1, 4)))

    pedidos = {(c["league"], c["season"]) for c in sessao.chamadas}
    ligas = {*config.NINJAS_LIGAS, *config.NINJAS_COMPLEMENTO}
    assert pedidos == {(liga, ano) for liga in ligas for ano in (2026, 2027)}
    assert all(c["team"] == config.NINJAS_VASCO_ID for c in sessao.chamadas)


def test_filtra_a_janela(gravado):
    jogos, _ = _buscar(
        {("sudamericana", 2026): gravado["sudamericana"]},
        janela=(date(2026, 9, 1), date(2026, 12, 31)),
    )

    assert {j.dia.month for j in jogos} == {9, 10}


def test_pagina_quando_vem_cheio(gravado):
    um = gravado["sudamericana"][0]
    cheia = [dict(um, home_team=dict(um["home_team"], name=f"Time {i}")) for i in range(50)]

    def paginado(params):
        return RespostaFalsa(cheia if "offset" not in params else [gravado["sudamericana"][1]])

    jogos, sessao = _buscar({("sudamericana", 2026): paginado})

    assert len(jogos) == 51
    assert [c.get("offset") for c in sessao.chamadas if c["league"] == "sudamericana"] == [None, 50]


def test_sem_chave_e_erro(monkeypatch):
    monkeypatch.delenv("APININJAS_KEY", raising=False)

    with pytest.raises(ninjas.ErroNinjas, match="APININJAS_KEY"):
        ninjas.buscar_todos(*TODO_2026, sessao=SessaoFalsa({}))


def test_chave_vai_no_cabecalho(monkeypatch):
    monkeypatch.setenv("APININJAS_KEY", "do-ambiente")
    sessao = SessaoFalsa({})

    ninjas.buscar_todos(*TODO_2026, sessao=sessao)

    assert sessao.headers["X-Api-Key"] == "do-ambiente"


def test_erro_4xx_traz_a_mensagem_da_api_sem_retentar():
    resposta = RespostaFalsa({"error": "Invalid API Key."}, status=401)

    with pytest.raises(ninjas.ErroNinjas, match="HTTP 401.*Invalid API Key") as erro:
        _buscar({("sudamericana", 2026): resposta})

    assert "chave-de-teste" not in str(erro.value)


def test_resposta_que_nao_e_lista_e_erro():
    with pytest.raises(ninjas.ErroNinjas, match="Resposta inesperada"):
        _buscar({("sudamericana", 2026): RespostaFalsa({"jogos": []})})


def test_formato_inesperado_vira_erro(gravado):
    quebrado = copy.deepcopy(gravado["sudamericana"])
    del quebrado[0]["home_team"]

    with pytest.raises(ninjas.ErroNinjas, match="Formato inesperado"):
        _buscar({("sudamericana", 2026): quebrado})
