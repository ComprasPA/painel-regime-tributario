"""Painel de acompanhamento do levantamento de regime tributário.

Lê a aba LevantamentoRegime (que o agente atualiza a cada envio, resposta e
documento) e se atualiza sozinho nos horários de ATUALIZACOES (dias úteis,
horário comercial). Fora deles não lê a planilha; o botão "Atualizar agora"
força a leitura a qualquer momento.

    streamlit run painel.py
"""
import datetime
import html
import io

import base64
from pathlib import Path

import pandas as pd
import streamlit as st


# Decisão do usuário (14-15/10/2026): de 2 em 2 horas no horário comercial, segunda a sexta.
ATUALIZACOES = [datetime.time(h, 15) for h in (8, 10, 12, 14, 16)]  # 15 min após a leitura do agente (08, 10, 12, 14, 16h)
VERIFICAR_HORARIO_SEG = 300  # só confere o relógio; a planilha é lida apenas quando muda o horário


def horario_vigente(agora: datetime.datetime) -> datetime.datetime:
    """Último horário de atualização já alcançado (dias úteis 08-16h, de 2 em 2 h)."""
    dia = agora
    while True:
        if dia.weekday() < 5:
            passados = [datetime.datetime.combine(dia.date(), t) for t in ATUALIZACOES
                        if datetime.datetime.combine(dia.date(), t) <= agora]
            if passados:
                return passados[-1]
        dia = datetime.datetime.combine(dia.date() - datetime.timedelta(days=1), datetime.time(23, 59))


def proximo_horario(agora: datetime.datetime) -> datetime.datetime:
    dia = agora.date()
    while True:
        if dia.weekday() < 5:
            for t in ATUALIZACOES:
                momento = datetime.datetime.combine(dia, t)
                if momento > agora:
                    return momento
        dia += datetime.timedelta(days=1)

st.set_page_config(page_title="Regime Tributário | Parente Andrade", page_icon="📋", layout="wide")

try:
    from regime.controle import CANAIS_MANUAIS, COLUNAS, Controle, agora_dt, registrar_regime_manual
except Exception as erro:  # ex.: secret ausente no Streamlit Cloud - mostra em vez de travar
    st.error(f"O painel não conseguiu iniciar: {erro}")
    st.info("Confira em Settings → Secrets: `SPREADSHEET_ID = \"...\"` na primeira linha (antes de qualquer "
            "[seção]) e o bloco `[gcp_service_account]` completo, igual ao dos outros apps.")
    st.stop()

ROTULO = {
    "pendente": "Pendente", "enviado": "Enviado", "lembrete_1": "Lembrete 1", "lembrete_2": "Lembrete 2",
    "lembrete_3": "Lembrete 3", "respondido": "Respondido", "revisao_manual": "Revisão manual",
    "comprovado": "Comprovado", "erro": "Erro no envio", "sem_email": "Sem e-mail",
    "cnpj_invalido": "CNPJ inválido", "ignorado": "Ignorado (PF)",
}
# ordem e cor da barra de andamento
ETAPAS = [
    ("Comprovado", ["comprovado"], "#1baf7a"),
    ("Respondido", ["respondido"], "#2a78d6"),
    ("Revisão manual", ["revisao_manual"], "#eb6834"),
    ("Em lembrete", ["lembrete_1", "lembrete_2", "lembrete_3"], "#eda100"),
    ("Enviado", ["enviado"], "#8fb8e8"),
    ("Pendente", ["pendente"], "#b4b2a9"),
]
ENVIADOS = {"enviado", "lembrete_1", "lembrete_2", "lembrete_3", "respondido", "revisao_manual", "comprovado"}
RESPONDERAM = {"respondido", "revisao_manual", "comprovado"}
AGUARDANDO = {"enviado", "lembrete_1", "lembrete_2", "lembrete_3"}
FORA = {"sem_email", "cnpj_invalido", "erro"}
REGIMES = ["MEI", "Simples Nacional", "Lucro Presumido", "Lucro Real"]
# quem pode aparecer em "Registrado por" (Suprimentos)
USUARIOS = ["Silvio Silveira", "Ednilson Santos Brito", "Daiana Lima", "Fabio Ferreira", "Rosicleide Correa"]

st.markdown("""
<style>
#MainMenu, footer, [data-testid='stToolbar'] {visibility: hidden;}
.block-container {padding-top: 3rem;}
.kpi {background: var(--secondary-background-color); border: 1px solid rgba(128,128,128,.18); border-radius: 14px; padding: 14px 18px; box-shadow: 0 1px 2px rgba(0,0,0,.15), 0 8px 20px rgba(0,0,0,.10); height: 100%;}
.kpi .r {font-family: "Public Sans", Inter, sans-serif; font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; opacity: .7; margin: 0;}
.kpi .v {font-family: "Sora", Inter, sans-serif; font-size: 28px; font-weight: 700; margin: 6px 0 2px; line-height: 1.15; font-variant-numeric: tabular-nums;}
.kpi .s {font-family: Inter, sans-serif; font-size: 12px; opacity: .65; margin: 0;}
.barra {display: flex; height: 24px; border-radius: 4px; overflow: hidden; gap: 2px; flex: 1; min-width: 0;}
.barra-linha {display: flex; align-items: center; gap: 14px; margin: 4px 0 6px;}
.pct {text-align: right; line-height: 1.1; white-space: nowrap;}
.pct b {font-size: 22px; font-weight: 700; display: block;}
.pct small {font-size: 11.5px; opacity: .7;}
.leg {display: flex; flex-wrap: wrap; gap: 14px; font-size: 13px; opacity: .85;}
.leg span i {display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px;}
.reg {display: grid; grid-template-columns: 130px 1fr 40px; gap: 6px 10px; align-items: center; font-size: 14px;}
.reg b {display: block; height: 10px; background: #2a78d6; border-radius: 0 3px 3px 0;}
.feed {font-size: 13px; line-height: 1.9;}
.feed small {opacity: .6; margin-right: 6px;}
.aovivo {font-size: 13px; opacity: .8;}
.aovivo i {display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #0ca30c; margin-right: 6px;}
@import url('https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;700&family=Sora:wght@700&display=swap');
:root {--pa-laranja-deep: #CE6E10; --pa-slate: #5B6459;}
.cabecalho {display: flex; align-items: center; gap: 22px; margin-bottom: 14px; padding: 14px 26px; position: relative; overflow: hidden; background: var(--secondary-background-color); border: 1px solid rgba(128,128,128,.18); border-radius: 14px; box-shadow: 0 1px 2px rgba(0,0,0,.15), 0 8px 20px rgba(0,0,0,.10);}
.cabecalho::before {content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 5px; background: linear-gradient(180deg, #4FA653, #F2951D);}
.cabecalho img {width: 150px; height: auto;}
.brand-eyebrow {font-family: 'Public Sans', sans-serif; font-weight: 700; font-size: 14px; letter-spacing: .12em;
  text-transform: uppercase; color: var(--pa-laranja-deep); display: block;}
.brand-subtitle {font-family: 'Sora', sans-serif; font-weight: 700; font-size: 24px; color: var(--text-color); display: block; line-height: 1.25;}
/* celular: cabeçalho empilhado e compacto */
@media (max-width: 640px) {
  .block-container {padding-top: 3.6rem;}
  .cabecalho {flex-direction: column; align-items: flex-start; gap: 6px;}
  .cabecalho img {width: 118px;}
  .brand-eyebrow {font-size: 10.5px; letter-spacing: .06em; white-space: nowrap;}
  .brand-subtitle {font-size: 20px;}
  .aovivo {text-align: left !important; font-size: 12px; margin: 4px 0 !important;}
  .signature-fixed {display: none;}
}
.signature-fixed { position: fixed; bottom: 12px; left: 20px; color: #7a8a8a; font-size: 11px; font-weight: 700; letter-spacing: 0.5px; z-index: 999999; pointer-events: none; }
</style>
""", unsafe_allow_html=True)


@st.cache_data(max_entries=3, show_spinner=False)
def carregar(horario: str) -> tuple[pd.DataFrame, datetime.datetime]:
    """Uma leitura por horário de atualização (o argumento é a chave do cache)."""
    df = pd.DataFrame(Controle().registros())
    return df.reindex(columns=list(dict.fromkeys(list(df.columns) + COLUNAS)), fill_value="").fillna(""), \
        agora_dt()


@st.cache_data(max_entries=3, show_spinner=False)
def abc_fornecedores(horario: str) -> pd.DataFrame:
    """Ranking ABC por CNPJ (notas de entrada 2024-2026), lido da aba ABC_Fornecedores da planilha.
    Uma leitura por horário de atualização. Se a aba não puder ser lida, usa o CSV local."""
    try:
        from regime.planilha import planilha
        valores = planilha().worksheet("ABC_Fornecedores").get_all_values(value_render_option="UNFORMATTED_VALUE")
        df = pd.DataFrame(valores[1:], columns=valores[0])
    except Exception:
        arq = Path(__file__).parent / "dados" / "abc_fornecedores.csv"
        if not arq.exists():
            return pd.DataFrame(columns=["CNPJ", "QTD_NOTAS", "VALOR_TOTAL", "ABC_QTD", "ABC_VALOR"])
        df = pd.read_csv(arq, sep=";", dtype=str, keep_default_na=False)
    df["CNPJ"] = df["CNPJ"].astype(str).str.zfill(14)
    return df


@st.cache_data
def logo_base64(nome: str) -> str:
    arq = Path(__file__).parent / "assets" / f"{nome}.png"
    return base64.b64encode(arq.read_bytes()).decode() if arq.exists() else ""


def cabecalho(col, universo: int):
    """Mesma identidade do Portal Gestão de Compras: logo (versão escura no tema escuro) + texto da marca."""
    # segue o tema que o Streamlit está usando de fato (pode diferir do sistema, se escolhido no menu)
    tema = getattr(getattr(st.context, "theme", None), "type", None)
    escuro = tema == "dark"
    # sem fundo: texto "PARENTE ANDRADE" branco no tema escuro e preto no claro (pedido do usuário)
    logo = logo_base64("logo_escuro" if escuro else "logo") or logo_base64("logo")
    img = f'<img src="data:image/png;base64,{logo}" alt="Parente Andrade">' if logo else ""
    laranja = "#F2951D" if escuro else "#CE6E10"
    col.markdown(f'''<div class="cabecalho">{img}<div>
        <span class="brand-eyebrow" style="color:{laranja}">Gestão de Compras | Parente Andrade</span>
        <span class="brand-subtitle">Levantamento de regime tributário</span></div></div>''', unsafe_allow_html=True)


def diverge(informado: str, api: str) -> bool:
    if not informado or not api or api.startswith("CNPJ não encontrado"):
        return False
    if informado == "MEI":
        return not api.startswith("MEI")
    if informado == "Simples Nacional":
        return not api.startswith("Simples Nacional")
    return api.startswith(("MEI", "Simples Nacional"))


def kpi(col, rotulo, valor, sub=""):
    col.markdown(f'<div class="kpi"><p class="r">{rotulo}</p><p class="v">{valor}</p><p class="s">{sub}</p></div>',
                 unsafe_allow_html=True)


def frase_evento(r) -> str:
    nome = html.escape(r["FORNECEDOR"][:45])
    st_ = r["STATUS"]
    if r["ORIGEM_REGIME"].startswith("manual") and st_ in ("respondido", "comprovado"):
        canal = html.escape(r["ORIGEM_REGIME"].split("–")[-1].strip().lower())
        extra = " e comprovante recebido" if st_ == "comprovado" else "; cobrando só o documento"
        return f"{nome}: {html.escape(r['REGIME_INFORMADO'])} registrado à mão ({canal}){extra}"
    if st_ == "comprovado":
        return f"{nome} enviou o comprovante ({html.escape(r['REGIME_INFORMADO'])})"
    if st_ == "respondido":
        return f"{nome} respondeu: {html.escape(r['REGIME_INFORMADO'])}"
    if st_ == "revisao_manual":
        return f"{nome}: resposta para revisão manual"
    if st_.startswith("lembrete_"):
        return f"{nome}: {ROTULO[st_].lower()} enviado"
    if st_ == "enviado":
        envio = r["DATA_ENVIO"]
        if envio and envio > agora_dt().strftime("%Y-%m-%d %H:%M:%S"):
            return f"{nome}: e-mail agendado para {envio[8:10]}/{envio[5:7]} {envio[11:16]}"
        return f"{nome}: e-mail enviado"
    if st_ == "erro":
        return f"{nome}: erro no envio"
    return f"{nome}: {ROTULO.get(st_, st_).lower()}"


def excel(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name="Levantamento")
    return buf.getvalue()


def formulario_manual(df: pd.DataFrame):
    """Regime informado pelo fornecedor fora do e-mail (telefone, WhatsApp...).
    Fica marcado como manual e o agente passa a cobrar só o documento."""
    if msg := st.session_state.pop("msg_manual", None):
        (st.success if msg[0] == "ok" else st.warning)(msg[1])
@st.dialog("Registrar regime informado por outro canal")
def dialogo_manual(df: pd.DataFrame):
    """Regime informado pelo fornecedor fora do e-mail (telefone, WhatsApp...)."""
    opcoes = df.sort_values("FORNECEDOR")
    rotulos = {r["ID"]: f"{r['FORNECEDOR']} — {r['CNPJ']}" for _, r in opcoes.iterrows()}
    conflito = st.session_state.get("conflito_manual")
    with st.form("form_manual", clear_on_submit=False):
        id_ = st.selectbox("Fornecedor", list(rotulos), format_func=rotulos.get, index=None,
                           placeholder="Digite o nome ou o CNPJ")
        c1, c2 = st.columns(2)
        regime = c1.radio("Regime informado", ["MEI", "Simples Nacional", "Lucro Presumido", "Lucro Real"],
                          index=None, horizontal=True)
        canal = c2.selectbox("Como o fornecedor informou", CANAIS_MANUAIS, index=None, placeholder="Selecione")
        c3, c4 = st.columns(2)
        por = c3.selectbox("Registrado por", USUARIOS + ["Outro"], index=None, placeholder="Seu nome")
        outro = c3.text_input("Seu nome (se escolheu Outro)", label_visibility="collapsed",
                              placeholder="Seu nome, se escolheu Outro")
        por = (outro.strip() if por == "Outro" else por) or ""
        doc = c4.checkbox("O documento comprobatório também já chegou")
        obs = st.text_input("Observação (opcional)", placeholder="Ex.: falou com Maria do financeiro em 15/10")
        forcar = False
        if conflito:
            forcar = st.checkbox(f"Substituir o regime que já está no cadastro de {rotulos.get(conflito, '')}")
        enviar = st.form_submit_button("Registrar regime", type="primary")
    if enviar:
        faltando = [n for n, v in (("fornecedor", id_), ("regime", regime), ("canal", canal), ("quem registrou", por.strip())) if not v]
        if faltando:
            st.warning("Preencha: " + ", ".join(faltando) + ".")
            return
        res = registrar_regime_manual(id_, regime, canal, por.strip(), documento_recebido=doc, observacao=obs,
                                      forcar=forcar and conflito == id_)
        nome = rotulos[id_].split(" — ")[0]
        if res == "conflito":
            st.session_state["conflito_manual"] = id_
            st.session_state["msg_manual"] = ("aviso", f"{nome}: o cadastro já tem outro regime. Confira e, se for o "
                                              "caso, marque “Substituir” e registre de novo.")
        elif res == "ja_comprovado":
            st.session_state["msg_manual"] = ("aviso", f"{nome} já está comprovado. Nada foi alterado.")
        else:
            st.session_state.pop("conflito_manual", None)
            st.session_state["msg_manual"] = ("ok", f"{nome}: {regime} registrado ({canal.lower()}). " + (
                "Fornecedor comprovado." if doc else "A partir de agora o agente cobra só o documento."))
        carregar.clear()
        st.rerun()



@st.cache_data(max_entries=3, show_spinner=False)
def semaforo_fiscal(horario: str) -> pd.Series:
    """Semáforo por CNPJ (aba SituacaoFiscal). Só a classe: no app público não aparecem situação nem valores."""
    try:
        from regime.planilha import planilha
        valores = planilha().worksheet("SituacaoFiscal").get_all_values()
    except Exception:
        return pd.Series(dtype=str)
    df = pd.DataFrame(valores[1:], columns=valores[0])
    df["CNPJ"] = df["CNPJ"].astype(str).str.zfill(14)
    return df.set_index("CNPJ")["SEMAFORO"]


@st.cache_data(max_entries=3, show_spinner=False)
def situacao_fiscal(horario: str) -> pd.DataFrame:
    """Aba SituacaoFiscal (consulta mensal): uma leitura por horário de atualização."""
    try:
        from regime.planilha import planilha
        valores = planilha().worksheet("SituacaoFiscal").get_all_values()
    except Exception:
        return pd.DataFrame()
    df = pd.DataFrame(valores[1:], columns=valores[0])
    df["CNPJ"] = df["CNPJ"].astype(str).str.zfill(14)
    return df


EMOJI_SEMAFORO = {"Verde": "🟢", "Amarelo": "🟡", "Vermelho": "🔴"}


def legenda_semaforo() -> str:
    return ('<div style="display:flex;gap:24px;flex-wrap:wrap;font-size:14px;margin:8px 0 12px">'
            '<span><b style="color:#4FBF86">●</b> <b>Verde</b>: regime conhecido e regularidade confirmada</span>'
            '<span><b style="color:#E0B460">●</b> <b>Amarelo</b>: a confirmar (Simples, MEI ou regularidade não verificada)</span>'
            '<span><b style="color:#E58A77">●</b> <b>Vermelho</b>: irregularidade cadastral</span></div>')


def detalhe_fiscal(r: pd.Series):
    st.markdown(f"**{r['Fornecedor'] or r['CNPJ']}**")
    a, b, c = st.columns(3)
    cadastro = (f"**Cadastro**\n\nCNPJ {r['CNPJ']}\n\nSituação: {r['SITUACAO_CADASTRAL']}\n\n"
                f"Regime: {r['REGIME_RECEITA']}")
    consultas = (f"**Consultas**\n\nCND: {r['CND']}\n\nProtestos: {r['PROTESTOS']}\n\n"
                 f"SUFRAMA: {r['SUFRAMA']}\n\nCADIN: {r['CADIN']}")
    semaforo = f"**Semáforo: {r['SEMAFORO']}**\n\n{r['MOTIVO_SEMAFORO']}"
    with a.container(border=True):
        st.markdown(cadastro)
    with b.container(border=True):
        st.markdown(consultas)
    with c.container(border=True):
        st.markdown(semaforo)


def secao_situacao_fiscal(df_controle: pd.DataFrame, horario: str):
    sf = situacao_fiscal(horario)
    st.write("")
    st.markdown("**Situação fiscal dos fornecedores**")
    st.caption("Consulta mensal (dia 1, 06:00). CND, protestos e SUFRAMA ainda pendentes.")
    if sf.empty:
        st.info("Ainda não há consulta gravada na aba SituacaoFiscal.")
        return
    cont = sf["SEMAFORO"].value_counts()
    c = st.columns(4)
    kpi(c[0], "Consultados", len(sf), "CNPJs com compra no período")
    kpi(c[1], "Verde", int(cont.get("Verde", 0)), "regularidade confirmada")
    kpi(c[2], "Amarelo", int(cont.get("Amarelo", 0)), "a confirmar")
    kpi(c[3], "Vermelho", int(cont.get("Vermelho", 0)), "irregularidade cadastral")
    st.markdown(legenda_semaforo(), unsafe_allow_html=True)
    f1, f2, f3, f4 = st.columns([3, 2, 2, 2])
    busca = f1.text_input("Buscar fornecedor ou CNPJ", key="busca_fiscal", placeholder="Nome ou CNPJ")
    sem_sel = f2.selectbox("Semáforo", ["Todos", "Verde", "Amarelo", "Vermelho"], key="sem_fiscal")
    sit_sel = f3.selectbox("Situação", ["Todas"] + sorted(sf["SITUACAO_CADASTRAL"].unique()), key="sit_fiscal")
    reg_sel = f4.selectbox("Regime (Receita)", ["Todos"] + sorted(sf["REGIME_RECEITA"].unique()), key="reg_fiscal")
    v = sf.copy()
    v["Fornecedor"] = v["CNPJ"].map(dict(zip(df_controle["ID"], df_controle["FORNECEDOR"]))).fillna(v["NOME"] if "NOME" in v else "")
    if busca:
        b = busca.strip().upper()
        dig = "".join(ch for ch in b if ch.isdigit())
        mask = v["Fornecedor"].str.upper().str.contains(b, regex=False)
        if dig:
            mask |= v["CNPJ"].str.contains(dig, regex=False)
        v = v[mask]
    if sem_sel != "Todos":
        v = v[v["SEMAFORO"] == sem_sel]
    if sit_sel != "Todas":
        v = v[v["SITUACAO_CADASTRAL"] == sit_sel]
    if reg_sel != "Todos":
        v = v[v["REGIME_RECEITA"] == reg_sel]
    v = v.reset_index(drop=True)
    tabela = pd.DataFrame({
        "Fornecedor": v["Fornecedor"],
        "CNPJ": v["CNPJ"],
        "Situação": v["SITUACAO_CADASTRAL"],
        "Regime (Receita)": v["REGIME_RECEITA"],
        "Regime informado": v["CNPJ"].map(dict(zip(df_controle["ID"], df_controle["REGIME_INFORMADO"]))).fillna(""),
        "Status (levantamento)": v["CNPJ"].map(dict(zip(df_controle["ID"], df_controle["STATUS"].map(ROTULO).fillna(df_controle["STATUS"])))).fillna(""),
        "CND": v["CND"],
        "Protestos": v["PROTESTOS"],
        "SUFRAMA": v["SUFRAMA"],
    })
    st.caption(f"{len(tabela)} fornecedor(es) · clique em uma linha para ver o detalhe")
    evento = st.dataframe(tabela, hide_index=True, width="stretch", height=420, on_select="rerun",
                          selection_mode="single-row", key="tab_fiscal")
    linhas = evento.selection.rows if evento and evento.selection else []
    if linhas:
        detalhe_fiscal(v.iloc[linhas[0]])



# Login suspenso: deixar False até a diretriz para ativar. Com True, exige código enviado ao e-mail corporativo.
LOGIN_ATIVO = False
DOMINIO_PERMITIDO = "@parenteandrade.com.br"
VALIDADE_CODIGO_SEG = 600
MAX_TENTATIVAS = 5


def email_permitido(email: str) -> bool:
    e = (email or "").strip().lower()
    local = e[: -len(DOMINIO_PERMITIDO)] if e.endswith(DOMINIO_PERMITIDO) else ""
    return bool(local) and "@" not in local and " " not in e


def _hash_codigo(email: str, codigo: str) -> str:
    import hashlib
    return hashlib.sha256(f"{email}:{codigo}".encode("utf-8")).hexdigest()


def enviar_codigo(email: str, codigo: str) -> None:
    import smtplib
    from email.message import EmailMessage
    smtp = st.secrets["smtp"]
    msg = EmailMessage()
    msg["Subject"] = "Código de acesso ao painel de regime tributário"
    msg["From"] = smtp["remetente"]
    msg["To"] = email
    msg.set_content(f"Seu código de acesso: {codigo}\n"
                    "Ele vale por 10 minutos. Se não foi você que pediu, ignore este e-mail.")
    with smtplib.SMTP(smtp["host"], int(smtp.get("porta", 587)), timeout=30) as servidor:
        servidor.starttls()
        servidor.login(smtp["usuario"], smtp["senha"])
        servidor.send_message(msg)


def tela_login():
    import secrets
    import time
    s = st.session_state
    st.markdown("### Acesso restrito")
    st.caption(f"Entre com seu e-mail {DOMINIO_PERMITIDO} para receber um código de acesso.")
    if s.get("etapa_login", "email") == "email":
        with st.form("form_email"):
            email = st.text_input("E-mail corporativo")
            pedir = st.form_submit_button("Enviar código")
        if pedir:
            if not email_permitido(email):
                st.error(f"Use um e-mail {DOMINIO_PERMITIDO}.")
                return
            email = email.strip().lower()
            codigo = f"{secrets.randbelow(1000000):06d}"
            try:
                enviar_codigo(email, codigo)
            except Exception:
                st.error("Não foi possível enviar o código agora. Tente de novo em alguns minutos.")
                return
            s["etapa_login"] = "codigo"
            s["login_email"] = email
            s["login_hash"] = _hash_codigo(email, codigo)
            s["login_expira"] = time.time() + VALIDADE_CODIGO_SEG
            s["login_tentativas"] = 0
            st.rerun()
    else:
        st.write(f"Código enviado para **{s['login_email']}**.")
        with st.form("form_codigo"):
            digitado = st.text_input("Código de 6 dígitos", max_chars=6)
            entrar = st.form_submit_button("Entrar")
        if entrar:
            if time.time() > s["login_expira"]:
                st.error("Código expirado. Peça um novo código.")
            elif s["login_tentativas"] >= MAX_TENTATIVAS:
                st.error("Muitas tentativas. Peça um novo código.")
            elif _hash_codigo(s["login_email"], digitado.strip()) == s["login_hash"]:
                s["usuario"] = s["login_email"]
                for chave in ("etapa_login", "login_email", "login_hash", "login_expira", "login_tentativas"):
                    s.pop(chave, None)
                st.rerun()
            else:
                s["login_tentativas"] += 1
                st.error("Código incorreto.")
        if st.button("Usar outro e-mail"):
            for chave in ("etapa_login", "login_email", "login_hash", "login_expira", "login_tentativas"):
                s.pop(chave, None)
            st.rerun()


ANOS_PERIODO = [2024, 2025, 2026]


@st.cache_data(max_entries=3, show_spinner=False)
def compras_contratos(horario: str):
    """Abas ComprasMes (compras por CNPJ, ano e mês) e Contratos (vigência por CNPJ)."""
    from regime.planilha import planilha
    libro = planilha()

    def ler(aba):
        try:
            v = libro.worksheet(aba).get_all_values(value_render_option="UNFORMATTED_VALUE")
            return pd.DataFrame(v[1:], columns=v[0])
        except Exception:
            return pd.DataFrame()

    cm, ct = ler("ComprasMes"), ler("Contratos")
    if not cm.empty:
        cm["CNPJ"] = cm["CNPJ"].astype(str).str.zfill(14)
        for c in ("ANO", "MES"):
            cm[c] = pd.to_numeric(cm[c], errors="coerce").astype("Int64")
        for c in ("QTD", "VALOR"):
            cm[c] = pd.to_numeric(cm[c], errors="coerce")
        cm["YM"] = cm["ANO"].astype(int) * 100 + cm["MES"].astype(int)
    if not ct.empty:
        ct["CNPJ"] = ct["CNPJ"].astype(str).str.zfill(14)
    return cm, ct


def opcoes_recorte(tipo: str) -> list[str]:
    if tipo == "Ano":
        return [str(a) for a in ANOS_PERIODO]
    if tipo == "Semestre":
        return [f"{a} {s}" for a in ANOS_PERIODO for s in ("1º", "2º")]
    if tipo == "Trimestre":
        return [f"{a} T{t}" for a in ANOS_PERIODO for t in range(1, 5)]
    if tipo == "Mês":
        return [f"{m:02d}/{a}" for a in ANOS_PERIODO for m in range(1, 13)]
    return ["Todo o período"]


def meses_do_recorte(tipo: str, recorte: str):
    """Conjunto de (ano, mês) do recorte escolhido; None quando é o período todo."""
    if tipo == "Tudo" or recorte == "Todo o período":
        return None
    if tipo == "Ano":
        a = int(recorte)
        return {(a, m) for m in range(1, 13)}
    if tipo == "Semestre":
        a, s = recorte.split(" ")
        ms = range(1, 7) if s == "1º" else range(7, 13)
        return {(int(a), m) for m in ms}
    if tipo == "Trimestre":
        a, t = recorte.split(" ")
        n = int(t[1])
        return {(int(a), m) for m in range((n - 1) * 3 + 1, n * 3 + 1)}
    mm, aa = recorte.split("/")
    return {(int(aa), int(mm))}


@st.cache_data(max_entries=3, show_spinner=False)
def telefones_cadastro(horario: str) -> pd.Series:
    """Telefone fixo por CNPJ (aba CadastroFornecedores)."""
    try:
        from regime.planilha import planilha
        v = planilha().worksheet("CadastroFornecedores").get_all_values()
        df = pd.DataFrame(v[1:], columns=v[0])
        df["CNPJ"] = df["CNPJ"].astype(str).str.replace(r"\D", "", regex=True).str.zfill(14)
        return df.drop_duplicates("CNPJ").set_index("CNPJ")["TELEFONE_FIXO"]
    except Exception:
        return pd.Series(dtype=str)


def formato_mes(ym) -> str:
    return "" if pd.isna(ym) else f"{int(ym) % 100:02d}/{int(ym) // 100}"


TABELA_CSS = """<style>
.rel-wrap{overflow:auto;max-height:640px;border:1px solid rgba(128,128,128,.18);border-radius:14px;box-shadow:0 1px 2px rgba(0,0,0,.18),0 8px 24px rgba(0,0,0,.12)}
.rel{width:100%;border-collapse:collapse;font-family:Inter,"Segoe UI",system-ui,-apple-system,sans-serif;font-size:14px;line-height:1.35;font-variant-numeric:tabular-nums}
.rel th{position:sticky;top:0;z-index:1;text-align:left;font-size:12px;font-weight:600;letter-spacing:.02em;padding:10px 12px;white-space:nowrap;background:Canvas;opacity:1}
.rel th,.rel td{border-left:0;border-right:0}
.rel td{padding:12px;border-top:1px solid rgba(128,128,128,.2);vertical-align:top}
.rel tr:hover td{background:rgba(128,128,128,.07)}
.rel .n{text-align:right;white-space:nowrap}
.rel .nw{white-space:nowrap}
.rel .s{font-size:12px;opacity:.65;margin-top:2px}
.abc{display:inline-grid;place-items:center;width:24px;height:24px;border-radius:6px;font-weight:700;font-size:12px}
.abc.A{background:#0F6A5C;color:#fff}.abc.B{background:#5E9C8F;color:#fff}.abc.C{background:#D3E3DE;color:#17262E}
.pag-bar{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-top:10px;font-size:14px}
.pag-links,.pag-tam{display:inline-flex;gap:4px;align-items:center}
.pag{display:inline-flex;align-items:center;justify-content:center;min-width:26px;height:26px;padding:0 6px;border:1px solid rgba(128,128,128,.4);border-radius:6px;color:inherit;text-decoration:none;box-sizing:border-box;line-height:1;font-size:14px}
.pag:hover{background:rgba(128,128,128,.15)}
.pag.on{background:#D9534F;border-color:#D9534F;color:#fff}
.pag.off{opacity:.35;cursor:default}
.pag-info{opacity:.75}
.st-key-paginacao [data-testid="stHorizontalBlock"]{gap:4px;align-items:center}
.st-key-paginacao [data-testid="stColumn"] [data-testid="stHorizontalBlock"]{justify-content:flex-end}
.st-key-paginacao [data-testid="stColumn"]{flex:0 0 auto;width:auto;min-width:0}
.st-key-paginacao button{min-height:26px;height:26px;padding:0 6px;font-size:12px;line-height:1}
.st-key-paginacao [data-testid="stSelectbox"]{min-width:72px!important;width:72px!important}
.st-key-paginacao [data-baseweb="select"]{width:72px!important}
.st-key-paginacao [data-baseweb="select"] > div > div{padding-left:6px!important;padding-right:0!important;overflow:visible!important}
.st-key-paginacao [data-testid="stSelectbox"] > div{height:26px!important;min-height:26px!important;margin:0!important;padding:0!important}
.st-key-paginacao [data-baseweb="select"]{height:26px!important;min-height:26px!important}
.st-key-paginacao [data-baseweb="select"] span,.st-key-paginacao [data-baseweb="select"] div[aria-selected]{font-size:12px!important;line-height:26px!important}
.st-key-paginacao button{font-size:12px!important}
.st-key-paginacao [data-testid="stSelectbox"] label{display:none}
.st-key-paginacao [data-baseweb="select"]{min-height:0}
.st-key-paginacao [data-baseweb="select"] > div{min-height:24px!important;height:24px!important;padding-top:0!important;padding-bottom:0!important;font-size:12px}
.st-key-paginacao [data-baseweb="select"] div,.st-key-paginacao [data-baseweb="select"] input{font-size:12px;line-height:1.1}
.st-key-paginacao [data-baseweb="select"] svg{width:10px;height:10px}
.st-key-paginacao p{font-size:12px;margin:0}
.obs{position:relative;display:inline-block}
.obs summary{cursor:pointer;text-decoration:underline;list-style:none;white-space:nowrap}
.obs summary::-webkit-details-marker{display:none}
.obs-box{position:fixed;z-index:1000;top:50%;left:50%;transform:translate(-50%,-50%);width:min(420px,88vw);max-height:70vh;overflow:auto;padding:12px;border:1px solid rgba(128,128,128,.35);border-radius:10px;background:Canvas;color:CanvasText;box-shadow:0 8px 24px rgba(0,0,0,.25);white-space:pre-wrap;font-size:13px;line-height:1.4}
</style>"""


def _brl(x) -> str:
    try:
        return f"{float(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return ""


ROTULOS_TABELA = {
    "FORNECEDOR": "Fornecedor", "CNPJ": "CPF/CNPJ", "REGIME_INFORMADO": "Regime informado",
    "REGIME_SUGERIDO_API": "Regime (Receita)", "DOCUMENTO_RECEBIDO": "Documento", "DATA_ENVIO": "Enviado em",
    "QTD_LEMBRETES": "Lembretes", "Origem do regime": "Origem do regime",
    "DATA_RESPOSTA": "Respondeu em", "EMAILS": "E-mails", "OBSERVACOES": "Observações", "Compras (qtd)": "Qtd. de compras", "Código": "Código Protheus",
}
COLUNAS_NUMERICAS = {"Compras (qtd)", "Valor no período", "Ticket", "QTD_LEMBRETES"}


def _txt(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v)


def tabela_relatorio(linhas: pd.DataFrame) -> str:
    import html as h
    colunas = [c for c in linhas.columns if c not in ("Ticket", "Primeira compra", "Última compra")]
    cab = "".join(f"<th>{h.escape(ROTULOS_TABELA.get(c, c))}</th>" for c in colunas)
    corpo = []
    for _, r in linhas.iterrows():
        cels = []
        for c in colunas:
            v = r[c]
            t = _txt(v)
            if c == "FORNECEDOR":
                cel, classe = f"<b>{h.escape(t)}</b>", "nw"
            elif c in ("ABC qtd.", "ABC valor"):
                cel, classe = (f'<span class="abc {h.escape(t)}">{h.escape(t)}</span>' if t else ""), ""
            elif c in ("Observações", "OBSERVACOES"):
                if t:
                    cel = (f'<details class="obs"><summary>ver</summary>'
                           f'<div class="obs-box">{h.escape(t)}</div></details>')
                else:
                    cel = ""
                classe = "nw"
            elif c in ("Valor no período", "Ticket"):
                try:
                    cel = f"R$ {_brl(float(v))}"
                except (TypeError, ValueError):
                    cel = ""
                try:
                    cel += f'<div class="s">média R$ {_brl(float(r.get("Ticket")))}</div>'
                except (TypeError, ValueError):
                    pass
                classe = "n nw"
            elif c == "Compras (qtd)":
                try:
                    cel = f"<b>{int(float(v))}</b>"
                except (TypeError, ValueError):
                    cel = ""
                classe = "n"
            else:
                cel, classe = h.escape(t), "nw"
            cels.append(f'<td class="{classe}">{cel}</td>')
        corpo.append("<tr>" + "".join(cels) + "</tr>")
    return (f'<div class="rel-wrap"><table class="rel"><thead><tr>{cab}</tr></thead>'
            f'<tbody>{"".join(corpo)}</tbody></table></div>')


EMOJI_POR_NOME = {"verde": "🟢", "amarelo": "🟡", "vermelho": "🔴"}


@st.cache_data(max_entries=3, show_spinner=False)
def uf_cadastro(horario: str) -> pd.Series:
    """UF do fornecedor, lida do endereço no cadastro (ex.: 'PETROPOLIS - MANAUS/AM')."""
    try:
        from regime.planilha import planilha
        v = planilha().worksheet("CadastroFornecedores").get_all_values()
        df = pd.DataFrame(v[1:], columns=v[0])
        cnpj = df["CNPJ"].astype(str).str.replace(r"\D", "", regex=True).str.zfill(14)
        uf = df["ENDERECO"].astype(str).str.extract(r"/\s*([A-Z]{2})\b")[0]
        s = pd.Series(uf.values, index=cnpj.values)
        return s[~s.index.duplicated()].dropna()
    except Exception:
        return pd.Series(dtype=str)


def meses_pelos_parametros(ano: str, sem: str, tri: str, u12: bool, ultimo_ym):
    """Conjunto de (ano, mês) escolhido nos botões; None quando é o período todo."""
    if u12 and ultimo_ym:
        a, m = divmod(int(ultimo_ym), 100)
        ms = set()
        for _ in range(12):
            ms.add((a, m))
            m -= 1
            if m == 0:
                m, a = 12, a - 1
        return ms
    if not ano.isdigit():
        if sem in ("1", "2") or tri in ("1", "2", "3", "4"):
            ano = "2026"
        else:
            return None
    a = int(ano)
    if sem in ("1", "2"):
        return {(a, m) for m in (range(1, 7) if sem == "1" else range(7, 13))}
    if tri in ("1", "2", "3", "4"):
        n = int(tri)
        return {(a, m) for m in range((n - 1) * 3 + 1, n * 3 + 1)}
    return {(a, m) for m in range(1, 13)}


def barra_paginacao(pag: int, paginas: int, tam: int, total: int, extra: dict) -> str:
    """Paginação em HTML: cada botão é um link que mantém os filtros (extra) e troca pag/tam."""
    from urllib.parse import urlencode
    base_qs = urlencode(extra)
    botao = ("display:inline-flex;align-items:center;justify-content:center;min-width:26px;height:26px;"
             "padding:0 6px;border:1px solid rgba(128,128,128,.5);border-radius:6px;color:inherit;"
             "text-decoration:none;box-sizing:border-box;font-size:14px;line-height:1;margin:0 1px")
    ativo = botao + ";background:#D9534F;border-color:#D9534F;color:#fff;font-weight:700"
    desativo = botao + ";opacity:.35;pointer-events:none"

    def link_pag(n, texto, marcado=False, desabilitado=False):
        if desabilitado:
            return f'<span style="{desativo}">{texto}</span>'
        partes = [x for x in (base_qs, f"pag={n}", f"tam={tam}") if x]
        return f'<a href="?{"&".join(partes)}" target="_self" style="{ativo if marcado else botao}">{texto}</a>'

    janela = max(1, min(pag - 4, paginas - 9))
    numeros = range(janela, min(paginas, janela + 9) + 1)
    partes = [link_pag(1, "⏮", desabilitado=pag == 1), link_pag(max(1, pag - 1), "◀", desabilitado=pag == 1)]
    partes += [link_pag(n, str(n), marcado=n == pag) for n in numeros]
    partes += [link_pag(min(paginas, pag + 1), "▶", desabilitado=pag == paginas),
               link_pag(paginas, "⏭", desabilitado=pag == paginas)]
    tamanhos = "".join(
        f'<a href="?{urlencode({**extra, "pag": 1, "tam": t})}" target="_self" style="{ativo if t == tam else botao}">{t}</a>'
        for t in (20, 40, 60))
    info = 'style="font-size:14px;opacity:.75"'
    return (
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-top:10px">'
        f'<span {info}>Página {pag} de {paginas} · {total} fornecedor(es)</span>'
        f'<span style="display:inline-flex;gap:2px;align-items:center">{"".join(partes)}</span>'
        f'<span style="display:inline-flex;gap:4px;align-items:center">{tamanhos}</span>'
        '</div>')


def barra_filtros(qp, regimes: list, ufs: list, total: int, valor: float, periodo_txt: str) -> str:
    import html as h
    from urllib.parse import urlencode

    def link(mud: dict) -> str:
        d = {k: qp[k] for k in qp.keys() if k != "pag"}
        for k, v in mud.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        return "?" + urlencode(d)

    botao = ("display:inline-block;padding:6px 12px;border-radius:6px;font-size:14px;text-decoration:none;"
             "border:1px solid rgba(128,128,128,.35);color:inherit;margin:0 4px 6px 0;white-space:nowrap;line-height:1.2")
    ligado = botao + ";background:#4DB6A0;color:#0b1f1c;border-color:#4DB6A0;font-weight:600"
    campo = ("padding:6px 10px;border-radius:6px;border:1px solid rgba(128,128,128,.35);background:transparent;"
             "color:inherit;font-size:14px;min-width:0")

    def btn(texto, mud, ativo):
        return f'<a href="{h.escape(link(mud))}" target="_self" style="{ligado if ativo else botao}">{texto}</a>'

    ano = str(qp.get("y", ""))
    sem = str(qp.get("s", ""))
    tri = str(qp.get("t", ""))
    u12 = str(qp.get("u12", "")) == "1"
    ct = str(qp.get("ct", "todos"))
    ano_base = ano if ano.isdigit() else "2026"
    tudo = not ano and not u12 and not sem and not tri
    periodos = [btn("Tudo", {"y": None, "s": None, "t": None, "u12": None}, tudo)]
    periodos += [btn(a, {"y": a, "s": None, "t": None, "u12": None},
                     ano == a and not sem and not tri and not u12) for a in ("2024", "2025", "2026")]
    periodos.append(btn("Últimos 12 meses", {"u12": "1", "y": None, "s": None, "t": None}, u12))
    semestres = [btn(f"{s}º sem", {"y": ano_base, "s": s, "t": None, "u12": None}, sem == s) for s in ("1", "2")]
    trimestres = [btn(f"T{t}", {"y": ano_base, "t": t, "s": None, "u12": None}, tri == t) for t in ("1", "2", "3", "4")]
    contratos = [btn("Sem contrato", {"ct": "sem"}, ct == "sem"),
                 btn("Com contrato vigente", {"ct": "com"}, ct == "com"),
                 btn("Todos", {"ct": "todos"}, ct == "todos")]

    def opcoes(pares, atual):
        return "".join(f'<option value="{h.escape(v)}"{" selected" if v == atual else ""}>{h.escape(r)}</option>'
                       for v, r in pares)

    reg_pares = [(r, r) for r in regimes]
    uf_pares = [("Todas", "UF: todas")] + [(u, u) for u in ufs]
    abc_pares = [("Todas", "todas"), ("A", "A"), ("B", "B"), ("C", "C")]
    sem_pares = [("todos", "Todos"), ("verde", "Verde"), ("amarelo", "Amarelo"), ("vermelho", "Vermelho")]
    ocultos = "".join(f'<input type="hidden" name="{k}" value="{h.escape(v)}">' for k, v in (
        ("y", ano), ("s", sem), ("t", tri), ("u12", "1" if u12 else ""), ("ct", ct),
        ("tam", str(qp.get("tam", "20")))))
    formulario = (
        '<form method="get" action="" target="_self" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px">'
        + ocultos
        + f'<input name="q" value="{h.escape(str(qp.get("q", "")))}" placeholder="Buscar por fantasia, razão, código, CNPJ..." style="{campo};flex:1 1 260px">'
        + f'<select name="reg" style="{campo}">{opcoes(reg_pares, str(qp.get("reg", "Todos")))}</select>'
        + f'<select name="uf" style="{campo}">{opcoes(uf_pares, str(qp.get("uf", "Todas")))}</select>'
        + f'<select name="abcq" style="{campo}">{opcoes(abc_pares, str(qp.get("abcq", "Todas")))}</select>'
        + f'<select name="abcv" style="{campo}">{opcoes(abc_pares, str(qp.get("abcv", "Todas")))}</select>'
        + f'<select name="sem" style="{campo}">{opcoes(sem_pares, str(qp.get("sem", "todos")))}</select>'
        + f'<button type="submit" style="{ligado}">Filtrar</button></form>')
    cab = ('<div style="display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center;font-size:14px;margin-bottom:6px">'
           f'<span style="opacity:.8">{h.escape(periodo_txt)}</span>'
           '<span style="opacity:.8">Fornecedores:</span>' + "".join(contratos) + '</div>')
    linha_periodo = '<div style="margin-bottom:4px">' + "".join(periodos) + '</div>'
    linha_sem = ('<div style="margin-bottom:4px"><span style="opacity:.7;font-size:13px;margin-right:6px">Semestre:</span>'
                 + "".join(semestres)
                 + '<span style="opacity:.7;font-size:13px;margin:0 6px">Trimestre:</span>' + "".join(trimestres) + '</div>')
    resumo = (f'<div style="font-size:14px;opacity:.85;margin-top:6px">{total} fornecedores · '
              f'R$ {_brl(valor)} no filtro</div>')
    return '<div>' + cab + linha_periodo + linha_sem + formulario + resumo + '</div>'


GRUPOS_POPUP = [
    ("Identificação", [("Código Protheus", "Código"), ("CPF/CNPJ", "CNPJ"), ("UF", "UF")]),
    ("Compras", [("Quantidade de compras", "Compras (qtd)"), ("Valor de faturamento no período", "Valor no período"),
                 ("Média de faturamento", "Ticket"), ("Primeira compra", "Primeira compra"),
                 ("Última compra", "Última compra")]),
    ("Classificação", [("ABC quantidade", "ABC qtd."), ("ABC valor", "ABC valor"),
                       ("Semáforo fiscal", "Semáforo fiscal"), ("Contrato", "Contrato")]),
    ("Regime e situação", [("Regime informado", "REGIME_INFORMADO"), ("Regime (Receita)", "REGIME_SUGERIDO_API"),
                           ("Origem do regime", "Origem do regime"), ("Divergência", "Divergência"),
                           ("Situação cadastral", "Situação"), ("CND", "CND"), ("Protestos", "Protestos"),
                           ("SUFRAMA", "SUFRAMA"), ("Status no levantamento", "Status")]),
    ("Contato", [("Telefone", "Telefone"), ("E-mails", "E-mails")]),
    ("Acompanhamento", [("Documento", "Documento"), ("Enviado em", "Enviado em"), ("Lembretes", "Lembretes"),
                        ("Respondeu em", "Respondeu em"), ("Observações", "Observações")]),
]
DINHEIRO = {"Valor no período", "Ticket"}


@st.dialog("Dados do fornecedor", width="large")
def mostrar_fornecedor(linha: dict) -> None:
    import html as h
    nome = linha.get("Fornecedor") or linha.get("CNPJ") or ""
    st.markdown(f"#### {h.escape(str(nome))}")
    st.caption(f"CPF/CNPJ {linha.get('CNPJ', '')} · Código Protheus {linha.get('Código', '')}")

    def texto(chave):
        valor = linha.get(chave)
        if valor is None or (isinstance(valor, float) and pd.isna(valor)) or str(valor) == "":
            return "—"
        if chave in DINHEIRO:
            return f"R$ {_brl(float(valor))}"
        return str(valor)
    blocos = []
    for titulo, campos in GRUPOS_POPUP:
        itens = "".join(f'<div class="pop-item"><div class="pop-rot">{h.escape(r)}</div>'
                        f'<div class="pop-val">{h.escape(texto(c))}</div></div>' for r, c in campos)
        blocos.append(f'<div class="pop-caixa"><div class="pop-tit">{titulo}</div>'
                      f'<div class="pop-grade">{itens}</div></div>')
    st.markdown('<style>'
                '.pop-caixa{border:1px solid rgba(128,128,128,.2);border-radius:14px;padding:12px 16px;margin:10px 0;'
                'box-shadow:0 1px 2px rgba(0,0,0,.12)}'
                '.pop-tit{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;opacity:.7;margin-bottom:8px}'
                '.pop-grade{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px 18px}'
                '.pop-item{min-width:0}'
                '.pop-rot{font-size:12px;opacity:.65}'
                '.pop-val{font-size:14px;font-weight:600;overflow-wrap:anywhere}'
                '@media (max-width:640px){.pop-grade{grid-template-columns:repeat(2,minmax(0,1fr))}}'
                '</style>' + "".join(blocos), unsafe_allow_html=True)


@st.fragment(run_every=VERIFICAR_HORARIO_SEG)
def painel():
    agora = agora_dt()
    try:
        df, lido_em = carregar(horario_vigente(agora).isoformat())
    except Exception as e:  # planilha fora do ar não derruba o painel (erro não fica em cache)
        st.error(f"Não foi possível ler a planilha agora ({e}). Nova tentativa em {VERIFICAR_HORARIO_SEG // 60} min.")
        return
    base = df[df["STATUS"] != "ignorado"]
    cont = base["STATUS"].value_counts()
    n = lambda grupo: int(cont[cont.index.isin(grupo)].sum())
    universo = len(base) - n(FORA)
    enviados, responderam = n(ENVIADOS), n(RESPONDERAM)
    doc = int((base["DOCUMENTO_RECEBIDO"].str.lower() == "sim").sum())
    em_lembrete = n({"lembrete_1", "lembrete_2", "lembrete_3"})

    cabecalho(st, universo)
    prox = proximo_horario(agora)
    quando = f"{prox:%H:%M}" if prox.date() == agora.date() else f"{prox:%d/%m} às {prox:%H:%M}"
    lido = f"{lido_em:%H:%M}" if lido_em.date() == agora.date() else f"{lido_em:%d/%m %H:%M}"

    c = st.columns(7)
    kpi(c[0], "Enviados", enviados, f"de {universo}")
    kpi(c[1], "Responderam", responderam, f"{responderam / enviados:.0%} dos enviados" if enviados else "—")
    kpi(c[2], "Documento recebido", doc, "comprovados")
    kpi(c[3], "Aguardando resposta", n(AGUARDANDO), f"{em_lembrete} em lembrete")
    kpi(c[4], "Revisão manual", n({"revisao_manual"}), "resposta ambígua ou conflito")
    kpi(c[5], "Fora do envio", n(FORA), "sem e-mail, CNPJ inválido ou erro")
    acrescimos = int((df.get("ORIGEM_CADASTRO", pd.Series(dtype=str)) == "acréscimo manual").sum())
    kpi(c[6], "Acréscimo manual", acrescimos, "fornecedores fora da base")

    st.markdown(f"<p style='margin:18px 0 0;font-size:14px;opacity:.8'>Andamento dos {universo} fornecedores no envio</p>",
                unsafe_allow_html=True)
    partes, legenda = [], []
    for rotulo, sts, cor in ETAPAS:
        q = n(set(sts))
        if q:
            partes.append(f'<div style="flex:{q};background:{cor}" title="{rotulo}: {q}"></div>')
        legenda.append(f'<span><i style="background:{cor}"></i>{rotulo} {q}</span>')
    # progresso = fornecedores que responderam ao levantamento (respondido + comprovado) sobre os que estão no envio
    informaram = n(RESPONDERAM)  # mesma conta do card "Responderam" (respondido + revisão manual + comprovado)
    pct = informaram / universo if universo else 0
    pct_comp = n({"comprovado"}) / universo if universo else 0
    st.markdown(f'<div class="barra-linha"><div class="barra">{"".join(partes)}</div>'
                f'<div class="pct" title="{informaram} de {universo} já informaram o regime"><b>{pct:.0%}</b>'
                f'<small>responderam · {pct_comp:.0%} comprovados</small></div></div>'
                f'<div class="leg">{"".join(legenda)}</div>', unsafe_allow_html=True)

    st.write("")
    e, d = st.columns(2)
    with e.container(border=True, height=195):
        st.markdown("**Regime informado pelos fornecedores**")
        inf = base["REGIME_INFORMADO"].value_counts()
        maior = max([int(inf.get(r, 0)) for r in REGIMES] + [1])
        linhas = "".join(f'<span>{r}</span><b style="width:{int(inf.get(r, 0)) / maior:.0%}"></b>'
                         f'<span style="text-align:right">{int(inf.get(r, 0))}</span>' for r in REGIMES)
        st.markdown(f'<div class="reg">{linhas}</div>', unsafe_allow_html=True)
        div = int(base.apply(lambda r: diverge(r["REGIME_INFORMADO"], r["REGIME_SUGERIDO_API"]), axis=1).sum())
        st.caption(f"Divergências entre o informado e a consulta de CNPJ: {div}")
    with d.container(border=True, height=195):
        st.markdown("**Últimas atualizações do agente**")
        mov = base[base["STATUS"].isin(ENVIADOS | {"erro"})].sort_values("ATUALIZADO_EM", ascending=False).head(5)
        if mov.empty:
            st.caption("Nenhum envio ainda. As respostas aparecem aqui assim que o agente as ler.")
        else:
            itens = "".join(f"<div><small>{r['ATUALIZADO_EM'][8:10]}/{r['ATUALIZADO_EM'][5:7]} "
                            f"{r['ATUALIZADO_EM'][11:16]}</small>{frase_evento(r)}</div>"
                            for _, r in mov.iterrows())
            st.markdown(f'<div class="feed">{itens}</div>', unsafe_allow_html=True)

    st.write("")
    formulario_manual(df)

    st.write("")
    @st.fragment
    def tabela_levantamento():
        uf_map = uf_cadastro(horario_vigente(agora).isoformat())
        ufs_opcoes = sorted(v for v in uf_map.dropna().unique() if v)
        p1, p2 = st.columns([3, 2])
        periodo = p1.radio("Período", ["Tudo", "2024", "2025", "2026", "Últimos 12 meses"], horizontal=True, key="per")
        contrato_lbl = p2.radio("Fornecedores", ["Todos", "Sem contrato", "Com contrato vigente"], horizontal=True, key="ctr")
        s1, s3 = st.columns([10, 1.5])
        recorte = s1.radio("Semestre ou trimestre (um por vez)", ["—", "1º sem", "2º sem", "T1", "T2", "T3", "T4"],
                           horizontal=True, key="recorte")
        ano_sr = s3.selectbox("Ano do recorte", ["2024", "2025", "2026"], index=2, key="ano_sr")
        f1, f2, f3, f4, f5, f6 = st.columns([3, 2, 2, 1.5, 1.5, 1.5])
        busca = f1.text_input("Buscar fornecedor, código ou CNPJ", key="busca")
        regime_sel = f2.selectbox("Regime informado", ["Todos"] + REGIMES + ["Sem resposta"], key="reg")
        uf_sel = f3.selectbox("UF", ["Todas"] + ufs_opcoes, key="uf")
        abc_qtd_sel = f4.selectbox("ABC qtd.", ["Todas", "A", "B", "C"], key="abcq")
        abc_valor_sel = f5.selectbox("ABC valor", ["Todas", "A", "B", "C"], key="abcv")
        sem_rotulo = f6.selectbox("Semáforo", ["Todos", "🟢 Verde", "🟡 Amarelo", "🔴 Vermelho"], key="sem")
        sem_sel = {"Todos": "todos", "🟢 Verde": "verde", "🟡 Amarelo": "amarelo", "🔴 Vermelho": "vermelho"}[sem_rotulo]
        contrato_sel = {"Todos": "todos", "Sem contrato": "sem", "Com contrato vigente": "com"}[contrato_lbl]
        sem_per = {"1º sem": "1", "2º sem": "2"}.get(recorte, "")
        tri_sel = {"T1": "1", "T2": "2", "T3": "3", "T4": "4"}.get(recorte, "")
        u12 = periodo == "Últimos 12 meses"
        ano_recorte = periodo if periodo.isdigit() else ano_sr
        ano_sel = ano_recorte if (sem_per or tri_sel) else ("" if periodo in ("Tudo", "Últimos 12 meses") else periodo)
        busca = busca.strip()

        tab = df.copy()
        # uma tabela só: inclui os CNPJs da situação fiscal que não estão no levantamento (sem envio)
        sf_todos = situacao_fiscal(horario_vigente(agora).isoformat())
        if not sf_todos.empty:
            fora = sf_todos[~sf_todos["CNPJ"].isin(df["ID"])]
            if not fora.empty:
                extra = pd.DataFrame("", index=range(len(fora)), columns=df.columns)
                extra["ID"] = fora["CNPJ"].values
                extra["CNPJ"] = fora["CNPJ"].values
                extra["FORNECEDOR"] = fora["NOME"].values if "NOME" in fora.columns else ""
                tab = pd.concat([tab, extra], ignore_index=True)
        tab["Status"] = tab["STATUS"].map(ROTULO).fillna(tab["STATUS"])
        tab["Divergência"] = tab.apply(lambda r: "Sim" if diverge(r["REGIME_INFORMADO"], r["REGIME_SUGERIDO_API"]) else "", axis=1)
        abc = abc_fornecedores(horario_vigente(agora).isoformat()).set_index("CNPJ")
        tab["ABC qtd."] = tab["ID"].map(abc["ABC_QTD"]).fillna("")
        tab["ABC valor"] = tab["ID"].map(abc["ABC_VALOR"]).fillna("")
        tab["Código"] = tab["ID"].map(abc["CODIGOS"]).fillna("")
        tab["Telefone"] = tab["ID"].map(telefones_cadastro(horario_vigente(agora).isoformat())).fillna("")
        uf_map = uf_cadastro(horario_vigente(agora).isoformat())
        tab["UF"] = tab["ID"].map(uf_map).fillna("")
        ufs_opcoes = sorted(v for v in uf_map.dropna().unique() if v)
        tab["Semáforo fiscal"] = tab["ID"].map(semaforo_fiscal(horario_vigente(agora).isoformat())).map(lambda s: EMOJI_SEMAFORO.get(s, "")).fillna("")
        sf = situacao_fiscal(horario_vigente(agora).isoformat())
        if sf.empty:
            sf = pd.DataFrame(columns=["CNPJ", "SITUACAO_CADASTRAL", "CND", "PROTESTOS", "SUFRAMA"])
        sf = sf.set_index("CNPJ")
        tab["Situação"] = tab["ID"].map(sf["SITUACAO_CADASTRAL"]).fillna("")
        tab["CND"] = tab["ID"].map(sf["CND"]).fillna("")
        tab["Protestos"] = tab["ID"].map(sf["PROTESTOS"]).fillna("")
        tab["SUFRAMA"] = tab["ID"].map(sf["SUFRAMA"]).fillna("")
        cm, ct = compras_contratos(horario_vigente(agora).isoformat())
        estado = ct.groupby("CNPJ")["SITUACAO"].apply(lambda s: "Vigente" if (s == "Vigente").any() else "Encerrado") if not ct.empty else pd.Series(dtype=str)
        tab["Contrato"] = tab["ID"].map(estado).fillna("Sem contrato")
        ultimo_ym = int(cm["YM"].max()) if not cm.empty else None
        meses = meses_pelos_parametros(ano_sel, sem_per, tri_sel, u12, ultimo_ym)
        if not cm.empty:
            base_cm = cm if meses is None else cm[cm.apply(lambda r: (int(r["ANO"]), int(r["MES"])) in meses, axis=1)]
            resumo = base_cm.groupby("CNPJ").agg(qtd=("QTD", "sum"), valor=("VALOR", "sum"),
                                                 ini=("YM", "min"), fim=("YM", "max"))
        else:
            resumo = pd.DataFrame(columns=["qtd", "valor", "ini", "fim"])
        tab["Compras (qtd)"] = tab["ID"].map(resumo["qtd"]).fillna(0).astype(int)
        tab["Valor no período"] = tab["ID"].map(resumo["valor"]).fillna(0.0)
        tab["Ticket"] = (tab["Valor no período"] / tab["Compras (qtd)"]).where(tab["Compras (qtd)"] > 0, 0.0)
        tab["Primeira compra"] = tab["ID"].map(resumo["ini"]).map(formato_mes).fillna("")
        tab["Última compra"] = tab["ID"].map(resumo["fim"]).map(formato_mes).fillna("")
        if busca:
            b = busca.upper()
            dig = "".join(ch for ch in b if ch.isdigit())
            tab = tab[tab["FORNECEDOR"].str.upper().str.contains(b, regex=False)
                      | (tab["ID"].str.contains(dig, regex=False) if dig else False)]
        if regime_sel == "Sem resposta":
            tab = tab[tab["REGIME_INFORMADO"] == ""]
        elif regime_sel != "Todos":
            tab = tab[tab["REGIME_INFORMADO"] == regime_sel]
        if uf_sel != "Todas":
            tab = tab[tab["UF"] == uf_sel]
        if abc_qtd_sel != "Todas":
            tab = tab[tab["ABC qtd."] == abc_qtd_sel]
        if abc_valor_sel != "Todas":
            tab = tab[tab["ABC valor"] == abc_valor_sel]
        if sem_sel in EMOJI_POR_NOME:
            tab = tab[tab["Semáforo fiscal"] == EMOJI_POR_NOME[sem_sel]]
        if contrato_sel == "sem":
            tab = tab[tab["Contrato"] == "Sem contrato"]
        elif contrato_sel == "com":
            tab = tab[tab["Contrato"] == "Vigente"]

        tab["Origem do regime"] = tab["ORIGEM_REGIME"].where(tab["ORIGEM_REGIME"] != "",
                                                              tab["REGIME_INFORMADO"].map(lambda x: "e-mail" if x else ""))
        tab["Período"] = tab["Primeira compra"] + " a " + tab["Última compra"]
        vis = (tab[["FORNECEDOR", "Compras (qtd)", "Valor no período", "Ticket", "ABC qtd.", "ABC valor", "Período", "CNPJ", "UF",
                   "REGIME_INFORMADO", "REGIME_SUGERIDO_API", "Código", "Semáforo fiscal", "Situação", "CND", "Protestos",
                   "SUFRAMA", "Contrato", "Telefone", "EMAILS", "Status", "Origem do regime", "Divergência",
                   "Primeira compra", "Última compra", "DOCUMENTO_RECEBIDO", "DATA_ENVIO", "QTD_LEMBRETES",
                   "DATA_RESPOSTA", "OBSERVACOES"]]
            .rename(columns={
                    "FORNECEDOR": "Fornecedor", "REGIME_INFORMADO": "Regime informado", "REGIME_SUGERIDO_API": "Sugerido (API)",
                    "DOCUMENTO_RECEBIDO": "Documento", "DATA_ENVIO": "Enviado em", "QTD_LEMBRETES": "Lembretes",
                    "DATA_RESPOSTA": "Respondeu em", "EMAILS": "E-mails", "OBSERVACOES": "Observações"}))
        import calendar
        if meses:
            a1, m1 = min(meses)
            a2, m2 = max(meses)
        else:
            a1, m1 = divmod(int(cm["YM"].min()), 100) if not cm.empty else (2024, 1)
            a2, m2 = divmod(ultimo_ym, 100) if ultimo_ym else (2026, 12)
        periodo_txt = f"De 01/{m1:02d}/{a1} até {calendar.monthrange(a2, m2)[1]:02d}/{m2:02d}/{a2}"
        st.caption(f"{periodo_txt} · {len(vis)} fornecedores · R$ {_brl(float(vis['Valor no período'].sum()))} no filtro")
        def limpar_filtros():
            valores = {"per": "Tudo", "ctr": "Todos", "recorte": "—", "ano_sr": "2026", "busca": "",
                       "reg": "Todos", "uf": "Todas", "abcq": "Todas", "abcv": "Todas", "sem": "Todos"}
            for chave, valor in valores.items():
                st.session_state[chave] = valor
            st.session_state["pag"] = 1
        cab, reg, lim, att, bt = st.columns([6, 1.1, 1.1, 1.1, 1.1])
        if att.button("Atualizar agora", key="atualizar", width="stretch"):
            carregar.clear()
            st.rerun()
        if reg.button("Registrar regime", key="abrir_registro", width="stretch"):
            dialogo_manual(df)
        lim.button("Limpar filtros", key="limpar", on_click=limpar_filtros, width="stretch")
        cab.caption(f"{len(vis)} fornecedor(es) na lista · classe ABC pela quantidade de notas e pelo valor comprado")
        bt.download_button("Baixar Excel", excel(vis), file_name=f"levantamento_regime_{datetime.date.today():%Y%m%d}.xlsx", width="stretch")
        st.markdown(TABELA_CSS, unsafe_allow_html=True)
        qp = st.query_params
        tam = int(st.session_state.get("tam", 20))
        paginas = max(1, -(-len(vis) // tam))
        pag = min(max(1, int(st.session_state.get("pag", 1))), paginas)
        ini = (pag - 1) * tam
        st.markdown(TABELA_CSS, unsafe_allow_html=True)
        pagina_df = vis.iloc[ini:ini + tam]
        evento = st.dataframe(pagina_df, hide_index=True, width="stretch", height=560, on_select="rerun",
                              selection_mode="single-row", column_config={
            "Valor no período": st.column_config.NumberColumn("Valor de faturamento no período", format="R$ %.2f"),
            "Ticket": st.column_config.NumberColumn("Média de faturamento", format="R$ %.2f"),
            "Compras (qtd)": st.column_config.NumberColumn("Qtd. de compras", format="%d"),
        })
        st.caption(f"{len(vis)} fornecedor(es) · clique na linha para ver todos os dados")
        selecionados = evento.selection.rows if evento and evento.selection else []
        if selecionados:
            mostrar_fornecedor(pagina_df.iloc[selecionados[0]].to_dict())
        def ir_pag(n):
            st.session_state["pag"] = n

        def ir_tam(n):
            st.session_state["tam"] = n
            st.session_state["pag"] = 1
        janela = max(1, min(pag - 4, paginas - 9))
        numeros = list(range(janela, min(paginas, janela + 9) + 1))
        esq, meio, _ = st.columns([35, 30, 35])
        esq.caption(f"Página {pag} de {paginas}")

        def pagina_mudou():
            escolha = st.session_state.get("pg_pills")
            if escolha is None:
                st.session_state["pg_pills"] = str(pag)
                return
            alvo = {"⏮": 1, "◀": pag - 1, "▶": pag + 1, "⏭": paginas}.get(escolha, escolha)
            nova = max(1, min(paginas, int(alvo)))
            st.session_state["pag"] = nova
            st.session_state["pg_pills"] = str(nova)

        janela = max(1, min(pag - 4, paginas - 9))
        numeros = [str(n) for n in range(janela, min(paginas, janela + 9) + 1)]
        opcoes_pg = ["⏮", "◀"] + numeros + ["▶", "⏭"]
        with meio:
            st.pills("Página", opcoes_pg, default=str(pag), key="pg_pills", on_change=pagina_mudou,
                     label_visibility="collapsed")


    if LOGIN_ATIVO and "usuario" not in st.session_state:
        tela_login()
        st.markdown('<div class="signature-fixed">Created by SS.</div>', unsafe_allow_html=True)
        st.stop()
    if LOGIN_ATIVO:
      with st.sidebar:
        st.caption(f"Acesso: {st.session_state['usuario']}")
        if st.button("Sair"):
            st.session_state.pop("usuario", None)
            st.rerun()
    tabela_levantamento()
    st.markdown(f'<p style="text-align:right;font-size:12px;opacity:.7;margin:18px 0 0">Atualizado às {lido} · '
                f'próxima: {quando}</p>', unsafe_allow_html=True)

painel()
st.markdown('<div class="signature-fixed">Created by SS.</div>', unsafe_allow_html=True)
st.markdown('<style>@media (min-width: 641px) {.assinatura-mobile {display:none;}}</style><p class="assinatura-mobile" style="font-size:11px;font-weight:700;color:#7a8a8a;margin-top:24px">Created by SS.</p>', unsafe_allow_html=True)
