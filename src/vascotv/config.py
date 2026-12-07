"""Configuração central do monitor.

Tudo que pode mudar de temporada para temporada mora aqui: IDs de campeonato,
categorias consideradas profissionais, janela de consulta e caminhos de estado.
"""

from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]

# --- Time -------------------------------------------------------------------
# Na API o Vasco aparece como "Vasco da Gama Saf" sob um único ID, usado tanto
# pelo profissional quanto pelas categorias de base e pelo feminino. Por isso o
# ID sozinho NÃO separa o time profissional; ver CATEGORIAS_PROFISSIONAIS.
VASCO_ID = "60646"
VASCO_APELIDO = "Vasco"

# --- Competições ------------------------------------------------------------
CAMPEONATOS = {
    "42": "Brasileirão",
    "24": "Copa do Brasil",
}

# Outros campeonatos que a API expõe, caso um dia queira acompanhar:
#   1026 Supercopa do Brasil   1016 Brasileiro Feminino   1001 Copa do Nordeste
#   1008 Copa Verde            1032 Liga de Desenvolvimento
#   1067 Copa Sul-Sudeste

# Jogos da API Ninjas não têm categoria; as ligas acompanhadas lá são só de
# profissionais, então todo jogo de lá recebe esta (ver vascotv.ninjas).
CATEGORIA_NINJAS = "ninjas"

# Idem para a tabela da FERJ, que é só da Série A profissional (ver vascotv.ferj).
CATEGORIA_FERJ = "ferj"

# Allowlist em vez de blocklist: continua correto se o Vasco cair para a Série B.
#   1 Série A · 2 Série B · 3 Série C · 5 Série D · 4 Profissional (Copa do Brasil)
CATEGORIAS_PROFISSIONAIS = {"1", "2", "3", "4", "5", CATEGORIA_NINJAS, CATEGORIA_FERJ}

# Categorias que sabidamente NÃO são o time profissional masculino.
#   55 Feminino · 56 Sub-20 · 62 SUB17 · 97 Sub-15
CATEGORIAS_BASE = {"55", "56", "62", "97"}

# --- API Ninjas -------------------------------------------------------------
# A Sul-Americana não está na CBF, e o site da CONMEBOL barra o runner do GitHub
# (firewall anti-robô). A API Ninjas tem datas, fases e estádios, mas não tem
# transmissão: esses jogos saem com "Não informado". Chave grátis no secret
# APININJAS_KEY; se ela falhar, o bot avisa no Telegram e segue com a CBF.
NINJAS_URL = "https://api.api-ninjas.com/v1/soccermatches"
NINJAS_VASCO_ID = "soccer-vasco-da-gama"

# Valor de `league` na API -> nome na mensagem. Fora delas, a resposta é [].
NINJAS_LIGAS = {
    "sudamericana": "Copa Sul-Americana",
    "libertadores": "Copa Libertadores",
}

# Ligas que a CBF já cobre, mas onde a API Ninjas preenche buracos. O endpoint
# "onde assistir" da CBF some com jogo adiado até ele ganhar transmissão (em
# 11/2026 faltava Chapecoense x Vasco, remarcado da rodada 21). Daqui só entra
# confronto que a CBF não tem; quando ela publicar, o dela assume o lugar (ver
# cli._unir_fontes).
#   league -> (campeonato_id, campeonato_nome, categoria_id, categoria_nome) da CBF
NINJAS_COMPLEMENTO = {
    "brasileirao": ("42", "Campeonato Brasileiro", "1", "Série A"),
}

# Fases como vêm da API -> como aparecem na mensagem. "Group X" vira
# "Fase de grupos · Grupo X" (ver ninjas._fase).
NINJAS_FASES = {
    "First Stage": "Primeira fase",
    "Second Stage": "Segunda fase",
    "Third Stage": "Terceira fase",
    "Knockout Round Playoffs": "Playoffs das oitavas",
    "Round of 16": "Oitavas de final",
    "Quarterfinals": "Quartas de final",
    "Semifinals": "Semifinal",
    "Final": "Final",
}

# Grafias da API -> como a CBF escreve. Serve para a mensagem e para casar o
# mesmo confronto nas duas fontes (ver ninjas.chave_time, que já ignora acento,
# caixa e "SAF"/"FC").
NINJAS_TIMES = {
    "Atlético-MG": "Atlético Mineiro",
    "Atlético-GO": "Atlético Goianiense",
    "Athletico-PR": "Athletico Paranaense",
}

# --- FERJ (Campeonato Carioca) ----------------------------------------------
# A FERJ não tem API: a tabela é um PDF na página de documentos, com endereço
# novo a cada versão. A página lista todas as edições de todas as competições;
# o bot pega a "Tabela" da Série A profissional de cada temporada que interessa.
FERJ_DOCUMENTOS_URL = "https://ferj360.azurewebsites.net/futebolcarioca/documentos.php"
FERJ_COMPETICAO = "CAMPEONATO ESTADUAL SÉRIE A - PROFISSIONAL"
# Só baixamos PDF deste domínio (onde a FERJ guarda os uploads).
FERJ_HOST_PDF = "ferj360.com.br"
FERJ_PDF_MAXIMO = 20 * 1024 * 1024
FERJ_CAMPEONATO_ID = "ferj-serie-a"
FERJ_CAMPEONATO_NOME = "Campeonato Carioca"

# Clubes como devem aparecer na mensagem. O PDF não tem IDs: o time é
# reconhecido pelo nome, ignorando acento e caixa. Se um clube novo subir e não
# estiver aqui, os jogos dele contra o Vasco geram aviso de "time não
# reconhecido" no Telegram — é só acrescentar o nome.
FERJ_CLUBES = (
    "Vasco da Gama", "Flamengo", "Fluminense", "Botafogo", "Bangu", "Boavista",
    "Madureira", "Portuguesa", "Sampaio Corrêa", "Volta Redonda", "Nova Iguaçu",
    "Americano", "Maricá", "Audax Rio", "Resende", "Cabofriense", "Macaé",
    "Friburguense", "Olaria", "America", "Duque de Caxias", "Tigres do Brasil",
    "Serra Macaense", "Petrópolis", "São Cristóvão", "Bonsucesso", "Campos",
)

# Siglas da coluna TV da tabela (vistas na de 2026). Sigla desconhecida aparece
# como veio, para não sumir com um canal.
FERJ_TV = {
    "TVG": "TV Globo",
    "GETV": "ge tv",
    "SPO": "SporTV",
    "PRE": "Premiere",
    "REC": "Record",
    "BAND": "Band",
    "CAZ": "CazéTV",
    "Cariocão TV": "Cariocão TV",
}

# Grafias do PDF (o preliminar é OCR) -> como aparecem na mensagem.
FERJ_ESTADIOS = {
    "Maracana": "Maracanã",
    "Janio Moraes": "Jânio Moraes",
    "Sao Januario": "São Januário",
    "Moca Bonita": "Moça Bonita",
}

# --- API --------------------------------------------------------------------
API_URL = "https://www.cbf.com.br/api/cbf/onde-assistir/jogos"
# Identificar o cliente e boa pratica; troque pela URL do seu repositorio se
# quiser deixar um contato para a CBF.
USER_AGENT = "onde-assistir-vasco/1.0 (monitor pessoal de transmissoes)"

# O site pagina de 15 em 15, mas o backend aceita pageSize maior: a temporada
# inteira (~1200 jogos) vem em uma requisição. Ainda assim paginamos de verdade
# pelo meta.last_page, para não depender desse limite.
PAGE_SIZE = 2000
TIMEOUT = 30
TENTATIVAS = 3
# HTTP 429 (limite de requisições) é retentado com espera maior; ver vascotv.espera.
ESPERA_429 = 10
ESPERA_MAXIMA = 60

# --- Janela de consulta -----------------------------------------------------
# O passado curto mantém no snapshot o jogo que acabou de acontecer; os 400 dias
# à frente capturam a temporada seguinte assim que a CBF publicar o calendário.
DIAS_PASSADO = 7
DIAS_FUTURO = 400

# --- Fuso -------------------------------------------------------------------
# A API devolve data/hora no horário de Brasília, sem indicação de fuso.
FUSO = ZoneInfo("America/Sao_Paulo")

# --- Estado -----------------------------------------------------------------
SNAPSHOT_PATH = ROOT / "data" / "jogos.json"
LEMBRETES_PATH = ROOT / "data" / "lembretes.json"
ALERTAS_PATH = ROOT / "data" / "alertas.json"
RESUMO_PATH = ROOT / "data" / "resumo_semanal.json"
