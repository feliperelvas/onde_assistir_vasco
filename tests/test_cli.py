"""Comportamento dos comandos, com a API e o Telegram substituídos."""

from datetime import date, datetime

import pytest

from dataclasses import replace

from vascotv import cbf, cli, config, diff, ferj, ninjas, storage, telegram


class _RelogioParado(datetime):
    """Os jogos da fixture são de outubro/2026; com o relógio real eles viram
    passado e o diff deixa de avisar sobre eles."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 9, 28, 10, 0, tzinfo=tz or config.FUSO)


# Uma terça: com a data real, numa segunda o lembrete mandaria também o resumo
# semanal e os testes de lembrete mudariam de resultado conforme o dia.
TERCA = date(2026, 10, 6)
SEGUNDA = date(2026, 10, 5)


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    """Redireciona o estado para tmp_path e captura o que iria ao Telegram."""
    enviadas: list[str] = []
    monkeypatch.setattr(config, "SNAPSHOT_PATH", tmp_path / "jogos.json")
    monkeypatch.setattr(config, "LEMBRETES_PATH", tmp_path / "lembretes.json")
    monkeypatch.setattr(config, "ALERTAS_PATH", tmp_path / "alertas.json")
    monkeypatch.setattr(config, "RESUMO_PATH", tmp_path / "resumo_semanal.json")
    monkeypatch.setattr(cli, "_hoje", lambda: TERCA)
    monkeypatch.setattr(telegram, "enviar", lambda texto, **kw: enviadas.append(texto))
    monkeypatch.setattr(diff, "datetime", _RelogioParado)
    # Os testes que precisam da API Ninjas sobrescrevem; os outros não tocam a rede.
    monkeypatch.setattr(ninjas, "buscar_todos", lambda *a, **kw: [])
    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [])
    return enviadas


def _com_api(monkeypatch, jogos):
    monkeypatch.setattr(cbf, "buscar_todos", lambda *a, **kw: list(jogos))


# --- sync -------------------------------------------------------------------
def test_primeira_execucao_grava_sem_notificar(ambiente, monkeypatch, jogos):
    """Notificar na carga inicial despejaria o calendário inteiro no chat."""
    _com_api(monkeypatch, jogos)

    assert cli.main(["sync"]) == 0

    assert ambiente == []
    assert len(storage.carregar_snapshot()) == 2


def test_sync_sem_mudanca_fica_calado(ambiente, monkeypatch, jogos):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])

    assert cli.main(["sync"]) == 0
    assert ambiente == []


def test_sync_notifica_horario_remarcado(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])

    remarcado = [
        fazer_jogo(hora="21:30") if j.id_jogo == "832172" else j
        for j in storage.carregar_snapshot()
    ]
    monkeypatch.setattr(cbf, "buscar_todos", lambda *a, **kw: remarcado)

    assert cli.main(["sync"]) == 0

    (mensagem,) = ambiente
    assert "20:30</s> → <b>21:30" in mensagem


def test_dry_run_nao_envia_nem_grava(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])
    antes = config.SNAPSHOT_PATH.read_text(encoding="utf-8")

    monkeypatch.setattr(cbf, "buscar_todos", lambda *a, **kw: [fazer_jogo(hora="21:30")])
    assert cli.main(["sync", "--dry-run"]) == 0

    assert ambiente == []
    assert config.SNAPSHOT_PATH.read_text(encoding="utf-8") == antes


def test_falha_da_api_devolve_codigo_de_erro(ambiente, monkeypatch):
    def explode(*a, **kw):
        raise cbf.ErroCBF("API fora do ar")

    monkeypatch.setattr(cbf, "buscar_todos", explode)

    assert cli.main(["sync"]) == 1


BOCA = "ninjas-sudamericana-2026-semifinals-vasco-da-gama-boca-juniors"


def _boca(fazer_jogo, **alteracoes):
    base = dict(
        id_jogo=BOCA,
        data="20/10/2026",
        hora="21:30",
        rodada="Semifinal · volta",
        local="Estadio do Maracana - Rio de Janeiro",
        mandante={"id": config.VASCO_ID, "nome": "Vasco da Gama"},
        visitante={"id": "ninjas:soccer-boca-juniors", "nome": "Boca Juniors"},
        transmissoes=[],
        competicao={
            "campeonato_id": "ninjas-sudamericana",
            "campeonato_nome": "Copa Sul-Americana",
            "categoria_id": "ninjas",
        },
    )
    base.update(alteracoes)
    return fazer_jogo(**base)


def _ninjas_devolve(monkeypatch, *lista):
    monkeypatch.setattr(ninjas, "buscar_todos", lambda *a, **kw: list(lista))


def _ninjas_falha(monkeypatch):
    def explode(*a, **kw):
        raise ninjas.ErroNinjas("HTTP 401 (sudamericana): Invalid API Key.")

    monkeypatch.setattr(ninjas, "buscar_todos", explode)


def test_jogo_novo_da_sul_americana_e_notificado(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])

    _ninjas_devolve(monkeypatch, _boca(fazer_jogo))
    assert cli.main(["sync"]) == 0

    (mensagem,) = ambiente
    assert "Jogo novo no calendário" in mensagem
    assert "Copa Sul-Americana — Semifinal · volta" in mensagem
    assert "Não informado" in mensagem
    assert "desconhecida" not in mensagem


def test_falha_da_api_ninjas_avisa_uma_vez_e_segue_com_a_cbf(ambiente, monkeypatch, jogos, fazer_jogo):
    """A API Ninjas é complementar; cair não pode derrubar a CBF."""
    _com_api(monkeypatch, jogos)
    _ninjas_devolve(monkeypatch, _boca(fazer_jogo))
    cli.main(["sync"])

    _ninjas_falha(monkeypatch)
    remarcado = [fazer_jogo(hora="21:30") if j.id_jogo == "832172" else j for j in jogos]
    monkeypatch.setattr(cbf, "buscar_todos", lambda *a, **kw: remarcado)

    assert cli.main(["sync"]) == 0
    aviso, calendario = ambiente
    assert "Problema ao consultar a API Ninjas" in aviso
    assert "Os jogos da Sul-Americana ficam como estavam" in aviso
    # A CBF seguiu normal e o jogo da API Ninjas não foi dado como removido.
    assert "20:30</s> → <b>21:30" in calendario
    assert "saiu do calendário" not in calendario
    assert BOCA in {j.id_jogo for j in storage.carregar_snapshot()}

    # Segunda falha seguida: sem aviso repetido.
    assert cli.main(["sync"]) == 0
    assert len(ambiente) == 2


def test_api_ninjas_voltando_avisa(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])
    _ninjas_falha(monkeypatch)
    cli.main(["sync"])

    _ninjas_devolve(monkeypatch)
    assert cli.main(["sync"]) == 0

    assert "A API Ninjas voltou a responder" in ambiente[-1]
    assert "A Sul-Americana volta a ser atualizada" in ambiente[-1]
    assert not config.ALERTAS_PATH.exists()


def test_falha_no_envio_preserva_o_snapshot_antigo(ambiente, monkeypatch, jogos, fazer_jogo):
    """Se a mensagem não saiu, o snapshot não pode avançar: senão o aviso se perde
    para sempre e a próxima execução acharia que nada mudou."""
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])
    antes = config.SNAPSHOT_PATH.read_text(encoding="utf-8")

    def falha(*a, **kw):
        raise telegram.ErroTelegram("Telegram fora do ar")

    monkeypatch.setattr(telegram, "enviar", falha)
    monkeypatch.setattr(cbf, "buscar_todos", lambda *a, **kw: [fazer_jogo(hora="21:30")])

    assert cli.main(["sync"]) == 1
    assert config.SNAPSHOT_PATH.read_text(encoding="utf-8") == antes


# --- buracos do Brasileirão na CBF --------------------------------------------
CHAPE = "ninjas-brasileirao-2026-chapecoense-vasco-da-gama"


def _chape(fazer_jogo, **alteracoes):
    """Como a API Ninjas entrega o jogo adiado que a CBF não publicou (sem rodada)."""
    base = dict(
        id_jogo=CHAPE,
        data="14/11/2026",
        hora="20:30",
        rodada="",
        local="Arena Condá - Chapecó",
        mandante={"id": "ninjas:soccer-chapecoense", "nome": "Chapecoense"},
        visitante={"id": config.VASCO_ID, "nome": "Vasco da Gama"},
        transmissoes=[],
    )
    base.update(alteracoes)
    return fazer_jogo(**base)


def _chape_na_cbf(fazer_jogo, **alteracoes):
    base = dict(
        id_jogo="831999",
        data="14/11/2026",
        hora="20:30",
        rodada="21",
        local="Arena Condá - Chapeco - SC",
        mandante={"id": "20010", "nome": "Chapecoense Saf"},
        transmissoes=[{"nome": "Sportv"}, {"nome": "Premiere"}],
    )
    base.update(alteracoes)
    return fazer_jogo(**base)


def _vasco_x_chape_na_cbf(fazer_jogo):
    """O returno, em São Januário: a CBF já conhece a Chapecoense na temporada."""
    return _chape_na_cbf(
        fazer_jogo,
        id_jogo="831500",
        data="10/05/2026",
        rodada="5",
        mandante={"id": config.VASCO_ID, "nome": "Vasco da Gama Saf"},
        visitante={"id": "20010", "nome": "Chapecoense Saf"},
    )


def test_confronto_que_falta_na_cbf_vem_da_api_ninjas(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])

    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))
    assert cli.main(["sync"]) == 0

    (mensagem,) = ambiente
    assert "Jogo novo no calendário" in mensagem
    assert "Chapecoense x Vasco" in mensagem
    # Sem rodada conhecida, a linha fica só com a competição, sem travessão solto.
    assert "🏆 Brasileirão · Série A\n" in mensagem


def test_confronto_que_a_cbf_tem_ignora_a_api_ninjas(ambiente, monkeypatch, fazer_jogo):
    """Remarcação que só a API Ninjas refletiu: a CBF manda, sem jogo duplicado."""
    _com_api(monkeypatch, [_chape_na_cbf(fazer_jogo, data="12/11/2026")])
    cli.main(["sync"])
    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))

    assert cli.main(["sync"]) == 0

    assert ambiente == []
    assert [j.id_jogo for j in storage.carregar_snapshot()] == ["831999"]


def test_o_returno_nao_conta_como_o_mesmo_confronto(ambiente, monkeypatch, fazer_jogo):
    """Mandante e visitante trocados são o outro jogo da temporada."""
    _com_api(monkeypatch, [_vasco_x_chape_na_cbf(fazer_jogo)])
    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))

    cli.main(["sync"])

    assert {j.id_jogo for j in storage.carregar_snapshot()} == {"831500", CHAPE}


def test_nome_que_nao_casa_no_dia_de_jogo_da_cbf_e_ignorado(ambiente, monkeypatch, fazer_jogo):
    """Grafia desconhecida viraria jogo duplicado; o dia ocupado segura (e vai ao log)."""
    _com_api(monkeypatch, [_chape_na_cbf(fazer_jogo)])
    _ninjas_devolve(
        monkeypatch,
        _chape(fazer_jogo, mandante={"id": "ninjas:soccer-chapecoense", "nome": "Chape"}),
    )

    cli.main(["sync"])

    assert [j.id_jogo for j in storage.carregar_snapshot()] == ["831999"]


def test_mesmo_confronto_de_outro_ano_nao_conta(ambiente, monkeypatch, fazer_jogo):
    """A janela de 400 dias pega a tabela do ano seguinte; o confronto de lá é outro."""
    _com_api(monkeypatch, [_chape_na_cbf(fazer_jogo, data="14/07/2027")])
    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))

    cli.main(["sync"])

    assert len(storage.carregar_snapshot()) == 2


def test_cbf_publicar_o_jogo_troca_a_fonte_em_silencio(ambiente, monkeypatch, fazer_jogo):
    _com_api(monkeypatch, [])
    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))
    cli.main(["sync"])
    storage.salvar_lembretes({CHAPE})

    _com_api(monkeypatch, [_chape_na_cbf(fazer_jogo, transmissoes=[])])
    assert cli.main(["sync"]) == 0

    assert ambiente == []
    assert [j.id_jogo for j in storage.carregar_snapshot()] == ["831999"]
    assert "831999" in storage.carregar_lembretes()


def test_troca_de_fonte_ainda_avisa_mudanca_real(ambiente, monkeypatch, fazer_jogo):
    _com_api(monkeypatch, [])
    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))
    cli.main(["sync"])

    _com_api(monkeypatch, [_chape_na_cbf(fazer_jogo, hora="21:00")])
    assert cli.main(["sync"]) == 0

    (mensagem,) = ambiente
    assert "20:30</s> → <b>21:00" in mensagem
    assert "Premiere, Sportv" in mensagem
    assert "saiu do calendário" not in mensagem
    assert "Jogo novo" not in mensagem


def test_falha_da_api_ninjas_nao_duplica_jogo_que_a_cbf_publicou(ambiente, monkeypatch, fazer_jogo):
    _com_api(monkeypatch, [])
    _ninjas_devolve(monkeypatch, _chape(fazer_jogo))
    cli.main(["sync"])

    _ninjas_falha(monkeypatch)
    _com_api(monkeypatch, [_chape_na_cbf(fazer_jogo)])
    cli.main(["sync"])

    assert [j.id_jogo for j in storage.carregar_snapshot()] == ["831999"]


# --- lembrete ---------------------------------------------------------------
@pytest.fixture
def jogo_de_hoje(fazer_jogo):
    return fazer_jogo(data=TERCA.strftime("%d/%m/%Y"))


def test_lembrete_avisa_o_jogo_de_hoje(ambiente, jogo_de_hoje):
    storage.salvar_snapshot([jogo_de_hoje])

    assert cli.main(["lembrete"]) == 0

    (mensagem,) = ambiente
    assert "Hoje tem Vasco" in mensagem
    assert "Botafogo x Vasco" in mensagem


def test_lembrete_nao_repete(ambiente, jogo_de_hoje):
    """Idempotência: o cron pode disparar duas vezes, ou eu rodar na mão."""
    storage.salvar_snapshot([jogo_de_hoje])
    cli.main(["lembrete"])

    assert cli.main(["lembrete"]) == 0
    assert len(ambiente) == 1


def test_lembrete_calado_quando_nao_tem_jogo(ambiente, fazer_jogo):
    storage.salvar_snapshot([fazer_jogo(data="07/10/2099")])

    assert cli.main(["lembrete"]) == 0
    assert ambiente == []


def test_lembrete_sem_snapshot_falha_com_clareza(ambiente):
    assert cli.main(["lembrete"]) == 1
    assert ambiente == []


def test_lembrete_dry_run_nao_marca_como_enviado(ambiente, jogo_de_hoje):
    storage.salvar_snapshot([jogo_de_hoje])

    cli.main(["lembrete", "--dry-run"])

    assert storage.carregar_lembretes() == set()


def test_lembretes_antigos_sao_podados(ambiente, jogo_de_hoje, fazer_jogo):
    """O arquivo não pode crescer para sempre."""
    storage.salvar_lembretes({"id-de-temporada-passada"})
    storage.salvar_snapshot([jogo_de_hoje])

    cli.main(["lembrete"])

    assert storage.carregar_lembretes() == {jogo_de_hoje.id_jogo}


# --- resumo semanal ----------------------------------------------------------
@pytest.fixture
def semana_com_jogos(fazer_jogo):
    """Dois jogos na semana de 05 a 11/10 (fora de ordem) e um em cada vizinha."""
    return [
        fazer_jogo(id_jogo="sab", data="10/10/2026", hora="16:00"),
        fazer_jogo(id_jogo="ter", data="06/10/2026", hora="20:30"),
        fazer_jogo(id_jogo="dom-anterior", data="04/10/2026"),
        fazer_jogo(id_jogo="seg-seguinte", data="12/10/2026"),
    ]


def test_segunda_manda_resumo_da_semana(ambiente, monkeypatch, semana_com_jogos):
    storage.salvar_snapshot(semana_com_jogos)
    monkeypatch.setattr(cli, "_hoje", lambda: SEGUNDA)

    assert cli.main(["lembrete"]) == 0

    (mensagem,) = ambiente
    assert "Semana do Vasco (05/10 a 11/10)</b> — 2 jogos" in mensagem
    assert mensagem.index("06/10 (ter) 20:30") < mensagem.index("10/10 (sáb) 16:00")
    assert "04/10" not in mensagem and "12/10" not in mensagem


def test_resumo_vem_antes_do_lembrete_quando_tem_jogo_na_segunda(
    ambiente, monkeypatch, fazer_jogo
):
    storage.salvar_snapshot([fazer_jogo(data="05/10/2026")])
    monkeypatch.setattr(cli, "_hoje", lambda: SEGUNDA)

    cli.main(["lembrete"])

    resumo, lembrete = ambiente
    assert "Semana do Vasco" in resumo
    assert "Hoje tem Vasco" in lembrete


def test_resumo_nao_repete_nos_crons_reserva(ambiente, monkeypatch, semana_com_jogos):
    storage.salvar_snapshot(semana_com_jogos)
    monkeypatch.setattr(cli, "_hoje", lambda: SEGUNDA)
    cli.main(["lembrete"])

    assert cli.main(["lembrete"]) == 0
    assert len(ambiente) == 1


def test_resumo_so_na_segunda(ambiente, semana_com_jogos):
    storage.salvar_snapshot(semana_com_jogos)

    cli.main(["lembrete"])  # terça, dia do jogo "ter"

    (mensagem,) = ambiente
    assert "Hoje tem Vasco" in mensagem


def test_semana_sem_jogos_avisa(ambiente, monkeypatch, fazer_jogo):
    storage.salvar_snapshot([fazer_jogo(data="07/10/2099")])
    monkeypatch.setattr(cli, "_hoje", lambda: SEGUNDA)

    cli.main(["lembrete"])

    (mensagem,) = ambiente
    assert "Nenhum jogo do Vasco nesta semana" in mensagem


def test_resumo_dry_run_nao_marca_como_enviado(ambiente, monkeypatch, semana_com_jogos):
    storage.salvar_snapshot(semana_com_jogos)
    monkeypatch.setattr(cli, "_hoje", lambda: SEGUNDA)

    cli.main(["lembrete", "--dry-run"])

    assert storage.carregar_ultimo_resumo() is None


def test_comando_semana_funciona_em_qualquer_dia_sem_gravar(ambiente, semana_com_jogos):
    storage.salvar_snapshot(semana_com_jogos)

    assert cli.main(["semana"]) == 0
    assert cli.main(["semana"]) == 0

    assert len(ambiente) == 2
    assert "Semana do Vasco (05/10 a 11/10)" in ambiente[0]
    assert not config.RESUMO_PATH.exists()


# --- testar -----------------------------------------------------------------
def test_testar_envia_uma_mensagem_sem_tocar_api_nem_estado(ambiente, monkeypatch):
    def api_proibida(*a, **kw):
        raise AssertionError("testar não deve consultar a CBF")

    monkeypatch.setattr(cbf, "buscar_todos", api_proibida)

    assert cli.main(["testar"]) == 0

    (mensagem,) = ambiente
    assert "Teste do monitor do Vasco" in mensagem
    assert not config.SNAPSHOT_PATH.exists()


def test_testar_dry_run_nao_envia(ambiente, capsys):
    assert cli.main(["testar", "--dry-run"]) == 0

    assert ambiente == []
    assert "Teste do monitor do Vasco" in capsys.readouterr().out


# --- Carioca (FERJ) -----------------------------------------------------------

def _carioca(fazer_jogo, data="13/01/2027", data_ate="14/01/2027", **alteracoes):
    """Como sai da tabela preliminar: data em par, sem horário nem TV."""
    base = dict(
        id_jogo="ferj-2027-taca-guanabara-vasco-da-gama-madureira",
        data=data,
        hora="",
        rodada="Taça Guanabara, 1ª rodada",
        local="São Januário",
        mandante={"id": config.VASCO_ID, "nome": "Vasco da Gama"},
        visitante={"id": "ferj-madureira", "nome": "Madureira"},
        transmissoes=[],
        competicao={
            "campeonato_id": config.FERJ_CAMPEONATO_ID,
            "campeonato_nome": config.FERJ_CAMPEONATO_NOME,
            "categoria_id": config.CATEGORIA_FERJ,
        },
    )
    base.update(alteracoes)
    return replace(fazer_jogo(**base), data_ate=data_ate)


def test_jogo_novo_do_carioca_e_notificado(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    cli.main(["sync"])

    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [_carioca(fazer_jogo)])
    assert cli.main(["sync"]) == 0

    (mensagem,) = ambiente
    assert "Jogo novo no calendário" in mensagem
    assert "Vasco x Madureira" in mensagem
    assert "Campeonato Carioca — Taça Guanabara, 1ª rodada" in mensagem
    assert "13 ou 14/01 (qua ou qui), horário a definir" in mensagem
    assert "desconhecida" not in mensagem


def test_carioca_ganhando_data_e_horario_avisa(ambiente, monkeypatch, fazer_jogo):
    _com_api(monkeypatch, [])
    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [_carioca(fazer_jogo)])
    cli.main(["sync"])

    definido = _carioca(fazer_jogo, data="14/01/2027", data_ate="", hora="21:30",
                        transmissoes=[{"nome": "SporTV"}])
    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [definido])
    assert cli.main(["sync"]) == 0

    (mensagem,) = ambiente
    assert "data: <s>13/01/2027 ou 14/01/2027</s> → <b>14/01/2027</b>" in mensagem
    assert "horário: <s>—</s> → <b>21:30</b>" in mensagem
    assert "transmissão: <s>Não informado</s> → <b>SporTV</b>" in mensagem


def test_falha_da_ferj_avisa_e_mantem_o_carioca(ambiente, monkeypatch, jogos, fazer_jogo):
    _com_api(monkeypatch, jogos)
    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [_carioca(fazer_jogo)])
    cli.main(["sync"])

    def explode(*a, **kw):
        raise ferj.ErroFERJ("Linha do Vasco ilegível")

    monkeypatch.setattr(ferj, "buscar_todos", explode)
    assert cli.main(["sync"]) == 0

    (aviso,) = ambiente
    assert "Problema ao consultar a FERJ" in aviso
    assert "Os jogos do Carioca ficam como estavam" in aviso
    assert "ferj-2027-taca-guanabara-vasco-da-gama-madureira" in {
        j.id_jogo for j in storage.carregar_snapshot()
    }

    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [_carioca(fazer_jogo)])
    cli.main(["sync"])
    assert "A FERJ voltou a responder" in ambiente[-1]
    assert "O Carioca volta a ser atualizado" in ambiente[-1]


def test_carioca_com_data_em_par_que_passou_nao_vira_jogo_removido(ambiente, monkeypatch, fazer_jogo):
    """O relógio dos testes está em 28/09/2026; jogo de 20 ou 21/09 já passou."""
    _com_api(monkeypatch, [])
    velho = _carioca(fazer_jogo, data="20/09/2026", data_ate="21/09/2026")
    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [velho])
    cli.main(["sync"])

    monkeypatch.setattr(ferj, "buscar_todos", lambda *a, **kw: [])
    assert cli.main(["sync"]) == 0
    assert ambiente == []


def test_lembrete_nao_avisa_jogo_com_data_em_par(ambiente, fazer_jogo):
    """"13 ou 14/01" não é "hoje tem Vasco" em nenhum dos dois dias."""
    storage.salvar_snapshot([_carioca(fazer_jogo, data=TERCA.strftime("%d/%m/%Y"), data_ate="07/10/2026")])
    assert cli.main(["lembrete"]) == 0
    assert ambiente == []


def test_lembrete_avisa_jogo_de_hoje_sem_horario(ambiente, fazer_jogo):
    storage.salvar_snapshot([_carioca(fazer_jogo, data=TERCA.strftime("%d/%m/%Y"), data_ate="")])
    assert cli.main(["lembrete"]) == 0
    (mensagem,) = ambiente
    assert "Hoje tem Vasco" in mensagem
    assert "horário a definir" in mensagem


def test_resumo_inclui_jogo_com_data_em_par(ambiente, monkeypatch, semana_com_jogos, fazer_jogo):
    """Domingo ou segunda: a semana de 05 a 11/10 tem um dos dias, então entra."""
    par = _carioca(fazer_jogo, data="11/10/2026", data_ate="12/10/2026")
    storage.salvar_snapshot(semana_com_jogos + [par])
    monkeypatch.setattr(cli, "_hoje", lambda: SEGUNDA)

    assert cli.main(["lembrete"]) == 0

    (mensagem,) = ambiente
    assert "— 3 jogos" in mensagem
    assert mensagem.index("10/10 (sáb) 16:00") < mensagem.index("11 ou 12/10 (dom ou seg)")
