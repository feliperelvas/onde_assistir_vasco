"""Montagem das mensagens do Telegram (parse_mode=HTML)."""

from __future__ import annotations

from datetime import date
from html import escape

from .diff import Evento, JogoAlterado, JogoNovo, JogoRemovido
from .filtros import categoria_incerta
from .models import Jogo

# O limite do Telegram é 4096 caracteres; sobra folga para o cabeçalho.
LIMITE = 3500

AVISO_CATEGORIA = (
    "⚠️ Categoria <code>{}</code> desconhecida — confira se é mesmo o profissional."
)


def _ficha(jogo: Jogo, com_data: bool = True) -> list[str]:
    linhas = [
        f"⚽ <b>{escape(jogo.confronto)}</b>",
        f"🏆 {escape(jogo.competicao)} — {escape(jogo.etapa)}",
    ]
    if com_data:
        linhas.append(f"🕐 {escape(jogo.data_hora_curta)}")
    linhas.append(f"🏟 {escape(jogo.local_formatado)}")
    linhas.append(f"📺 {escape(jogo.onde_assistir)}")
    if categoria_incerta(jogo):
        linhas.append(AVISO_CATEGORIA.format(escape(jogo.categoria_id)))
    return linhas


def bloco_evento(evento: Evento) -> str:
    if isinstance(evento, JogoNovo):
        return "\n".join(["🆕 <b>Jogo novo no calendário</b>", *_ficha(evento.jogo)])

    if isinstance(evento, JogoRemovido):
        jogo = evento.jogo
        return "\n".join(
            [
                "❌ <b>Jogo saiu do calendário</b>",
                f"⚽ <b>{escape(jogo.confronto)}</b>",
                f"🏆 {escape(jogo.competicao)} — {escape(jogo.etapa)}",
                f"🕐 estava marcado para {escape(jogo.data_hora_curta)}",
            ]
        )

    if isinstance(evento, JogoAlterado):
        jogo = evento.depois
        linhas = [
            f"🔔 <b>{escape(jogo.confronto)}</b>",
            f"🏆 {escape(jogo.competicao)} — {escape(jogo.etapa)}",
        ]
        for mudanca in evento.mudancas:
            de = escape(mudanca.de) or "—"
            para = escape(mudanca.para) or "—"
            linhas.append(f"• {mudanca.label}: <s>{de}</s> → <b>{para}</b>")
        linhas.append(f"🕐 {escape(jogo.data_hora_curta)}")
        if categoria_incerta(jogo):
            linhas.append(AVISO_CATEGORIA.format(escape(jogo.categoria_id)))
        return "\n".join(linhas)

    raise TypeError(f"Evento não suportado: {evento!r}")


def mensagens_eventos(eventos: list[Evento]) -> list[str]:
    """Agrupa os eventos em mensagens, quebrando antes de estourar o limite."""
    if not eventos:
        return []

    cabecalho = "🔔 <b>Calendário do Vasco atualizado</b>"
    mensagens: list[str] = []
    atual = [cabecalho]
    tamanho = len(cabecalho)

    for evento in eventos:
        bloco = bloco_evento(evento)
        if len(atual) > 1 and tamanho + len(bloco) + 2 > LIMITE:
            mensagens.append("\n\n".join(atual))
            atual = [cabecalho]
            tamanho = len(cabecalho)
        atual.append(bloco)
        tamanho += len(bloco) + 2

    if len(atual) > 1:
        mensagens.append("\n\n".join(atual))
    return mensagens


def mensagem_lembrete(jogos: list[Jogo]) -> str:
    """Lembrete da manhã do dia do jogo."""
    if not jogos:
        raise ValueError("mensagem_lembrete precisa de ao menos um jogo")

    titulo = (
        "📅 <b>Hoje tem Vasco!</b>"
        if len(jogos) == 1
        else f"📅 <b>Hoje tem Vasco ({len(jogos)} jogos)</b>"
    )
    blocos = [titulo]
    for jogo in jogos:
        linhas = [
            f"⚽ <b>{escape(jogo.confronto)}</b>",
            f"🏆 {escape(jogo.competicao)} — {escape(jogo.etapa)}",
            f"🕐 {escape(jogo.hora)} (horário de Brasília)" if jogo.hora else "🕐 horário a definir",
            f"🏟 {escape(jogo.local_formatado)}",
            f"📺 {escape(jogo.onde_assistir)}",
        ]
        if categoria_incerta(jogo):
            linhas.append(AVISO_CATEGORIA.format(escape(jogo.categoria_id)))
        blocos.append("\n".join(linhas))
    return "\n\n".join(blocos)


def mensagens_resumo_semanal(jogos: list[Jogo], segunda: date, domingo: date) -> list[str]:
    """Resumo de segunda-feira com os jogos de segunda a domingo."""
    periodo = f"{segunda:%d/%m} a {domingo:%d/%m}"
    if not jogos:
        return [f"🗓 <b>Semana do Vasco ({periodo})</b>\nNenhum jogo do Vasco nesta semana."]

    plural = "jogo" if len(jogos) == 1 else "jogos"
    cabecalho = f"🗓 <b>Semana do Vasco ({periodo})</b> — {len(jogos)} {plural}"
    mensagens: list[str] = []
    atual = [cabecalho]
    tamanho = len(cabecalho)
    for jogo in jogos:
        bloco = "\n".join(_ficha(jogo))
        if len(atual) > 1 and tamanho + len(bloco) + 2 > LIMITE:
            mensagens.append("\n\n".join(atual))
            atual = [cabecalho]
            tamanho = len(cabecalho)
        atual.append(bloco)
        tamanho += len(bloco) + 2
    mensagens.append("\n\n".join(atual))
    return mensagens


# O que cada fonte opcional alimenta: (artigo + fonte, competição na frase).
FONTES = {
    "FotMob": ("o FotMob", "a Sul-Americana"),
    "FERJ": ("a FERJ", "o Carioca"),
}


def _fonte(fonte: str) -> tuple[str, str]:
    return FONTES.get(fonte, (fonte, f"o que vem de {fonte}"))


def mensagem_fonte_com_problema(fonte: str, erro: str) -> str:
    nome, competicao = _fonte(fonte)
    return "\n".join(
        [
            f"⚠️ <b>Problema ao consultar {escape(nome)}</b>",
            f"<code>{escape(erro[:300])}</code>",
            "",
            f"Os jogos d{escape(competicao)} ficam como estavam até a fonte voltar; "
            "as outras competições seguem normais. Aviso de novo quando voltar.",
        ]
    )


def mensagem_fonte_voltou(fonte: str) -> str:
    nome, competicao = _fonte(fonte)
    return (
        f"✅ <b>{escape(nome[0].upper() + nome[1:])} voltou a responder</b>\n"
        f"{escape(competicao[0].upper() + competicao[1:])} volta a ser atualizad"
        f"{'a' if competicao.startswith('a ') else 'o'}."
    )
