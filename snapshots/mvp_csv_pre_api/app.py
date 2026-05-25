import logging
from pathlib import Path

import pandas as pd
import streamlit as st

from scripts.exportar_estoque_bling import unificar_estoques, salvar_consolidado
from scripts.gerar_planilha_expedicao import gerar_planilha_contagem
from scripts.validar_contagem import validar_inventario

# -----------------------------------------------------------------------------
# CONFIGURAÇÃO
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="Automação de Inventário - MVP CSV",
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
# FUNÇÕES AUXILIARES
# -----------------------------------------------------------------------------
def adicionar_log(mensagem: str) -> None:
    """
    Adiciona log evitando mensagens duplicadas.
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


def limpar_estado_validacao() -> None:
    """
    Remove da sessão os resultados da validação.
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


def ler_arquivo_bytes(caminho: str) -> bytes:
    """
    Lê arquivo em bytes para download no Streamlit.
    """
    with open(caminho, "rb") as f:
        return f.read()


def garantir_estrutura_pastas() -> None:
    """
    Garante que as pastas necessárias existam.
    """
    pastas = [
        "data/bruto",
        "data/processado",
        "output/planilhas",
        "output/relatorios",
        "scripts"
    ]

    for pasta in pastas:
        Path(pasta).mkdir(parents=True, exist_ok=True)


def limpar_arquivos_antigos():
    """
    Remove arquivos antigos do fluxo.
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

    return arquivos_removidos


def estilizar_validacao(df: pd.DataFrame):
    """
    Aplica cores no preview de validação.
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


def filtrar_dataframe(df: pd.DataFrame, filtro_status: str, filtro_criticidade: str) -> pd.DataFrame:
    """
    Filtra o DataFrame por status e criticidade.
    """
    df_filtrado = df.copy()

    if filtro_status != "TODOS":
        df_filtrado = df_filtrado[df_filtrado["status"] == filtro_status]

    if filtro_criticidade != "TODOS":
        df_filtrado = df_filtrado[df_filtrado["criticidade"] == filtro_criticidade]

    return df_filtrado


def exibir_dashboard_validacao(df_validacao: pd.DataFrame) -> None:
    """
    Exibe gráficos da validação.
    """
    st.subheader("📊 Dashboard de Divergências")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**Distribuição por Status**")
        status_count = df_validacao["status"].value_counts()
        st.bar_chart(status_count)

    with col2:
        st.markdown("**Distribuição por Criticidade**")
        criticidade_count = df_validacao["criticidade"].value_counts()
        st.bar_chart(criticidade_count)

    st.markdown("**Top 10 maiores divergências**")

    top_divergencias = (
        df_validacao[df_validacao["status"] == "DIVERGENTE"]
        .sort_values("diferenca_absoluta", ascending=False)
        .head(10)
    )

    colunas_top = [
        "Cód",
        "Descrição",
        "Estoq",
        "estoque_sistema",
        "diferenca",
        "criticidade"
    ]

    colunas_disponiveis = [
        col for col in colunas_top
        if col in top_divergencias.columns
    ]

    if top_divergencias.empty:
        st.info("Nenhuma divergência encontrada.")
    else:
        st.dataframe(
            top_divergencias[colunas_disponiveis],
            use_container_width=True
        )


def exibir_resultado_validacao() -> None:
    """
    Exibe resultado da validação salvo em session_state.

    Importante:
    Esta função fica fora do botão de validação para que os dados
    não sumam quando o usuário trocar os filtros.
    """
    if not st.session_state.get("validacao_realizada"):
        return

    df_validacao = st.session_state["df_validacao"]
    resumo = st.session_state["resumo_validacao"]

    if resumo.get("alerta_critico"):
        st.error("🚨 Foram encontradas divergências críticas.")
    else:
        st.success("✅ Nenhuma divergência crítica encontrada.")

    total = resumo["total_skus"]
    divergentes = resumo["divergentes"]
    ok = total - divergentes

    col1, col2, col3, col4, col5 = st.columns(5)

    col1.metric("Total de Itens", total)
    col2.metric("OK", ok)
    col3.metric("Divergentes", divergentes, f"{resumo['percentual_divergente']}%")
    col4.metric("Críticas", resumo["criticas"])
    col5.metric("Impacto Total", resumo["valor_total_divergencia"])

    exibir_dashboard_validacao(df_validacao)

    st.subheader("🔎 Filtros")

    col_f1, col_f2 = st.columns(2)

    with col_f1:
        filtro_status = st.selectbox(
            "Filtrar por status",
            options=["TODOS", "OK", "DIVERGENTE"],
            key="filtro_status_validacao"
        )

    with col_f2:
        filtro_criticidade = st.selectbox(
            "Filtrar por criticidade",
            options=["TODOS", "OK", "BAIXA", "CRÍTICA"],
            key="filtro_criticidade_validacao"
        )

    df_filtrado = filtrar_dataframe(
        df_validacao,
        filtro_status,
        filtro_criticidade
    )

    st.subheader("📋 Preview colorido da validação")

    if df_filtrado.empty:
        st.info("Nenhum item encontrado para os filtros selecionados.")
    else:
        st.dataframe(
            estilizar_validacao(df_filtrado),
            use_container_width=True
        )

    st.subheader("📥 Downloads")

    col_d1, col_d2 = st.columns(2)

    with col_d1:
        if Path(CAMINHO_RELATORIO).exists():
            st.download_button(
                label="⬇️ Relatório de Divergências",
                data=ler_arquivo_bytes(CAMINHO_RELATORIO),
                file_name="relatorio_divergencias.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

    with col_d2:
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
# APP
# -----------------------------------------------------------------------------
def main():
    garantir_estrutura_pastas()

    if "logs_execucao" not in st.session_state:
        st.session_state["logs_execucao"] = []

    st.title("📦 Automação de Inventário - MVP CSV")
    st.caption("Versão pré-API baseada em arquivos CSV exportados do Bling")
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
        **1. Importar CSV do Bling**  
        **2. Gerar planilha operacional**  
        **3. Preencher Estoq e Valida**  
        **4. Validar inventário**
        """
    )

    st.sidebar.info(
        """
        Esta versão utiliza apenas CSV como origem dos dados.

        A base consolidada é interna ao sistema.  
        A operação deve preencher apenas **Estoq** e **Valida**.
        """
    )

    tab1, tab2 = st.tabs([
        "📥 1. Importar CSV e Gerar Planilha",
        "✅ 2. Validar Inventário"
    ])

    # -------------------------------------------------------------------------
    # TAB 1 - IMPORTAR CSV E GERAR PLANILHA
    # -------------------------------------------------------------------------
    with tab1:
        st.header("1. Importar CSV do Bling e Gerar Planilha Operacional")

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

                    Path("data/bruto").mkdir(parents=True, exist_ok=True)

                    # Limpa CSVs antigos para evitar duplicidade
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
                    gerar_planilha_contagem(CAMINHO_CONSOLIDADO, CAMINHO_PLANILHA)

                    progresso.progress(100, text="Processamento concluído.")

                    adicionar_log(f"Base processada via CSV com {len(df_consolidado)} itens.")
                    adicionar_log(f"Planilha operacional gerada em: {CAMINHO_PLANILHA}")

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

    # -------------------------------------------------------------------------
    # TAB 2 - VALIDAR INVENTÁRIO
    # -------------------------------------------------------------------------
    with tab2:
        st.header("2. Validar Inventário Preenchido")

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

            adicionar_log(f"Planilha de inventário recebida: {uploaded_contagem.name}")
            st.success(f"✅ Arquivo recebido: {uploaded_contagem.name}")

            if st.button("🔍 Validar Inventário", type="primary"):
                progresso = st.progress(0, text="Iniciando validação...")

                try:
                    progresso.progress(35, text="Lendo planilha e cruzando com base interna...")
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

                except Exception as e:
                    adicionar_log(f"Erro na validação: {str(e)}")
                    st.error(f"❌ Erro na validação: {str(e)}")

        else:
            st.info("Faça upload da planilha operacional preenchida para validar o inventário.")

        # Resultado persistente fora do botão
        exibir_resultado_validacao()

    # -------------------------------------------------------------------------
    # LOGS
    # -------------------------------------------------------------------------
    st.markdown("---")

    with st.expander("🪵 Logs da execução"):
        logs = st.session_state.get("logs_execucao", [])

        if logs:
            for log in logs:
                st.write(f"- {log}")
        else:
            st.info("Nenhum log registrado ainda.")


if __name__ == "__main__":
    main()