import io
import json
import logging
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from html import escape

from scripts.exportar_estoque_bling import unificar_estoques, salvar_consolidado
from scripts.gerar_planilha_expedicao import gerar_planilha_contagem
from scripts.integrar_bling_api import buscar_base_produtos_bling_api
from scripts.validar_contagem import validar_inventario

from scripts.quebrar_por_localizacao import (
    gerar_arquivos_por_localizacao,
    listar_localizacoes_disponiveis,
    resumo_por_localizacao
)

from scripts.motor_contagem import criar_ou_carregar_contagem
from scripts.recontagem_inteligente import gerar_recontagem_inteligente

from scripts.motor_bipagem_rapida import (
    listar_ruas_disponiveis,
    criar_ou_carregar_bipagem_rapida
)

from scripts.exportar_planilha_final_contagem import gerar_planilha_final_contagem
from scripts.utils_contagem import normalizar_localizacao_para_arquivo
from scripts.google_sheets_excesso import carregar_excesso_google_sheets


# -----------------------------------------------------------------------------
# CONFIGURAÇÃO
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="Automação de Inventário",
    page_icon="📦",
    layout="wide"
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


CAMINHO_CONSOLIDADO = "data/processado/estoque_consolidado.csv"
CAMINHO_PLANILHA = "output/planilhas/planilha_inventario.xlsx"
CAMINHO_RELATORIO = "output/relatorios/relatorio_divergencias.xlsx"
CAMINHO_RESUMO = "output/relatorios/resumo_inventario.json"
CAMINHO_RECONTAGEM = "output/planilhas/recontagem.xlsx"


# -----------------------------------------------------------------------------
# AUXILIARES GERAIS
# -----------------------------------------------------------------------------
def adicionar_log(mensagem: str) -> None:
    """
    Adiciona mensagem ao painel de logs evitando duplicidade.
    """
    if "logs_execucao" not in st.session_state:
        st.session_state["logs_execucao"] = []

    if mensagem not in st.session_state["logs_execucao"]:
        st.session_state["logs_execucao"].append(mensagem)

    logger.info(mensagem)


def limpar_logs() -> None:
    """
    Limpa logs da sessão.
    """
    st.session_state["logs_execucao"] = []


def ler_arquivo_bytes(caminho: str) -> bytes:
    """
    Lê arquivo em bytes para download.
    """
    with open(caminho, "rb") as f:
        return f.read()


def garantir_estrutura_pastas() -> None:
    """
    Garante a existência das pastas principais do projeto.
    """
    pastas = [
        "data/bruto",
        "data/processado",
        "data/processado/contagens_local",
        "data/processado/contagens_rua",
        "output",
        "output/planilhas",
        "output/relatorios",
        "output/inventario_por_local",
        "scripts",
        "config"
    ]

    for pasta in pastas:
        Path(pasta).mkdir(parents=True, exist_ok=True)


def limpar_estado_validacao() -> None:
    """
    Limpa estados da validação tradicional.
    """
    chaves = [
        "df_validacao",
        "resumo_validacao",
        "validacao_realizada",
        "filtro_status_validacao",
        "filtro_criticidade_validacao"
    ]

    for chave in chaves:
        if chave in st.session_state:
            del st.session_state[chave]


def limpar_estado_contagem_local() -> None:
    """
    Limpa estados da contagem por localização exata.
    """
    chaves = [
        "contagem_local_obj",
        "localizacao_contagem_atual",
        "ultimo_bip_resultado",
        "json_contagem_finalizada",
        "arquivo_recontagem_local",
        "filtro_contagem_local"
    ]

    for chave in chaves:
        if chave in st.session_state:
            del st.session_state[chave]


def limpar_estado_bipagem_rapida() -> None:
    """
    Limpa estados da bipagem rápida por rua.
    """
    chaves = [
        "bipagem_rapida_obj",
        "rua_bipagem_atual",
        "ultimo_lancamento_rapido",
        "json_bipagem_rapida",
        "arquivo_recontagem_rapida",
        "filtro_bipagem_rapida",
        "select_localizacao_bipagem_card",
        "select_produto_bipagem_card",
        "form_bipagem_reset_id"
    ]

    for chave in list(st.session_state.keys()):
        if (
            chave.startswith("quantidade_card_bipagem_")
            or chave.startswith("validade_card_bipagem_")
            or chave in chaves
        ):
            del st.session_state[chave]


def limpar_arquivos_antigos():
    """
    Remove arquivos antigos de entrada/processamento/saída.
    Também limpa estados de tela.
    """
    arquivos_removidos = []

    pastas_para_limpar = [
        "data/bruto",
        "data/processado",
        "output/planilhas",
        "output/relatorios"
    ]

    for pasta in pastas_para_limpar:
        path_pasta = Path(pasta)

        if path_pasta.exists():
            for arquivo in path_pasta.glob("*"):
                if arquivo.is_file():
                    arquivo.unlink()
                    arquivos_removidos.append(str(arquivo))

    for temp in Path(".").glob("temp_contagem*"):
        if temp.is_file():
            temp.unlink()
            arquivos_removidos.append(str(temp))

    limpar_estado_validacao()
    limpar_estado_contagem_local()
    limpar_estado_bipagem_rapida()

    return arquivos_removidos


# -----------------------------------------------------------------------------
# AUXILIARES VALIDAÇÃO TRADICIONAL
# -----------------------------------------------------------------------------
def estilizar_validacao(df: pd.DataFrame):
    """
    Aplica cores no preview da validação tradicional.
    """
    def colorir_linha(row):
        if row["criticidade"] == "CRÍTICA":
            return ["background-color: #f8d7da"] * len(row)

        if row["criticidade"] == "BAIXA":
            return ["background-color: #fff3cd"] * len(row)

        if row["status"] == "OK":
            return ["background-color: #d4edda"] * len(row)

        return [""] * len(row)

    return df.style.apply(colorir_linha, axis=1)


def preparar_dataframe_dashboard_validacao(df_validacao: pd.DataFrame) -> pd.DataFrame:
    """
    Prepara DataFrame para visualização executiva da validação.
    """
    df = df_validacao.copy()

    if "diferenca" not in df.columns:
        raise ValueError("DataFrame de validação sem coluna 'diferenca'.")

    df["diferenca"] = pd.to_numeric(
        df["diferenca"],
        errors="coerce"
    ).fillna(0).astype(int)

    df["diferenca_abs"] = df["diferenca"].abs()

    def tipo_divergencia(valor: int) -> str:
        if valor == 0:
            return "OK"
        if valor < 0:
            return "FALTA"
        return "SOBRA"

    df["tipo_divergencia"] = df["diferenca"].apply(tipo_divergencia)

    if "status" not in df.columns:
        df["status"] = df["diferenca"].apply(
            lambda x: "OK" if x == 0 else "DIVERGENTE"
        )

    if "criticidade" not in df.columns:
        df["criticidade"] = df["status"].apply(
            lambda x: "OK" if x == "OK" else "NÃO CLASSIFICADO"
        )

    return df


def calcular_metricas_validacao(df_validacao: pd.DataFrame) -> dict:
    """
    Calcula métricas principais para o dashboard.
    """
    df = preparar_dataframe_dashboard_validacao(df_validacao)

    total_skus = int(len(df))
    ok = int((df["status"] == "OK").sum())
    divergentes = int((df["status"] == "DIVERGENTE").sum())
    faltas = int((df["tipo_divergencia"] == "FALTA").sum())
    sobras = int((df["tipo_divergencia"] == "SOBRA").sum())
    criticas = int(
        df["criticidade"]
        .astype(str)
        .str.upper()
        .isin(["CRÍTICA", "CRITICA"])
        .sum()
    )
    impacto_total = int(df["diferenca_abs"].sum())

    acuracidade = round((ok / total_skus) * 100, 2) if total_skus > 0 else 0.0
    percentual_divergente = round((divergentes / total_skus) * 100, 2) if total_skus > 0 else 0.0

    return {
        "total_skus": total_skus,
        "ok": ok,
        "divergentes": divergentes,
        "faltas": faltas,
        "sobras": sobras,
        "criticas": criticas,
        "impacto_total": impacto_total,
        "acuracidade": acuracidade,
        "percentual_divergente": percentual_divergente
    }


def obter_colunas_existentes(df: pd.DataFrame, colunas: list) -> list:
    """
    Retorna somente colunas existentes no DataFrame.
    """
    return [col for col in colunas if col in df.columns]


def exibir_kpis_validacao(metricas: dict) -> None:
    """
    Exibe KPIs principais da validação.
    """
    st.subheader("📌 Resumo Executivo")

    col1, col2, col3, col4, col5, col6 = st.columns(6)

    col1.metric("Total SKUs", metricas["total_skus"])
    col2.metric("OK", metricas["ok"])
    col3.metric(
        "Divergentes",
        metricas["divergentes"],
        f"{metricas['percentual_divergente']}%"
    )
    col4.metric("Acuracidade", f"{metricas['acuracidade']}%")
    col5.metric("Faltas", metricas["faltas"])
    col6.metric("Sobras", metricas["sobras"])



def exibir_graficos_validacao(df_validacao: pd.DataFrame) -> None:
    """
    Exibe gráficos principais do dashboard.
    - Col 1: Barras — Status Geral
    - Col 2: Pizza — Faltas x Sobras
    """
    df = preparar_dataframe_dashboard_validacao(df_validacao)

    st.subheader("📊 Diagnóstico Visual")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**Status Geral**")

        status_count = (
            df["status"]
            .value_counts()
            .rename_axis("status")
            .reset_index(name="quantidade")
        )

        st.bar_chart(
            status_count,
            x="status",
            y="quantidade",
            use_container_width=True
        )

    with col2:
        st.markdown("**Faltas x Sobras**")

        tipo_df = df[df["tipo_divergencia"] != "OK"].copy()

        if tipo_df.empty:
            st.info("Nenhuma falta ou sobra encontrada.")
        else:
            tipo_count = (
                tipo_df["tipo_divergencia"]
                .value_counts()
                .rename_axis("tipo")
                .reset_index(name="quantidade")
            )

            fig = px.pie(
                tipo_count,
                values="quantidade",
                names="tipo",
                color="tipo",
                color_discrete_map={
                    "FALTA": "#EF553B",
                    "SOBRA": "#00CC96"
                },
                hole=0.35
            )

            fig.update_traces(
                textposition="inside",
                textinfo="percent+label",
                hovertemplate="<b>%{label}</b><br>Quantidade: %{value}<br>%{percent}<extra></extra>"
            )

            fig.update_layout(
                margin=dict(t=10, b=10, l=10, r=10),
                showlegend=True,
                legend=dict(orientation="h", yanchor="bottom", y=-0.2)
            )

            st.plotly_chart(fig, use_container_width=True)


def exibir_top_divergencias_validacao(df_validacao: pd.DataFrame) -> None:
    """
    Exibe Top 10 faltas e Top 10 sobras.
    """
    df = preparar_dataframe_dashboard_validacao(df_validacao)

    st.subheader("🎯 Principais Divergências")

    col1, col2 = st.columns(2)

    colunas_base = [
        "Cód",
        "Descrição",
        "Localização",
        "Estoq",
        "estoque_sistema",
        "diferenca",
        "criticidade"
    ]

    with col1:
        st.markdown("**Top 10 Faltas**")

        faltas = (
            df[df["tipo_divergencia"] == "FALTA"]
            .sort_values("diferenca", ascending=True)
            .head(10)
        )

        if faltas.empty:
            st.success("Nenhuma falta encontrada.")
        else:
            st.dataframe(
                faltas[obter_colunas_existentes(faltas, colunas_base)],
                use_container_width=True,
                hide_index=True
            )

    with col2:
        st.markdown("**Top 10 Sobras**")

        sobras = (
            df[df["tipo_divergencia"] == "SOBRA"]
            .sort_values("diferenca", ascending=False)
            .head(10)
        )

        if sobras.empty:
            st.success("Nenhuma sobra encontrada.")
        else:
            st.dataframe(
                sobras[obter_colunas_existentes(sobras, colunas_base)],
                use_container_width=True,
                hide_index=True
            )


def exibir_analise_localizacao_validacao(df_validacao: pd.DataFrame) -> None:
    """
    Exibe análise por localização em expander.
    """
    df = preparar_dataframe_dashboard_validacao(df_validacao)

    coluna_local = "Localização" if "Localização" in df.columns else None

    if not coluna_local:
        return

    df["ok_flag"] = (df["status"] == "OK").astype(int)
    df["divergente_flag"] = (df["status"] == "DIVERGENTE").astype(int)
    df["falta_flag"] = (df["tipo_divergencia"] == "FALTA").astype(int)
    df["sobra_flag"] = (df["tipo_divergencia"] == "SOBRA").astype(int)

    analise = (
        df.groupby(coluna_local, as_index=False)
        .agg(
            total_skus=("status", "count"),
            ok=("ok_flag", "sum"),
            divergentes=("divergente_flag", "sum"),
            faltas=("falta_flag", "sum"),
            sobras=("sobra_flag", "sum"),
            impacto_total=("diferenca_abs", "sum")
        )
    )

    analise["acuracidade_%"] = (
        (analise["ok"] / analise["total_skus"]) * 100
    ).round(2)

    analise = analise.sort_values(
        by=["divergentes", "impacto_total"],
        ascending=[False, False]
    ).reset_index(drop=True)

    with st.expander("📍 Análise por Localização"):
        st.dataframe(
            analise,
            use_container_width=True,
            hide_index=True
        )


def exibir_criticidade_validacao(df_validacao: pd.DataFrame) -> None:
    """
    Exibe análise por criticidade dentro de expander.
    """
    df = preparar_dataframe_dashboard_validacao(df_validacao)

    with st.expander("🚨 Análise por Criticidade"):
        col1, col2 = st.columns([1, 2])

        with col1:
            criticidade_count = (
                df["criticidade"]
                .value_counts()
                .rename_axis("criticidade")
                .reset_index(name="quantidade")
            )

            st.dataframe(
                criticidade_count,
                use_container_width=True,
                hide_index=True
            )

        with col2:
            st.bar_chart(
                criticidade_count,
                x="criticidade",
                y="quantidade",
                use_container_width=True
            )


def exibir_resultado_validacao() -> None:
    """
    Exibe a validação de forma mais executiva, estilo dashboard BI.
    """
    if not st.session_state.get("validacao_realizada"):
        return

    df_validacao = st.session_state["df_validacao"]

    df_dashboard = preparar_dataframe_dashboard_validacao(df_validacao)
    metricas = calcular_metricas_validacao(df_dashboard)

    if metricas["criticas"] > 0:
        st.warning(
            f"🚨 Existem {metricas['criticas']} divergências críticas. "
            "Veja os detalhes nas seções abaixo."
        )
    elif metricas["divergentes"] > 0:
        st.info(
            f"ℹ️ Existem {metricas['divergentes']} divergências para análise."
        )
    else:
        st.success("✅ Inventário sem divergências.")

    exibir_kpis_validacao(metricas)
    exibir_graficos_validacao(df_dashboard)
    exibir_top_divergencias_validacao(df_dashboard)
    exibir_analise_localizacao_validacao(df_dashboard)
    exibir_criticidade_validacao(df_dashboard)

    st.subheader("📥 Downloads")

    col1, col2 = st.columns(2)

    with col1:
        if Path(CAMINHO_RELATORIO).exists():
            st.download_button(
                label="⬇️ Relatório de Divergências",
                data=ler_arquivo_bytes(CAMINHO_RELATORIO),
                file_name="relatorio_divergencias.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

    with col2:
        if Path(CAMINHO_RECONTAGEM).exists():
            st.download_button(
                label="⬇️ Arquivo de Recontagem",
                data=ler_arquivo_bytes(CAMINHO_RECONTAGEM),
                file_name="recontagem.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

    if st.button("🧹 Limpar resultado da validação"):
        limpar_estado_validacao()
        st.rerun()


# -----------------------------------------------------------------------------
# CRUZAMENTO BIPAGEM + EXCESSO GOOGLE SHEETS
# -----------------------------------------------------------------------------
def cruzar_bipagem_com_excesso(
    df_excesso: pd.DataFrame,
    diretorio_contagens_rua: str = "data/processado/contagens_rua"
) -> pd.DataFrame:
    """
    Cruza bipagem rápida (JSONs por rua) com excesso do Google Sheets.

    contado_real = contado_bipagem + contado_excesso
    """
    caminho_base = Path("data/processado/estoque_consolidado.csv")

    if not caminho_base.exists():
        raise FileNotFoundError(
            "Base consolidada não encontrada. "
            "Importe o CSV do Bling primeiro na aba de importação."
        )

    df_base = pd.read_csv(caminho_base, dtype=str, keep_default_na=False)
    df_base["cod"] = df_base["cod"].astype(str).str.strip()
    df_base["estoque_sistema"] = (
        pd.to_numeric(df_base["estoque_sistema"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    # Consolida bipagem dos JSONs
    diretorio = Path(diretorio_contagens_rua)
    registros_bipagem = []

    if diretorio.exists():
        for arquivo_json in sorted(diretorio.glob("contagem_RUA_*.json")):
            try:
                with open(arquivo_json, "r", encoding="utf-8") as f:
                    dados = json.load(f)

                for item in dados.get("itens", []):
                    cod = str(item.get("cod", "")).strip()
                    contado = item.get("contado", 0)

                    if not cod:
                        continue

                    registros_bipagem.append({
                        "cod": cod,
                        "contado_bipagem": int(contado) if contado else 0
                    })

            except Exception as e:
                st.warning(f"Erro ao ler {arquivo_json.name}: {e}")

    if registros_bipagem:
        df_bipagem = pd.DataFrame(registros_bipagem)
        df_bipagem["cod"] = df_bipagem["cod"].astype(str).str.strip()
        df_bipagem = (
            df_bipagem
            .groupby("cod", as_index=False)
            .agg(contado_bipagem=("contado_bipagem", "sum"))
        )
    else:
        df_bipagem = pd.DataFrame(columns=["cod", "contado_bipagem"])

    df_resultado = df_base.copy()
    df_resultado = df_resultado.merge(df_bipagem, on="cod", how="left")
    df_resultado["contado_bipagem"] = df_resultado["contado_bipagem"].fillna(0).astype(int)

    df_excesso_merge = df_excesso[["cod", "contado_excesso"]].copy()
    df_excesso_merge["cod"] = df_excesso_merge["cod"].astype(str).str.strip()

    df_resultado = df_resultado.merge(df_excesso_merge, on="cod", how="left")
    df_resultado["contado_excesso"] = df_resultado["contado_excesso"].fillna(0).astype(int)

    df_resultado["contado_real"] = df_resultado["contado_bipagem"] + df_resultado["contado_excesso"]
    df_resultado["diferenca_real"] = df_resultado["contado_real"] - df_resultado["estoque_sistema"]
    df_resultado["status_real"] = df_resultado["diferenca_real"].apply(
        lambda x: "OK" if x == 0 else "DIVERGENTE"
    )

    def classificar_criticidade_real(row) -> str:
        if row["status_real"] == "OK":
            return "OK"
        limite = max(5, row["estoque_sistema"] * 0.1)
        return "CRÍTICA" if abs(row["diferenca_real"]) > limite else "BAIXA"

    df_resultado["criticidade_real"] = df_resultado.apply(classificar_criticidade_real, axis=1)
    df_resultado["tipo_divergencia_real"] = df_resultado["diferenca_real"].apply(
        lambda x: "OK" if x == 0 else ("FALTA" if x < 0 else "SOBRA")
    )
    df_resultado["diferenca_abs_real"] = df_resultado["diferenca_real"].abs()

    return df_resultado.sort_values(by=["diferenca_abs_real"], ascending=False).reset_index(drop=True)


def _exibir_resultado_cruzamento(
    df_cruzado: pd.DataFrame,
    df_excesso: pd.DataFrame
) -> None:
    """
    Dashboard de resultado do cruzamento bipagem + excesso.
    """
    st.markdown("---")
    st.subheader("📊 Resultado Real do Inventário")

    total = len(df_cruzado)
    ok = int((df_cruzado["status_real"] == "OK").sum())
    divergentes = int((df_cruzado["status_real"] == "DIVERGENTE").sum())
    criticas = int((df_cruzado["criticidade_real"] == "CRÍTICA").sum())
    faltas = int((df_cruzado["tipo_divergencia_real"] == "FALTA").sum())
    sobras = int((df_cruzado["tipo_divergencia_real"] == "SOBRA").sum())
    acuracidade = round((ok / total) * 100, 2) if total > 0 else 0.0

    col1, col2, col3, col4, col5, col6 = st.columns(6)
    col1.metric("Total SKUs", total)
    col2.metric("OK", ok)
    col3.metric("Divergentes", divergentes)
    col4.metric("Acuracidade", f"{acuracidade}%")
    col5.metric("Faltas", faltas)
    col6.metric("Sobras", sobras)

    if criticas > 0:
        st.warning(f"🚨 {criticas} divergências críticas identificadas.")

    col_g1, col_g2, col_g3 = st.columns(3)

    with col_g1:
        st.markdown("**Status Real**")
        status_count = (
            df_cruzado["status_real"]
            .value_counts()
            .rename_axis("status")
            .reset_index(name="quantidade")
        )
        st.bar_chart(status_count, x="status", y="quantidade", use_container_width=True)

    with col_g2:
        st.markdown("**Faltas x Sobras**")
        tipo_df = df_cruzado[df_cruzado["tipo_divergencia_real"] != "OK"]

        if tipo_df.empty:
            st.success("Nenhuma falta ou sobra.")
        else:
            tipo_count = (
                tipo_df["tipo_divergencia_real"]
                .value_counts()
                .rename_axis("tipo")
                .reset_index(name="quantidade")
            )
            fig = px.pie(
                tipo_count,
                values="quantidade",
                names="tipo",
                color="tipo",
                color_discrete_map={"FALTA": "#EF553B", "SOBRA": "#00CC96"},
                hole=0.35
            )
            fig.update_traces(textposition="inside", textinfo="percent+label")
            fig.update_layout(margin=dict(t=10, b=10, l=10, r=10))
            st.plotly_chart(fig, use_container_width=True)

    with col_g3:
        st.markdown("**Origem do Contado**")
        total_bipagem = int(df_cruzado["contado_bipagem"].sum())
        total_excesso = int(df_cruzado["contado_excesso"].sum())

        origem_df = pd.DataFrame({
            "origem": ["Bipagem", "Excesso"],
            "quantidade": [total_bipagem, total_excesso]
        })

        fig2 = px.pie(
            origem_df,
            values="quantidade",
            names="origem",
            color="origem",
            color_discrete_map={"Bipagem": "#636EFA", "Excesso": "#FFA15A"},
            hole=0.35
        )
        fig2.update_traces(textposition="inside", textinfo="percent+label")
        fig2.update_layout(margin=dict(t=10, b=10, l=10, r=10))
        st.plotly_chart(fig2, use_container_width=True)

    with st.expander("📋 Ver todos os SKUs com resultado real"):
        colunas_exibir = [
            "cod", "descricao", "localizacao", "marca",
            "estoque_sistema", "contado_bipagem", "contado_excesso",
            "contado_real", "diferenca_real", "status_real", "criticidade_real"
        ]
        colunas_ok = [c for c in colunas_exibir if c in df_cruzado.columns]

        filtro = st.selectbox(
            "Filtrar por status",
            options=["Todos", "Apenas Divergentes", "Apenas Críticos", "Apenas OK"],
            key="filtro_cruzamento"
        )

        df_exibir = df_cruzado[colunas_ok].copy()

        if filtro == "Apenas Divergentes":
            df_exibir = df_exibir[df_exibir["status_real"] == "DIVERGENTE"]
        elif filtro == "Apenas Críticos":
            df_exibir = df_exibir[df_exibir["criticidade_real"] == "CRÍTICA"]
        elif filtro == "Apenas OK":
            df_exibir = df_exibir[df_exibir["status_real"] == "OK"]

        st.dataframe(df_exibir, use_container_width=True, hide_index=True)

    col_t1, col_t2 = st.columns(2)

    colunas_top = [
        "cod", "descricao", "estoque_sistema",
        "contado_real", "diferenca_real", "criticidade_real"
    ]
    colunas_top_ok = [c for c in colunas_top if c in df_cruzado.columns]

    with col_t1:
        st.markdown("**Top 10 Faltas Reais**")
        faltas_df = (
            df_cruzado[df_cruzado["tipo_divergencia_real"] == "FALTA"]
            .sort_values("diferenca_real", ascending=True)
            .head(10)
        )
        if faltas_df.empty:
            st.success("Nenhuma falta encontrada.")
        else:
            st.dataframe(faltas_df[colunas_top_ok], use_container_width=True, hide_index=True)

    with col_t2:
        st.markdown("**Top 10 Sobras Reais**")
        sobras_df = (
            df_cruzado[df_cruzado["tipo_divergencia_real"] == "SOBRA"]
            .sort_values("diferenca_real", ascending=False)
            .head(10)
        )
        if sobras_df.empty:
            st.success("Nenhuma sobra encontrada.")
        else:
            st.dataframe(sobras_df[colunas_top_ok], use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader("📥 Download do Resultado Real")

    # Gera recontagem dos divergentes
    df_divergentes = df_cruzado[df_cruzado["status_real"] == "DIVERGENTE"].copy()

    if not df_divergentes.empty:
        st.subheader("🔁 Recontagem")

        if st.button("📋 Gerar Planilha de Recontagem", type="primary"):
            try:
                from scripts.validar_contagem import gerar_recontagem

                # Monta DataFrame no formato esperado pela função gerar_recontagem
                df_para_recontagem = pd.DataFrame({
                    "Cód": df_divergentes.get("cod", df_divergentes.get("Cód", "")),
                    "Descrição": df_divergentes.get("descricao", df_divergentes.get("Descrição", "")),
                    "Localização": df_divergentes.get("localizacao", df_divergentes.get("Localização", "")),
                    "EAN": df_divergentes.get("ean", df_divergentes.get("EAN", "")),
                    "Marca": df_divergentes.get("marca", df_divergentes.get("Marca", "")),
                    "Estoq": df_divergentes["contado_real"],
                    "status": df_divergentes["status_real"]
                })

                caminho_recontagem = CAMINHO_RECONTAGEM
                gerar_recontagem(df_para_recontagem, str(caminho_recontagem))

                st.success(f"✅ Planilha de recontagem gerada com {len(df_divergentes)} itens divergentes.")

                with open(caminho_recontagem, "rb") as f:
                    st.download_button(
                        label="⬇️ Baixar Recontagem (.xlsx)",
                        data=f.read(),
                        file_name="recontagem_resultado_real.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )

            except Exception as e:
                st.error(f"❌ Erro ao gerar recontagem: {e}")
    else:
        st.success("🎉 Nenhum item divergente — recontagem não necessária!")

    st.markdown("---")

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df_cruzado.to_excel(writer, sheet_name="Resultado_Real", index=False)
        df_excesso.to_excel(writer, sheet_name="Excesso_Google_Sheets", index=False)

    st.download_button(
        label="⬇️ Baixar Resultado Real (.xlsx)",
        data=buffer.getvalue(),
        file_name="resultado_real_inventario.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    if st.button("🧹 Limpar cruzamento"):
        for chave in ["df_cruzado", "df_excesso_carregado", "cruzamento_realizado"]:
            if chave in st.session_state:
                del st.session_state[chave]
        st.rerun()


CAMINHO_CONFIG_EXCESSO = Path("config/excesso_config.json")


def salvar_url_excesso(url: str) -> None:
    """Salva a URL da planilha de excesso em config."""
    CAMINHO_CONFIG_EXCESSO.parent.mkdir(parents=True, exist_ok=True)
    with open(CAMINHO_CONFIG_EXCESSO, "w", encoding="utf-8") as f:
        json.dump({"url_excesso": url}, f, ensure_ascii=False, indent=2)


def carregar_url_excesso() -> str:
    """Carrega a URL salva da planilha de excesso."""
    if not CAMINHO_CONFIG_EXCESSO.exists():
        return ""
    try:
        with open(CAMINHO_CONFIG_EXCESSO, "r", encoding="utf-8") as f:
            return json.load(f).get("url_excesso", "")
    except Exception:
        return ""


def exibir_secao_excesso_google_sheets() -> None:
    """
    Seção da aba de Validação para carregar excesso do Google Sheets
    e cruzar com bipagem rápida, gerando o resultado real de divergências.
    """
    st.subheader("🔗 Cruzamento com Excesso (Google Sheets)")

    with st.expander("ℹ️ Como funciona?", expanded=False):
        st.markdown("""
        Este módulo cruza dois dados para calcular o **estoque real contado**:

        - **Bipagem Rápida** — o que os operadores biparam nas ruas
        - **Planilha de Excesso** — itens em excesso registrados no Google Sheets

        > `contado_real = contado_bipagem + contado_excesso`

        O resultado é comparado com o **estoque do sistema (Bling)**
        para mostrar as divergências reais do inventário.
        """)

    url_salva = carregar_url_excesso()

    # Modo configuração: exibe campo de URL
    if not url_salva or st.session_state.get("editar_url_excesso"):
        url_sheet = st.text_input(
            "Cole a URL da planilha de excesso do Google Sheets",
            value=url_salva,
            placeholder="https://docs.google.com/spreadsheets/d/...",
            key="url_google_sheets_excesso"
        )

        if st.button("💾 Salvar URL", type="primary"):
            if url_sheet.strip():
                salvar_url_excesso(url_sheet.strip())
                st.session_state["editar_url_excesso"] = False
                st.success("URL salva com sucesso!")
                st.rerun()
            else:
                st.warning("Cole uma URL válida antes de salvar.")
        return

    # Modo operacional: URL já salva, só exibe o botão
    url_sheet = url_salva

    col_btn, col_trocar = st.columns([3, 1])

    with col_btn:
        carregar = st.button("🔄 Carregar Excesso e Cruzar Dados", type="primary", use_container_width=True)

    with col_trocar:
        if st.button("✏️ Trocar URL", use_container_width=True):
            st.session_state["editar_url_excesso"] = True
            st.rerun()

    if carregar:
        try:
            with st.spinner("Conectando ao Google Sheets..."):
                df_excesso = carregar_excesso_google_sheets(
                    url_ou_id=url_sheet,
                    nome_aba=None,
                    linha_cabecalho=5
                )

            st.success(f"✅ Excesso carregado: {len(df_excesso)} SKUs encontrados.")

            with st.spinner("Cruzando com bipagem rápida..."):
                df_cruzado = cruzar_bipagem_com_excesso(df_excesso)

            st.session_state["df_cruzado"] = df_cruzado
            st.session_state["df_excesso_carregado"] = df_excesso
            st.session_state["cruzamento_realizado"] = True

            st.rerun()

        except FileNotFoundError as e:
            st.error(f"❌ Arquivo não encontrado: {e}")
        except Exception as e:
            import traceback
            st.error(f"❌ Erro ao carregar excesso: {type(e).__name__}: {e}")
            st.code(traceback.format_exc())

    if st.session_state.get("cruzamento_realizado"):
        df_cruzado = st.session_state["df_cruzado"]
        df_excesso_carregado = st.session_state["df_excesso_carregado"]
        _exibir_resultado_cruzamento(df_cruzado, df_excesso_carregado)


# -----------------------------------------------------------------------------
# AUXILIARES CONTAGEM POR LOCALIZAÇÃO EXATA
# -----------------------------------------------------------------------------
def iniciar_contagem_local(localizacao: str, retomar_se_existir: bool = True) -> None:
    """
    Inicia ou retoma uma sessão de contagem por localização exata.
    """
    contagem = criar_ou_carregar_contagem(
        localizacao=localizacao,
        retomar_se_existir=retomar_se_existir
    )

    st.session_state["contagem_local_obj"] = contagem
    st.session_state["localizacao_contagem_atual"] = localizacao
    st.session_state["ultimo_bip_resultado"] = None
    st.session_state["json_contagem_finalizada"] = None
    st.session_state["arquivo_recontagem_local"] = None


def obter_contagem_local_atual():
    """
    Retorna a contagem por localização salva na sessão.
    """
    return st.session_state.get("contagem_local_obj")


def exibir_resultado_ultimo_bip(resultado: dict) -> None:
    """
    Exibe resultado do último bip da contagem por localização.
    """
    if not resultado:
        return

    if not resultado.get("sucesso"):
        if resultado.get("tipo") == "nao_esperado":
            st.error(
                f"🚨 Produto não esperado nesta localização: "
                f"{resultado.get('codigo_bip', '')}"
            )
        else:
            st.warning(resultado.get("mensagem", "Bip não registrado."))

        return

    produto = resultado.get("produto", {})

    st.success("✅ Bip registrado com sucesso.")

    col1, col2, col3, col4 = st.columns(4)

    col1.metric("Código", produto.get("cod", ""))
    col2.metric("Sistema", produto.get("sistema", 0))
    col3.metric("Contado", produto.get("contado", 0))
    col4.metric("Diferença", produto.get("diferenca", 0))

    st.write(f"**Produto:** {produto.get('descricao', '')}")

    status = produto.get("status", "")
    criticidade = produto.get("criticidade", "")

    if status == "OK":
        st.success(f"Status: {status}")
    else:
        st.warning(f"Status: {status} | Criticidade: {criticidade}")


def exibir_painel_contagem_local() -> None:
    """
    Painel completo de contagem por localização exata.
    Mantido como fluxo avançado.
    """
    contagem = obter_contagem_local_atual()

    if contagem is None:
        return

    resumo = contagem.resumo()

    st.markdown("---")
    st.subheader(f"📦 Contagem em andamento — Localização: {contagem.localizacao}")

    col1, col2, col3, col4, col5, col6 = st.columns(6)

    col1.metric("SKUs", resumo["total_skus"])
    col2.metric("OK", resumo["ok"])
    col3.metric("Divergentes", resumo["divergentes"])
    col4.metric("Críticos", resumo["criticos"])
    col5.metric("Não esperados", resumo["nao_esperados"])
    col6.metric("Total de bips", resumo["total_bips"])

    st.markdown("### 🔫 Bip / Scanner")

    with st.form("form_bip_local", clear_on_submit=True):
        codigo_bip = st.text_input(
            "Bipe ou digite o código/EAN",
            key="input_bip_local",
            placeholder="Leia o código com o scanner e pressione Enter"
        )

        enviar_bip = st.form_submit_button("Registrar bip")

    if enviar_bip:
        resultado = contagem.registrar_bip(codigo_bip)
        st.session_state["ultimo_bip_resultado"] = resultado
        st.session_state["contagem_local_obj"] = contagem
        st.rerun()

    exibir_resultado_ultimo_bip(
        st.session_state.get("ultimo_bip_resultado")
    )

    col_a, col_b, col_c = st.columns(3)

    with col_a:
        if st.button("↩️ Desfazer último bip"):
            resultado = contagem.desfazer_ultimo_bip()
            st.session_state["ultimo_bip_resultado"] = resultado
            st.session_state["contagem_local_obj"] = contagem
            st.rerun()

    with col_b:
        if st.button("💾 Salvar contagem"):
            caminho_json = contagem.salvar_json()
            st.session_state["json_contagem_finalizada"] = str(caminho_json)
            st.success(f"Contagem salva em: {caminho_json}")

    with col_c:
        if st.button("✅ Finalizar contagem e gerar recontagem"):
            try:
                caminho_json = contagem.finalizar()
                caminho_recontagem = gerar_recontagem_inteligente(caminho_json)

                st.session_state["json_contagem_finalizada"] = str(caminho_json)
                st.session_state["arquivo_recontagem_local"] = str(caminho_recontagem)

                st.success("Contagem finalizada e recontagem gerada com sucesso.")
                st.rerun()

            except Exception as e:
                st.error(f"Erro ao finalizar contagem: {e}")

    if st.session_state.get("json_contagem_finalizada"):
        st.info(f"JSON da contagem: {st.session_state['json_contagem_finalizada']}")

    if st.session_state.get("arquivo_recontagem_local"):
        caminho_recontagem = Path(st.session_state["arquivo_recontagem_local"])

        if caminho_recontagem.exists():
            st.download_button(
                label="⬇️ Baixar Recontagem da Localização",
                data=ler_arquivo_bytes(str(caminho_recontagem)),
                file_name=caminho_recontagem.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

    st.markdown("### 📋 Prévia da contagem")

    df_contagem = contagem.dataframe()

    if df_contagem.empty:
        st.info("Nenhum item para exibir.")
    else:
        filtro = st.selectbox(
            "Filtrar itens da contagem",
            options=["TODOS", "OK", "DIVERGENTE", "CRITICO"],
            key="filtro_contagem_local"
        )

        df_exibir = df_contagem.copy()

        if filtro == "OK":
            df_exibir = df_exibir[df_exibir["status"] == "OK"]
        elif filtro == "DIVERGENTE":
            df_exibir = df_exibir[df_exibir["status"] == "DIVERGENTE"]
        elif filtro == "CRITICO":
            df_exibir = df_exibir[df_exibir["criticidade"] == "CRITICO"]

        colunas = [
            "cod",
            "descricao",
            "localizacao",
            "ean",
            "marca",
            "sistema",
            "contado",
            "diferenca",
            "status",
            "criticidade"
        ]

        colunas_disponiveis = [
            col for col in colunas
            if col in df_exibir.columns
        ]

        st.dataframe(
            df_exibir[colunas_disponiveis],
            use_container_width=True
        )

    if contagem.nao_esperados:
        st.markdown("### 🚨 Produtos não esperados nesta localização")
        st.dataframe(
            pd.DataFrame(contagem.nao_esperados),
            use_container_width=True
        )



# -----------------------------------------------------------------------------
# AUXILIARES BIPAGEM RÁPIDA POR RUA
# -----------------------------------------------------------------------------
def iniciar_bipagem_rapida(rua: str, retomar_se_existir: bool = True) -> None:
    """
    Inicia ou retoma uma sessão de bipagem rápida por rua.
    """
    bipagem = criar_ou_carregar_bipagem_rapida(
        rua=rua,
        retomar_se_existir=retomar_se_existir
    )

    st.session_state["bipagem_rapida_obj"] = bipagem
    st.session_state["rua_bipagem_atual"] = rua
    st.session_state["ultimo_lancamento_rapido"] = None
    st.session_state["json_bipagem_rapida"] = None
    st.session_state["arquivo_recontagem_rapida"] = None


def obter_bipagem_rapida_atual():
    """
    Retorna a bipagem rápida atual salva na sessão.
    """
    return st.session_state.get("bipagem_rapida_obj")


def exibir_resultado_bipagem_rapida(resultado: dict) -> None:
    """
    Exibe o resultado do último lançamento da bipagem rápida.
    """
    if not resultado:
        return

    if not resultado.get("sucesso"):
        tipo = resultado.get("tipo", "")

        if tipo == "nao_esperado":
            st.error(
                f"🚨 Produto não esperado nesta rua: "
                f"{resultado.get('codigo', '')}"
            )
        else:
            st.warning(resultado.get("mensagem", "Lançamento não registrado."))

        return

    produto = resultado.get("produto", {})

    st.success(
        f"✅ Registrado: SKU {produto.get('cod', '')} | "
        f"Qtd {produto.get('quantidade_lancada', '')} | "
        f"Validade {produto.get('validade', '')}"
    )


def exibir_card_produto_nativo(
    descricao: str,
    cod_produto: str,
    ean: str,
    marca: str,
    localizacao: str,
    imagem_url: str
) -> None:
    """
    Exibe card compacto do produto.

    No mobile, mantém imagem à esquerda e dados à direita.
    Usa HTML simples e seguro via st.html.
    """
    descricao_safe = escape(str(descricao or ""))
    cod_safe = escape(str(cod_produto or ""))
    ean_safe = escape(str(ean or ""))
    marca_safe = escape(str(marca or ""))
    localizacao_safe = escape(str(localizacao or ""))
    imagem_url = str(imagem_url or "").strip()

    if imagem_url and imagem_url.lower() not in ["nan", "none", ""]:
        imagem_html = f"""
            <img src="{escape(imagem_url)}" class="produto-img" />
        """
    else:
        imagem_html = """
            <div class="produto-img-placeholder">Sem imagem</div>
        """

    html = f"""
    <style>
        .produto-card {{
            border: 1px solid #374151;
            border-radius: 14px;
            padding: 14px;
            margin: 8px 0 14px 0;
            background: transparent;
        }}

        .produto-title {{
            font-size: 1.45rem;
            font-weight: 800;
            line-height: 1.15;
            margin-bottom: 14px;
            color: inherit;
        }}

        .produto-content {{
            display: grid;
            grid-template-columns: 42% 58%;
            gap: 12px;
            align-items: center;
        }}

        .produto-img {{
            width: 100%;
            max-height: 260px;
            object-fit: contain;
            border-radius: 10px;
        }}

        .produto-img-placeholder {{
            width: 100%;
            min-height: 160px;
            border-radius: 10px;
            background: #374151;
            color: #D1D5DB;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 0.85rem;
            text-align: center;
        }}

        .produto-info {{
            font-size: 0.95rem;
            line-height: 1.45;
        }}

        .produto-info div {{
            margin-bottom: 8px;
        }}

        .produto-info b {{
            font-weight: 800;
        }}

        @media (max-width: 480px) {{
            .produto-card {{
                padding: 12px;
            }}

            .produto-title {{
                font-size: 1.35rem;
                margin-bottom: 12px;
            }}

            .produto-content {{
                grid-template-columns: 45% 55%;
                gap: 10px;
            }}

            .produto-img {{
                max-height: 230px;
            }}

            .produto-info {{
                font-size: 0.85rem;
                line-height: 1.35;
            }}

            .produto-info div {{
                margin-bottom: 7px;
            }}
        }}
    </style>

    <div class="produto-card">
        <div class="produto-title">{descricao_safe}</div>

        <div class="produto-content">
            <div>
                {imagem_html}
            </div>

            <div class="produto-info">
                <div><b>SKU:</b> {cod_safe}</div>
                <div><b>EAN:</b> {ean_safe}</div>
                <div><b>Marca:</b> {marca_safe}</div>
                <div><b>Localização:</b> {localizacao_safe}</div>
            </div>
        </div>
    </div>
    """

    st.html(html)


def exibir_painel_bipagem_rapida() -> None:
    """
    Painel operacional simplificado para contagem rápida por rua.

    Lógica:
    - Conferido = clicou em Registrar
    - Quantidade 0 é permitida
    - Pendentes = SKUs ainda não conferidos
    - Localização some quando todos os produtos dela forem conferidos
    - Card visual existente é mantido
    """
    bipagem = obter_bipagem_rapida_atual()

    if bipagem is None:
        return

    if "form_bipagem_reset_id" not in st.session_state:
        st.session_state["form_bipagem_reset_id"] = 0

    resumo = bipagem.resumo()
    df_status_rua = bipagem.dataframe()

    total_skus = int(resumo.get("total_skus", 0))
    conferidos = int(resumo.get("conferidos", 0))
    pendentes = int(resumo.get("pendentes", max(total_skus - conferidos, 0)))
    lancamentos = int(resumo.get("total_lancamentos", 0))

    st.markdown("---")
    st.markdown(f"#### 📲 Rua {bipagem.rua}")

    st.caption(
        f"**SKUs:** {total_skus}  |  "
        f"**Conferidos:** {conferidos}  |  "
        f"**Pendentes:** {pendentes}  |  "
        f"**Lançamentos:** {lancamentos}"
    )

    if df_status_rua.empty:
        st.warning("Nenhum produto carregado para esta rua.")
        return

    # -------------------------------------------------------------------------
    # Localizações pendentes
    # -------------------------------------------------------------------------
    try:
        localizacoes_pendentes = bipagem.listar_localizacoes_pendentes()
    except AttributeError:
        st.error(
            "O motor de bipagem ainda não possui a função "
            "'listar_localizacoes_pendentes'. Atualize o arquivo "
            "scripts/motor_bipagem_rapida.py."
        )
        return

    if not localizacoes_pendentes:
        st.success("✅ Todas as localizações desta rua foram conferidas.")

        st.markdown("---")

        col_a, col_b = st.columns(2)

        with col_a:
            if st.button("↩️ Desfazer último"):
                resultado = bipagem.desfazer_ultimo_lancamento()
                st.session_state["ultimo_lancamento_rapido"] = resultado
                st.session_state["bipagem_rapida_obj"] = bipagem
                st.rerun()

        with col_b:
            if st.button("✅ Finalizar e extrair planilha", type="primary"):
                try:
                    caminho_json = bipagem.salvar_json()
                    st.session_state["json_bipagem_rapida"] = str(caminho_json)

                    caminho_final = gerar_planilha_final_contagem()

                    st.success(f"Planilha final gerada: {caminho_final}")

                    st.download_button(
                        label="⬇️ Baixar Inventário Final",
                        data=ler_arquivo_bytes(str(caminho_final)),
                        file_name=caminho_final.name,
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )

                except Exception as e:
                    st.error(f"Erro ao gerar planilha final: {e}")

        return

    # -------------------------------------------------------------------------
    # Selecionar localização pendente
    # -------------------------------------------------------------------------
    localizacao_escolhida = st.selectbox(
        "Localização",
        options=localizacoes_pendentes,
        key="select_localizacao_bipagem_card"
    )

    df_base = df_status_rua.copy()

    for coluna in [
        "localizacao",
        "cod",
        "descricao",
        "ean",
        "marca",
        "imagem_url",
        "contado",
        "validade",
        "conferido"
    ]:
        if coluna not in df_base.columns:
            if coluna == "conferido":
                df_base[coluna] = False
            else:
                df_base[coluna] = ""

    df_base["localizacao"] = df_base["localizacao"].astype(str).str.strip()
    df_base["cod"] = df_base["cod"].astype(str).str.strip()
    df_base["descricao"] = df_base["descricao"].astype(str).str.strip()
    df_base["ean"] = df_base["ean"].astype(str).str.strip()
    df_base["marca"] = df_base["marca"].astype(str).str.strip()
    df_base["imagem_url"] = df_base["imagem_url"].astype(str).str.strip()
    df_base["validade"] = df_base["validade"].astype(str).str.strip()
    df_base["conferido"] = df_base["conferido"].fillna(False).astype(bool)

    df_local = df_base[
        df_base["localizacao"] == localizacao_escolhida
    ].copy()

    # Mostra somente produtos ainda não conferidos daquela localização
    df_local_pendente = df_local[
        df_local["conferido"] == False
    ].copy()

    if df_local_pendente.empty:
        st.success(f"✅ Localização {localizacao_escolhida} concluída.")
        st.rerun()

    # -------------------------------------------------------------------------
    # Selecionar produto pendente
    # -------------------------------------------------------------------------
    df_local_pendente["label_produto"] = (
        df_local_pendente["cod"].astype(str)
        + " — "
        + df_local_pendente["descricao"].astype(str)
    )

    if len(df_local_pendente) == 1:
        produto_selecionado = df_local_pendente.iloc[0].to_dict()
    else:
        label_escolhido = st.selectbox(
            "Produto",
            options=df_local_pendente["label_produto"].tolist(),
            key="select_produto_bipagem_card"
        )

        produto_selecionado = (
            df_local_pendente[
                df_local_pendente["label_produto"] == label_escolhido
            ]
            .iloc[0]
            .to_dict()
        )

    cod_produto = str(produto_selecionado.get("cod", "")).strip()
    descricao = str(produto_selecionado.get("descricao", "")).strip()
    ean = str(produto_selecionado.get("ean", "")).strip()
    marca = str(produto_selecionado.get("marca", "")).strip()
    localizacao = str(produto_selecionado.get("localizacao", "")).strip()
    imagem_url = str(produto_selecionado.get("imagem_url", "")).strip()

    # -------------------------------------------------------------------------
    # Card visual existente
    # -------------------------------------------------------------------------
    exibir_card_produto_nativo(
        descricao=descricao,
        cod_produto=cod_produto,
        ean=ean,
        marca=marca,
        localizacao=localizacao,
        imagem_url=imagem_url
    )

    # -------------------------------------------------------------------------
    # Quantidade e validade
    # -------------------------------------------------------------------------
    reset_id = st.session_state.get("form_bipagem_reset_id", 0)

    with st.form(f"form_lancamento_por_card_{reset_id}", clear_on_submit=True):
        quantidade = st.number_input(
            "Quantidade",
            min_value=0,
            step=1,
            value=0,
            key=f"quantidade_card_bipagem_{reset_id}"
        )

        validade = st.text_input(
            "Validade",
            value="",
            placeholder="DD/MM/AAAA",
            key=f"validade_card_bipagem_{reset_id}"
        )

        registrar = st.form_submit_button("✅ Registrar", type="primary")

    if registrar:
        # Quantidade 0 é permitida:
        # significa produto conferido e não encontrado.
        if quantidade < 0:
            st.warning("A quantidade não pode ser negativa.")
            st.stop()

        resultado = bipagem.registrar_quantidade(
            codigo=cod_produto,
            quantidade=quantidade,
            validade=validade,
            origem="manual_card_por_localizacao",
            modo="substituir"
        )

        st.session_state["ultimo_lancamento_rapido"] = resultado
        st.session_state["bipagem_rapida_obj"] = bipagem

        if resultado.get("sucesso"):
            caminho_json = bipagem.salvar_json()
            st.session_state["json_bipagem_rapida"] = str(caminho_json)

            st.session_state["form_bipagem_reset_id"] = reset_id + 1

            try:
                if bipagem.localizacao_concluida(localizacao):
                    st.success(
                        f"✅ Localização {localizacao} concluída. "
                        "Ela será removida da lista de pendentes."
                    )
                else:
                    st.success(
                        f"Registrado: SKU {cod_produto} | Qtd {quantidade}"
                    )
            except AttributeError:
                st.success(
                    f"Registrado: SKU {cod_produto} | Qtd {quantidade}"
                )

        else:
            st.warning(resultado.get("mensagem", "Lançamento não registrado."))

        st.rerun()

    # -------------------------------------------------------------------------
    # Último lançamento
    # -------------------------------------------------------------------------
    exibir_resultado_bipagem_rapida(
        st.session_state.get("ultimo_lancamento_rapido")
    )

    st.markdown("---")

    col_a, col_b = st.columns(2)

    with col_a:
        if st.button("↩️ Desfazer último"):
            resultado = bipagem.desfazer_ultimo_lancamento()
            st.session_state["ultimo_lancamento_rapido"] = resultado
            st.session_state["bipagem_rapida_obj"] = bipagem
            st.rerun()

    with col_b:
        if st.button("✅ Finalizar e extrair planilha", type="primary"):
            try:
                caminho_json = bipagem.salvar_json()
                st.session_state["json_bipagem_rapida"] = str(caminho_json)

                caminho_final = gerar_planilha_final_contagem()

                st.success(f"Planilha final gerada: {caminho_final}")

                st.download_button(
                    label="⬇️ Baixar Inventário Final",
                    data=ler_arquivo_bytes(str(caminho_final)),
                    file_name=caminho_final.name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )

            except Exception as e:
                st.error(f"Erro ao gerar planilha final: {e}")


# -----------------------------------------------------------------------------
# APP
# -----------------------------------------------------------------------------
def main():
    garantir_estrutura_pastas()

    if "logs_execucao" not in st.session_state:
        st.session_state["logs_execucao"] = []

    st.title("📦 Automação de Inventário")
    st.markdown("---")

    # -------------------------------------------------------------------------
    # SIDEBAR
    # -------------------------------------------------------------------------
    st.sidebar.header("⚙️ Controles")

    if st.sidebar.button("🧹 Limpar arquivos antigos"):
        arquivos = limpar_arquivos_antigos()
        limpar_logs()

        if arquivos:
            for arq in arquivos:
                adicionar_log(f"Arquivo removido: {arq}")

            st.sidebar.success(f"{len(arquivos)} arquivo(s) removido(s).")
        else:
            st.sidebar.info("Nenhum arquivo antigo encontrado.")

    st.sidebar.markdown("---")
    st.sidebar.header("📋 Fluxo")

    st.sidebar.markdown(
        """
        **1. Escolher origem da base**  
        **2. Bipagem rápida por rua**  
        **3. Validar inventário tradicional**  
        **4. Contagem por localização detalhada**
        """
    )

    st.sidebar.info(
        """
        - A base consolidada é interna ao sistema.
        - A planilha gerada contém a base técnica necessária para validação.
        - A bipagem rápida permite contar uma rua inteira com quantidade manual e validade.
        - A aba de contagem por local fica como modo detalhado/avançado.
        """
    )

    tab1, tab4, tab2, tab3 = st.tabs([
        "📥 1. Importar Base e Gerar Planilha",
        "📲 2. Bipagem Rápida",
        "✅ 3. Validar Inventário",
        "📍 4. Contagem por Local"
    ])

    # -------------------------------------------------------------------------
    # TAB 1 - IMPORTAR BASE E GERAR PLANILHA
    # -------------------------------------------------------------------------
    with tab1:
        st.header("1. Importar Base e Gerar Planilha Operacional")

        origem = st.radio(
            "Escolha a origem da base",
            options=["CSV", "API Bling"],
            horizontal=True
        )

        if origem == "CSV":
            uploaded_files = st.file_uploader(
                "Selecione um ou mais arquivos CSV exportados do Bling",
                type=["csv"],
                accept_multiple_files=True
            )

            if uploaded_files:
                st.info(
                    """
                    O sistema irá processar internamente os arquivos enviados e gerar automaticamente
                    a planilha operacional de inventário no template padrão.
                    """
                )

                if st.button("🚀 Processar CSV e Gerar Planilha", type="primary"):
                    progresso = st.progress(0, text="Preparando processamento...")

                    try:
                        limpar_estado_validacao()
                        limpar_estado_contagem_local()
                        limpar_estado_bipagem_rapida()

                        Path("data/bruto").mkdir(parents=True, exist_ok=True)

                        for arquivo_antigo in Path("data/bruto").glob("*"):
                            if arquivo_antigo.is_file():
                                arquivo_antigo.unlink()

                        progresso.progress(20, text="Salvando arquivos enviados...")

                        for file in uploaded_files:
                            destino = Path("data/bruto") / file.name

                            with open(destino, "wb") as f:
                                f.write(file.getbuffer())

                            adicionar_log(f"Arquivo recebido: {file.name}")

                        progresso.progress(45, text="Consolidando base interna do CSV...")
                        adicionar_log("Iniciando consolidação via CSV.")

                        df_consolidado = unificar_estoques("data/bruto")
                        salvar_consolidado(df_consolidado, CAMINHO_CONSOLIDADO)

                        progresso.progress(75, text="Gerando planilha operacional...")
                        gerar_planilha_contagem(
                            CAMINHO_CONSOLIDADO,
                            CAMINHO_PLANILHA
                        )

                        progresso.progress(100, text="Processamento concluído.")

                        adicionar_log(
                            f"Base processada via CSV com {len(df_consolidado)} itens."
                        )
                        adicionar_log(
                            f"Planilha operacional gerada em: {CAMINHO_PLANILHA}"
                        )

                        st.success("✅ Planilha operacional gerada com sucesso.")
                        st.metric("Total de itens processados", len(df_consolidado))

                        st.download_button(
                            label="⬇️ Baixar Planilha Operacional de Inventário",
                            data=ler_arquivo_bytes(CAMINHO_PLANILHA),
                            file_name="planilha_inventario.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        )

                    except Exception as e:
                        adicionar_log(f"Erro no processamento CSV: {str(e)}")
                        st.error(f"❌ Erro no processamento CSV: {str(e)}")

            else:
                st.info("Faça upload da base CSV do Bling para gerar a planilha.")

        elif origem == "API Bling":
            st.info(
                """
                O sistema utilizará as credenciais salvas da API do Bling para buscar os produtos elegíveis,
                montar a base interna e gerar automaticamente a planilha operacional de inventário.
                """
            )

            if st.button("🔗 Buscar na API e Gerar Planilha", type="primary"):
                progresso = st.progress(0, text="Iniciando integração com API...")

                try:
                    limpar_estado_validacao()
                    limpar_estado_contagem_local()
                    limpar_estado_bipagem_rapida()

                    progresso.progress(20, text="Consultando produtos da API do Bling...")
                    adicionar_log("Iniciando integração com API do Bling.")

                    df_consolidado = buscar_base_produtos_bling_api(
                        limite=100,
                        max_paginas=200
                    )

                    progresso.progress(60, text="Salvando base interna processada...")
                    salvar_consolidado(df_consolidado, CAMINHO_CONSOLIDADO)

                    progresso.progress(80, text="Gerando planilha operacional...")
                    gerar_planilha_contagem(
                        CAMINHO_CONSOLIDADO,
                        CAMINHO_PLANILHA
                    )

                    progresso.progress(100, text="Processamento concluído.")

                    adicionar_log(
                        f"Base processada via API com {len(df_consolidado)} itens."
                    )
                    adicionar_log(
                        f"Planilha operacional gerada em: {CAMINHO_PLANILHA}"
                    )

                    st.success("✅ Planilha operacional gerada com sucesso via API.")
                    st.metric("Total de itens processados", len(df_consolidado))

                    st.download_button(
                        label="⬇️ Baixar Planilha Operacional de Inventário",
                        data=ler_arquivo_bytes(CAMINHO_PLANILHA),
                        file_name="planilha_inventario.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )

                except Exception as e:
                    adicionar_log(f"Erro no processamento API: {str(e)}")
                    st.error(f"❌ Erro no processamento API: {str(e)}")

    # -------------------------------------------------------------------------
    # TAB 4 - BIPAGEM RÁPIDA POR RUA
    # -------------------------------------------------------------------------
    with tab4:
        st.header("2. Bipagem Rápida por Rua")

        with st.expander("ℹ️ Como usar esta aba"):
            st.markdown(
                """
                Use esta aba para:

                - selecionar uma rua inteira;
                - escolher uma localização;
                - escolher o produto;
                - informar quantidade e validade;
                - extrair a planilha final do inventário contado.
                """
            )

        caminho_base = Path(CAMINHO_CONSOLIDADO)

        if not caminho_base.exists():
            st.warning(
                """
                A base consolidada ainda não foi encontrada.

                Gere primeiro a base pela API ou CSV na aba de importação.
                """
            )
        else:
            col_limpar1, _ = st.columns([1, 3])


            try:
                ruas = listar_ruas_disponiveis()

                if not ruas:
                    st.warning("Nenhuma rua encontrada na base consolidada.")
                else:
                    st.subheader("🚀 Iniciar bipagem")

                    rua_escolhida = st.selectbox(
                        "Selecione a rua",
                        options=ruas,
                        key="select_rua_bipagem_rapida"
                    )

                    nome_rua_json = normalizar_localizacao_para_arquivo(
                        f"RUA_{rua_escolhida}"
                    )

                    caminho_json_rua = (
                        Path("data/processado/contagens_rua")
                        / f"contagem_{nome_rua_json}.json"
                    )

                    existe_contagem_anterior = caminho_json_rua.exists()

                    if not existe_contagem_anterior:
                        if st.button("🚀 Iniciar bipagem da rua", type="primary"):
                            try:
                                limpar_estado_bipagem_rapida()

                                iniciar_bipagem_rapida(
                                    rua=rua_escolhida,
                                    retomar_se_existir=False
                                )

                                adicionar_log(
                                    f"Bipagem rápida iniciada para rua: {rua_escolhida}"
                                )

                                st.success(
                                    f"Bipagem iniciada para rua: {rua_escolhida}"
                                )

                                st.rerun()

                            except Exception as e:
                                adicionar_log(
                                    f"Erro ao iniciar bipagem rápida: {str(e)}"
                                )
                                st.error(f"Erro ao iniciar bipagem rápida: {e}")

                    else:
                        st.warning(
                            f"Já existe uma contagem salva para a Rua {rua_escolhida}. "
                            "Deseja retomar ou apagar e iniciar do zero?"
                        )

                        col_retomar, col_zerar = st.columns(2)

                        with col_retomar:
                            if st.button("♻️ Retomar contagem existente", type="primary"):
                                try:
                                    limpar_estado_bipagem_rapida()

                                    iniciar_bipagem_rapida(
                                        rua=rua_escolhida,
                                        retomar_se_existir=True
                                    )

                                    adicionar_log(
                                        f"Bipagem rápida retomada para rua: {rua_escolhida}"
                                    )

                                    st.success(
                                        f"Bipagem retomada para rua: {rua_escolhida}"
                                    )

                                    st.rerun()

                                except Exception as e:
                                    adicionar_log(
                                        f"Erro ao retomar bipagem rápida: {str(e)}"
                                    )
                                    st.error(f"Erro ao retomar bipagem rápida: {e}")

                        with col_zerar:
                            if st.button("🆕 Apagar e iniciar do zero"):
                                try:
                                    if caminho_json_rua.exists():
                                        caminho_json_rua.unlink()

                                    limpar_estado_bipagem_rapida()

                                    iniciar_bipagem_rapida(
                                        rua=rua_escolhida,
                                        retomar_se_existir=False
                                    )

                                    adicionar_log(
                                        f"Bipagem rápida reiniciada do zero para rua: {rua_escolhida}"
                                    )

                                    st.success(
                                        f"Bipagem reiniciada do zero para rua: {rua_escolhida}"
                                    )

                                    st.rerun()

                                except Exception as e:
                                    adicionar_log(
                                        f"Erro ao reiniciar bipagem rápida: {str(e)}"
                                    )
                                    st.error(f"Erro ao reiniciar bipagem rápida: {e}")

            except Exception as e:
                st.error(f"Erro ao listar ruas: {e}")

            exibir_painel_bipagem_rapida()

    # -------------------------------------------------------------------------
    # TAB 2 - VALIDAR INVENTÁRIO
    # -------------------------------------------------------------------------
    with tab2:
        st.header("3. Validar Inventário Preenchido")

        exibir_secao_excesso_google_sheets()

        st.markdown("---")
        st.subheader("📋 Validação Tradicional por Planilha")

        st.info(
            """
            Faça upload da planilha preenchida mantendo a estrutura original.
            O sistema utilizará a base técnica interna da própria planilha para validar as divergências.
            """
        )

        uploaded_contagem = st.file_uploader(
            "Selecione a planilha preenchida",
            type=["xlsx"]
        )

        if uploaded_contagem:
            caminho_temp = "temp_contagem.xlsx"

            with open(caminho_temp, "wb") as f:
                f.write(uploaded_contagem.getbuffer())

            adicionar_log(
                f"Planilha de inventário recebida: {uploaded_contagem.name}"
            )

            st.success(f"✅ Arquivo recebido: {uploaded_contagem.name}")

            if st.button("🔍 Validar Inventário", type="primary"):
                progresso = st.progress(0, text="Iniciando validação...")

                try:
                    progresso.progress(
                        35,
                        text="Lendo planilha e cruzando com base interna..."
                    )

                    adicionar_log("Iniciando validação do inventário.")

                    df_validacao, resumo = validar_inventario(
                        caminho_temp,
                        CAMINHO_RELATORIO,
                        CAMINHO_RESUMO,
                        CAMINHO_RECONTAGEM
                    )

                    st.session_state["df_validacao"] = df_validacao
                    st.session_state["resumo_validacao"] = resumo
                    st.session_state["validacao_realizada"] = True

                    progresso.progress(80, text="Gerando relatórios...")
                    adicionar_log("Relatórios de validação gerados com sucesso.")

                    progresso.progress(100, text="Validação finalizada.")
                    adicionar_log("Validação concluída e salva na sessão.")

                    st.success("✅ Validação concluída com sucesso.")
                    st.rerun()

                except Exception as e:
                    adicionar_log(f"Erro na validação: {str(e)}")
                    st.error(f"❌ Erro na validação: {str(e)}")

        else:
            st.info(
                "Faça upload da planilha operacional preenchida para validar o inventário."
            )

        exibir_resultado_validacao()

    # -------------------------------------------------------------------------
    # TAB 3 - CONTAGEM POR LOCAL
    # -------------------------------------------------------------------------
    with tab3:
        st.header("4. Contagem por Localização")

        st.info(
            """
            Este modo permite realizar contagem por localização usando bip/scanner.

            Fluxo:
            1. Gerar arquivos por localização
            2. Escolher uma localização
            3. Iniciar ou retomar a contagem
            4. Bipar produtos
            5. Finalizar e gerar recontagem inteligente
            """
        )

        caminho_base = Path(CAMINHO_CONSOLIDADO)

        if not caminho_base.exists():
            st.warning(
                """
                A base consolidada ainda não foi encontrada.

                Gere primeiro a base pela API ou CSV na aba de importação.
                """
            )
        else:
            st.subheader("📂 Preparar localizações")

            col_prep1, col_prep2 = st.columns(2)

            with col_prep1:
                if st.button("📍 Gerar arquivos por localização"):
                    try:
                        manifesto = gerar_arquivos_por_localizacao()

                        adicionar_log(
                            f"Arquivos por localização gerados: {len(manifesto)}"
                        )

                        st.success(
                            f"Arquivos gerados para {len(manifesto)} localização(ões)."
                        )

                    except Exception as e:
                        adicionar_log(
                            f"Erro ao gerar arquivos por localização: {str(e)}"
                        )

                        st.error(f"Erro ao gerar arquivos por localização: {e}")

            with col_prep2:
                if st.button("🧹 Limpar contagem em tela"):
                    limpar_estado_contagem_local()
                    st.rerun()

            try:
                df_resumo_local = resumo_por_localizacao()

                with st.expander("📊 Resumo por localização"):
                    st.dataframe(
                        df_resumo_local,
                        use_container_width=True
                    )

            except Exception as e:
                st.warning(f"Não foi possível carregar resumo por localização: {e}")

            st.markdown("---")
            st.subheader("🚀 Iniciar contagem")

            try:
                localizacoes = listar_localizacoes_disponiveis()

                if not localizacoes:
                    st.warning("Nenhuma localização encontrada na base consolidada.")
                else:
                    localizacao_escolhida = st.selectbox(
                        "Selecione a localização",
                        options=localizacoes,
                        key="select_localizacao_contagem"
                    )

                    col_inicio1, col_inicio2 = st.columns(2)

                    with col_inicio1:
                        if st.button(
                            "▶️ Iniciar / Retomar contagem",
                            type="primary"
                        ):
                            try:
                                iniciar_contagem_local(
                                    localizacao=localizacao_escolhida,
                                    retomar_se_existir=True
                                )

                                adicionar_log(
                                    f"Contagem iniciada/retomada para: {localizacao_escolhida}"
                                )

                                st.success(
                                    f"Contagem iniciada para: {localizacao_escolhida}"
                                )

                                st.rerun()

                            except Exception as e:
                                adicionar_log(f"Erro ao iniciar contagem: {str(e)}")
                                st.error(f"Erro ao iniciar contagem: {e}")

                    with col_inicio2:
                        if st.button("🆕 Iniciar nova contagem zerada"):
                            try:
                                iniciar_contagem_local(
                                    localizacao=localizacao_escolhida,
                                    retomar_se_existir=False
                                )

                                adicionar_log(
                                    f"Nova contagem iniciada para: {localizacao_escolhida}"
                                )

                                st.success(
                                    f"Nova contagem iniciada para: {localizacao_escolhida}"
                                )

                                st.rerun()

                            except Exception as e:
                                adicionar_log(
                                    f"Erro ao iniciar nova contagem: {str(e)}"
                                )

                                st.error(f"Erro ao iniciar nova contagem: {e}")

            except Exception as e:
                st.error(f"Erro ao listar localizações: {e}")

            exibir_painel_contagem_local()



if __name__ == "__main__":
    main()