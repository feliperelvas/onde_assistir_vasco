"""Leitura da tabela da FERJ, sem tocar na rede nem no pypdf."""

import json
import re
from dataclasses import replace
from datetime import date

import pytest
import requests

from vascotv import config, ferj
from vascotv.filtros import jogos_do_vasco
from vascotv.models import Jogo

from .conftest import FIXTURES


@pytest.fixture(scope="module")
def tabelas() -> dict:
    """Texto dos PDFs reais baixados em 06/12/2026 (ver "_origem" no arquivo)."""
    return json.loads((FIXTURES / "ferj_tabelas.json").read_text(encoding="utf-8"))


# --- tabela preliminar de 2027 (OCR) ----------------------------------------

def test_preliminar_tem_os_seis_jogos_do_vasco_na_guanabara(tabelas):
    jogos = ferj.ler_textos(tabelas["2027"], 2027)

    assert [(j.confronto, j.data, j.data_ate) for j in jogos] == [
        ("Vasco x Madureira", "13/01/2027", "14/01/2027"),
        ("Boavista x Vasco", "16/01/2027", "17/01/2027"),
        ("Vasco x Botafogo", "20/01/2027", "21/01/2027"),
        ("Fluminense x Vasco", "23/01/2027", "24/01/2027"),
        ("Americano x Vasco", "30/01/2027", "31/01/2027"),
        ("Vasco x Portuguesa", "06/02/2027", "07/02/2027"),
    ]
    assert [j.etapa for j in jogos] == [f"Taça Guanabara, {n}ª rodada" for n in range(1, 7)]


def test_preliminar_sem_horario_nem_tv(tabelas):
    primeiro = ferj.ler_textos(tabelas["2027"], 2027)[0]

    assert primeiro.hora == ""
    assert primeiro.transmissoes == ()
    assert primeiro.local == "São Januário"  # sem o "*" do laudo pendente
    # O OCR perdeu o número deste jogo; ele vem dos vizinhos (1 e 3).
    assert primeiro.num_jogo == "2"
    assert primeiro.em_casa
    assert primeiro.competicao == "Campeonato Carioca"
    assert primeiro.data_hora_curta == "13 ou 14/01 (qua ou qui), horário a definir"
    assert primeiro.inicio is None
    assert primeiro.data_exata is False


def test_jogos_da_ferj_passam_no_filtro_do_profissional(tabelas):
    jogos = ferj.ler_textos(tabelas["2027"], 2027)
    assert jogos_do_vasco(jogos) == jogos


def test_ids_estaveis_sem_depender_do_numero_do_jogo(tabelas):
    """O OCR pode perder o número numa versão e não na outra: o id não usa ele."""
    ids = [j.id_jogo for j in ferj.ler_textos(tabelas["2027"], 2027)]
    assert ids[0] == "ferj-2027-taca-guanabara-vasco-da-gama-madureira"
    assert len(set(ids)) == len(ids)


def test_ano_errado_e_erro(tabelas):
    with pytest.raises(ferj.ErroFERJ, match="é de 2027"):
        ferj.ler_textos(tabelas["2027"], 2028)


def test_linha_do_vasco_perdida_e_erro(tabelas):
    """Sem a linha Boavista x Vasco, o Vasco tem um jogo a menos que os outros."""
    paginas = [
        [re.sub(r"16-17/Jan(\s+Sáb/Dom\s+Boavista)", r"??/Jan\1", t) for t in textos]
        for textos in tabelas["2027"]
    ]
    with pytest.raises(ferj.ErroFERJ, match="alguma linha não foi lida"):
        ferj.ler_textos(paginas, 2027)


def test_pdf_sem_jogos_e_erro():
    with pytest.raises(ferj.ErroFERJ, match="Nenhum jogo"):
        ferj.ler_textos([["CAMPEONATO ESTADUAL SÉRIE A DE PROFISSIONAIS - 2027"]], 2027)


# --- tabela definitiva de 2026 (texto) --------------------------------------

def test_definitiva_tem_horario_tv_e_mata_mata(tabelas):
    jogos = ferj.ler_textos(tabelas["2026"], 2026)

    assert [(j.confronto, j.etapa) for j in jogos][-3:] == [
        ("Vasco x Volta Redonda", "Quartas de final"),
        ("Vasco x Fluminense", "Semifinal (ida)"),
        ("Fluminense x Vasco", "Semifinal (volta)"),
    ]
    primeiro = jogos[0]
    assert (primeiro.confronto, primeiro.data, primeiro.hora) == ("Vasco x Maricá", "15/01/2026", "21:30")
    assert primeiro.data_ate == ""
    assert primeiro.transmissoes == ("Premiere", "SporTV", "ge tv")
    assert primeiro.data_hora_curta == "15/01 (qui) 21:30"
    # Placar do jogo já disputado não vaza para o estádio.
    assert {j.local for j in jogos} == {"São Januário", "Maracanã", "Elcyr Resende", "Nilton Santos"}


# --- linhas soltas ----------------------------------------------------------

@pytest.mark.parametrize(
    "texto, esperado",
    [
        # Cirílico do OCR e ☑ no lugar do x.
        ("30 30-31/Jan Sáb/Dom Boavista ☑ Nova Iguaçи Elcyr Resende",
         ("Boavista", "Nova Iguaçu", "Elcyr Resende", "30/01/2027", "31/01/2027", "")),
        # Data a definir no lugar de data e dia.
        ("20 A Definir Flamengo x Madureira Maracana*",
         ("Flamengo", "Madureira", "Maracanã", "", "", "")),
        # Par de datas virando o mês.
        ("31/Jan-01/Fev Sáb/Dom Vasco da Gama Bangu A Definir",
         ("Vasco da Gama", "Bangu", "A definir", "31/01/2027", "01/02/2027", "")),
        # Horário "16h" e sem separador entre os times.
        ("5 14/jan Qua 16h Bangu Flamengo Moça Bonita",
         ("Bangu", "Flamengo", "Moça Bonita", "14/01/2027", "", "16:00")),
    ],
)
def test_ler_linha(texto, esperado):
    linha = ferj.ler_linha(texto, 2027)
    assert (linha.mandante, linha.visitante, linha.estadio, linha.data, linha.data_ate, linha.hora) == esperado


@pytest.mark.parametrize(
    "texto",
    ["Ref. Data Dia Hora Jogos Estádio", "1 2 2 3", "37 13-14/Fev Sáb/Dom A5 x B5",
     "Nos Pênaltis Vasco da Gama 5 x 3 Volta Redonda", "3º FINALISTA - VASCO DA GAMA SAF"],
)
def test_linha_que_nao_e_jogo(texto):
    assert ferj.ler_linha(texto, 2027) is None


def test_vasco_contra_clube_desconhecido_e_erro():
    with pytest.raises(ferj.ErroFERJ, match="FERJ_CLUBES"):
        ferj.ler_linha("2 13-14/Jan Qua/Qui Vasco da Gama x Clube Novo São Januário", 2027)


def test_tv_por_extenso_e_siglas_juntas():
    linha = ferj.ler_linha("40 20/fev Sex 20:00 Sampaio Corrêa 3 x2 Portuguesa Lourival Gomes Cariocão TV", 2026)
    assert (linha.estadio, linha.canais) == ("Lourival Gomes", ("Cariocão TV",))

    linha = ferj.ler_linha("57 01/mar Dom 18:00 Fluminense 1 x1 Vasco da Gama Maracanã TVG GETV/SPO XYZ", 2026)
    assert (linha.estadio, linha.canais) == ("Maracanã", ("SporTV", "TV Globo", "XYZ", "ge tv"))


# --- página de documentos ---------------------------------------------------

PAGINA = """
<select name="competicao"><option value="152">CAMPEONATO ESTADUAL SÉRIE A - PROFISSIONAL - 2027</option></select>
<article class="match-card documents-competition" data-documentos-codigo="152">
 <div class="match-competition">CAMPEONATO ESTADUAL SÉRIE A - PROFISSIONAL</div>
 <div class="match-heading"><span class="round-label"><strong>Temporada 2027</strong></span></div>
 <div class="match-actions">
  <a class="pdf-button" href="https://ferj360.com.br/carioca/uploads/regulamento.pdf"><span class="material-icons-round">gavel</span>Regulamento</a>
  <a class="pdf-button" href="https://ferj360.com.br/carioca/uploads/tabela2027.pdf"><span class="material-icons-round">calendar_month</span>Tabela</a>
 </div></article>
<article class="match-card documents-competition" data-documentos-codigo="99">
 <div class="match-competition">CAMPEONATO ESTADUAL SÉRIE A SUB 20</div>
 <div class="match-heading"><span class="round-label"><strong>Temporada 2027</strong></span></div>
 <div class="match-actions">
  <a class="pdf-button" href="https://ferj360.com.br/carioca/uploads/sub20.pdf"><span class="material-icons-round">calendar_month</span>Tabela</a>
 </div></article>
<article class="match-card documents-competition" data-documentos-codigo="83">
 <div class="match-competition">CAMPEONATO ESTADUAL SÉRIE A - PROFISSIONAL</div>
 <div class="match-heading"><span class="round-label"><strong>Temporada 2026</strong></span></div>
 <div class="match-actions">
  <a class="pdf-button" href="https://ferj360.com.br/carioca/uploads/tabela2026.pdf"><span class="material-icons-round">calendar_month</span>Tabela</a>
 </div></article>
"""


def test_tabela_de_cada_temporada_so_do_profissional():
    assert ferj.tabelas_por_ano(PAGINA) == {
        2027: "https://ferj360.com.br/carioca/uploads/tabela2027.pdf",
        2026: "https://ferj360.com.br/carioca/uploads/tabela2026.pdf",
    }


@pytest.mark.parametrize(
    "hoje, anos",
    [(date(2026, 12, 6), {2027}), (date(2027, 3, 1), {2027, 2028}), (date(2027, 7, 1), {2028})],
)
def test_anos_de_interesse(hoje, anos):
    assert ferj.anos_de_interesse(hoje) == anos


# --- buscar_todos com a rede simulada ---------------------------------------

class RespostaFalsa:
    def __init__(self, conteudo: bytes, status=200):
        self.content = conteudo
        self.text = conteudo.decode("utf-8", "replace")
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 500:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class SessaoFalsa:
    def __init__(self, respostas: dict):
        self.headers = {}
        self.respostas = respostas
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.respostas[url]


def _sessao(pagina=PAGINA, pdf=b"%PDF-1.7 ..."):
    return SessaoFalsa({
        config.FERJ_DOCUMENTOS_URL: RespostaFalsa(pagina.encode()),
        "https://ferj360.com.br/carioca/uploads/tabela2027.pdf": RespostaFalsa(pdf),
    })


def test_buscar_todos_le_so_a_temporada_que_interessa(tabelas, monkeypatch):
    monkeypatch.setattr(ferj, "textos_do_pdf", lambda conteudo: tabelas["2027"])
    sessao = _sessao()

    jogos = ferj.buscar_todos(date(2026, 11, 29), date(2027, 1, 20), sessao=sessao, hoje=date(2026, 12, 6))

    # 2026 já passou: nem é baixada. Da de 2027, só o que cai na janela.
    assert sessao.urls == [config.FERJ_DOCUMENTOS_URL, "https://ferj360.com.br/carioca/uploads/tabela2027.pdf"]
    assert [j.confronto for j in jogos] == ["Vasco x Madureira", "Boavista x Vasco", "Vasco x Botafogo"]


def test_jogo_com_data_em_par_entra_se_um_dos_dias_cai_na_janela(tabelas, monkeypatch):
    monkeypatch.setattr(ferj, "textos_do_pdf", lambda conteudo: tabelas["2027"])
    jogos = ferj.buscar_todos(date(2027, 1, 14), date(2027, 1, 16), sessao=_sessao(), hoje=date(2026, 12, 6))
    assert [j.confronto for j in jogos] == ["Vasco x Madureira", "Boavista x Vasco"]


def test_link_fora_do_site_da_ferj_e_recusado():
    pagina = PAGINA.replace("https://ferj360.com.br/carioca/uploads/tabela2027.pdf", "https://exemplo.com/t.pdf")
    with pytest.raises(ferj.ErroFERJ, match="fora do site"):
        ferj.buscar_todos(date(2026, 12, 1), date(2027, 12, 1), sessao=_sessao(pagina), hoje=date(2026, 12, 6))


def test_arquivo_que_nao_e_pdf_e_recusado():
    with pytest.raises(ferj.ErroFERJ, match="não é um PDF"):
        ferj.buscar_todos(
            date(2026, 12, 1), date(2027, 12, 1), sessao=_sessao(pdf=b"<html>"), hoje=date(2026, 12, 6)
        )


def test_pagina_irreconhecivel_e_erro():
    with pytest.raises(ferj.ErroFERJ, match="página de documentos mudou"):
        ferj.buscar_todos(
            date(2026, 12, 1), date(2027, 12, 1), sessao=_sessao("<html>manutenção</html>"), hoje=date(2026, 12, 6)
        )


def test_http_404_e_erro():
    sessao = SessaoFalsa({config.FERJ_DOCUMENTOS_URL: RespostaFalsa(b"", status=404)})
    with pytest.raises(ferj.ErroFERJ, match="HTTP 404"):
        ferj.buscar_todos(date(2026, 12, 1), date(2027, 12, 1), sessao=sessao, hoje=date(2026, 12, 6))


# --- modelo -----------------------------------------------------------------

def test_data_em_par_sobrevive_ao_snapshot(tabelas):
    jogo = ferj.ler_textos(tabelas["2027"], 2027)[0]
    assert Jogo.from_dict(jogo.to_dict()) == jogo


def test_jogo_sem_data_em_par_nao_ganha_campo_novo_no_snapshot(fazer_jogo):
    """Os jogos da CBF seguem gravados igual: nada de diff à toa no jogos.json."""
    assert "data_ate" not in fazer_jogo().to_dict()


def test_data_em_par_virando_o_mes(fazer_jogo):
    jogo = replace(fazer_jogo(data="31/01/2027", hora=""), data_ate="01/02/2027")
    assert jogo.data_hora_curta == "31/01 ou 01/02 (dom ou seg), horário a definir"


def test_data_exata_sem_horario(fazer_jogo):
    assert fazer_jogo(data="14/01/2027", hora="").data_hora_curta == "14/01 (qui), horário a definir"
