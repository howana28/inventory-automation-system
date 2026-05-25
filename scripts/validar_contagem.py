import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Tuple

import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


def ler_planilha_inventario(caminho_arquivo: str) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Lê a planilha de inventário com duas abas:
    - Inventario
    - Base_Sistema

    A aba Inventario possui:
    - linha 1: título
    - linha 2: cabeçalho real
    """
    caminho = Path(caminho_arquivo)

    if not caminho.exists():
        raise FileNotFoundError(f"Planilha de inventário não encontrada: {caminho_arquivo}")

    xls = pd.ExcelFile(caminho)

    abas_necessarias = {"Inventario", "Base_Sistema"}
    abas_existentes = set(xls.sheet_names)

    faltantes = abas_necessarias - abas_existentes
    if faltantes:
        raise ValueError(
            "A planilha enviada não foi reconhecida como uma planilha gerada por este sistema. "
            "Use a planilha operacional original e mantenha as abas 'Inventario' e 'Base_Sistema'."
        )

    # Linha 2 é o cabeçalho da aba Inventario
    df_inventario = pd.read_excel(caminho, sheet_name="Inventario", header=1)

    # Aba técnica mantém cabeçalho padrão na primeira linha
    df_base = pd.read_excel(caminho, sheet_name="Base_Sistema")

    return df_inventario, df_base


def validar_colunas(df_inventario: pd.DataFrame, df_base: pd.DataFrame) -> None:
    """
    Valida colunas obrigatórias das duas abas.
    """
    df_inventario.columns = [str(col).strip() for col in df_inventario.columns]
    df_base.columns = [str(col).strip() for col in df_base.columns]

    colunas_inventario = ["Cód", "Descrição", "Localização", "EAN", "Marca", "Estoq", "Valida"]
    colunas_base = ["cod", "descricao", "localizacao", "ean", "marca", "estoque_sistema"]

    faltantes_inv = [col for col in colunas_inventario if col not in df_inventario.columns]
    faltantes_base = [col for col in colunas_base if col not in df_base.columns]

    if faltantes_inv:
        raise ValueError(f"A aba 'Inventario' não possui as colunas obrigatórias: {faltantes_inv}")

    if faltantes_base:
        raise ValueError(f"A aba 'Base_Sistema' não possui as colunas obrigatórias: {faltantes_base}")

    if df_inventario.empty:
        raise ValueError("A aba 'Inventario' está vazia.")

    if df_base.empty:
        raise ValueError("A aba 'Base_Sistema' está vazia.")


def classificar_criticidade(diferenca: int, estoque_sistema: int, status: str) -> str:
    """
    Define criticidade da divergência.
    """
    if status == "OK":
        return "OK"

    limite_critico = max(5, estoque_sistema * 0.1)
    return "CRÍTICA" if abs(diferenca) > limite_critico else "BAIXA"


def preparar_validacao(df_inventario: pd.DataFrame, df_base: pd.DataFrame) -> pd.DataFrame:
    """
    Faz merge entre inventário e base do sistema, calculando divergências.
    """
    df_inv = df_inventario.copy()
    df_base_sis = df_base.copy()

    df_inv["Cód"] = df_inv["Cód"].astype(str).str.strip()
    df_base_sis["cod"] = df_base_sis["cod"].astype(str).str.strip()

    df_inv["Estoq"] = pd.to_numeric(df_inv["Estoq"], errors="coerce").fillna(0).astype(int)
    df_base_sis["estoque_sistema"] = pd.to_numeric(
        df_base_sis["estoque_sistema"], errors="coerce"
    ).fillna(0).astype(int)

    df_resultado = df_inv.merge(
        df_base_sis[["cod", "estoque_sistema"]],
        left_on="Cód",
        right_on="cod",
        how="left"
    )

    if df_resultado["estoque_sistema"].isna().any():
        codigos_sem_base = df_resultado[df_resultado["estoque_sistema"].isna()]["Cód"].tolist()
        raise ValueError(
            f"Existem códigos no inventário sem correspondência na base do sistema: {codigos_sem_base[:10]}"
        )

    df_resultado["estoque_sistema"] = df_resultado["estoque_sistema"].astype(int)
    df_resultado["diferenca"] = df_resultado["Estoq"] - df_resultado["estoque_sistema"]
    df_resultado["status"] = df_resultado["diferenca"].apply(lambda x: "OK" if x == 0 else "DIVERGENTE")
    df_resultado["criticidade"] = df_resultado.apply(
        lambda row: classificar_criticidade(row["diferenca"], row["estoque_sistema"], row["status"]),
        axis=1
    )
    df_resultado["diferenca_absoluta"] = df_resultado["diferenca"].abs()

    df_resultado = df_resultado.sort_values(by="diferenca_absoluta", ascending=False).reset_index(drop=True)

    return df_resultado


def aplicar_bordas_grade(ws, linha_inicial: int, linha_final: int, col_inicial: int, col_final: int):
    """
    Aplica bordas finas em toda a grade.
    """
    thin = Side(style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for row in ws.iter_rows(min_row=linha_inicial, max_row=linha_final, min_col=col_inicial, max_col=col_final):
        for cell in row:
            cell.border = border


def ajustar_larguras_recontagem(ws):
    """
    Ajusta larguras das colunas no template de recontagem.
    """
    larguras = {
        "A": 10,   # Cód
        "B": 42,   # Descrição
        "C": 16,   # Localização
        "D": 14,   # EAN
        "E": 14,   # Marca
        "F": 10,   # Estoq
        "G": 12    # Valida
    }

    for col, largura in larguras.items():
        ws.column_dimensions[col].width = largura


def estilizar_aba_recontagem(ws, total_linhas: int):
    """
    Aplica o mesmo padrão visual da planilha principal na recontagem.
    """
    roxo = "7030A0"
    branco = "FFFFFF"
    cinza = "E7E6E6"

    # Título
    ws.merge_cells("A1:G1")
    ws["A1"] = f"RECONTAGEM {datetime.today().strftime('%d-%m-%Y')}"
    ws["A1"].fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
    ws["A1"].font = Font(color=branco, bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

    # Cabeçalho
    for cell in ws[2]:
        cell.fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
        cell.font = Font(color=branco, bold=True, size=11)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # Área de preenchimento manual
    for row in ws.iter_rows(min_row=3, max_row=total_linhas, min_col=6, max_col=7):
        for cell in row:
            cell.fill = PatternFill(fill_type="solid", start_color=cinza, end_color=cinza)
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # Alinhamento geral
    for row in ws.iter_rows(min_row=3, max_row=total_linhas):
        for cell in row:
            if cell.column in [1, 4, 6, 7]:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 22
    ws.freeze_panes = "A3"

    ajustar_larguras_recontagem(ws)
    aplicar_bordas_grade(ws, linha_inicial=2, linha_final=total_linhas, col_inicial=1, col_final=7)


def gerar_relatorio_excel(df: pd.DataFrame, caminho_saida: str) -> None:
    """
    Gera relatório Excel com destaques visuais.
    """
    caminho = Path(caminho_saida)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(caminho, engine="xlsxwriter") as writer:
        df.to_excel(writer, sheet_name="Validacao", index=False)

        workbook = writer.book
        worksheet = writer.sheets["Validacao"]

        worksheet.set_column("A:A", 10)   # Cód
        worksheet.set_column("B:B", 45)   # Descrição
        worksheet.set_column("C:E", 18)   # Localização/EAN/Marca
        worksheet.set_column("F:G", 12)   # Estoq / Valida
        worksheet.set_column("H:H", 16)   # estoque_sistema
        worksheet.set_column("I:K", 15)   # diferença / status / criticidade

        header_format = workbook.add_format({
            "bold": True,
            "bg_color": "#1F4E78",
            "font_color": "white",
            "align": "center"
        })

        for col_num, value in enumerate(df.columns):
            worksheet.write(0, col_num, value, header_format)

        red_format = workbook.add_format({"bg_color": "#F4CCCC"})
        yellow_format = workbook.add_format({"bg_color": "#FFF2CC"})
        green_format = workbook.add_format({"bg_color": "#D9EAD3"})

        worksheet.conditional_format(
            1, 0, len(df), len(df.columns) - 1,
            {
                "type": "formula",
                "criteria": '=$K2="CRÍTICA"',
                "format": red_format
            }
        )

        worksheet.conditional_format(
            1, 0, len(df), len(df.columns) - 1,
            {
                "type": "formula",
                "criteria": '=$K2="BAIXA"',
                "format": yellow_format
            }
        )

        worksheet.conditional_format(
            1, 0, len(df), len(df.columns) - 1,
            {
                "type": "formula",
                "criteria": '=$J2="OK"',
                "format": green_format
            }
        )

    logger.info(f"Relatório salvo em: {caminho_saida}")


def gerar_recontagem(df: pd.DataFrame, caminho_saida: str) -> pd.DataFrame:
    """
    Gera planilha de recontagem no mesmo template operacional da planilha principal.
    A coluna Estoq volta vazia para nova contagem.
    Não exibe colunas analíticas para não influenciar a equipe.
    """
    df_recontagem_base = df[df["status"] == "DIVERGENTE"].copy()

    df_recontagem = pd.DataFrame({
        "Cód": df_recontagem_base["Cód"],
        "Descrição": df_recontagem_base["Descrição"],
        "Localização": df_recontagem_base["Localização"],
        "EAN": df_recontagem_base["EAN"],
        "Marca": df_recontagem_base["Marca"],
        "Estoq": "",
        "Valida": ""
    })

    caminho = Path(caminho_saida)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(caminho, engine="openpyxl") as writer:
        df_recontagem.to_excel(writer, sheet_name="Recontagem", index=False, startrow=1)

        ws = writer.sheets["Recontagem"]
        estilizar_aba_recontagem(ws, total_linhas=len(df_recontagem) + 2)

    logger.info(f"Arquivo de recontagem salvo em: {caminho_saida}")
    return df_recontagem


def gerar_resumo_json(df: pd.DataFrame, caminho_saida: str) -> Dict[str, Any]:
    """
    Gera resumo estatístico em JSON.
    """
    caminho = Path(caminho_saida)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    divergentes = df[df["status"] == "DIVERGENTE"].copy()

    resumo = {
        "estatisticas": {
            "total_itens": int(len(df)),
            "ok": int((df["status"] == "OK").sum()),
            "divergentes": int((df["status"] == "DIVERGENTE").sum()),
            "criticas": int((df["criticidade"] == "CRÍTICA").sum()),
            "maior_divergencia": int(df["diferenca_absoluta"].max()) if not df.empty else 0,
            "media_divergencia": round(float(divergentes["diferenca_absoluta"].mean()), 2) if not divergentes.empty else 0.0
        },
        "alerta_critico": bool((df["criticidade"] == "CRÍTICA").any()),
        "top_divergencias": divergentes[
            ["Cód", "Descrição", "Estoq", "estoque_sistema", "diferenca", "criticidade"]
        ].head(10).to_dict(orient="records")
    }

    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(resumo, f, ensure_ascii=False, indent=2)

    logger.info(f"Resumo salvo em: {caminho_saida}")
    return resumo


def validar_inventario(
    arquivo_contagem: str,
    caminho_relatorio: str,
    caminho_resumo: str,
    caminho_recontagem: str
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Valida a planilha de inventário baseada nas abas:
    - Inventario
    - Base_Sistema
    """
    df_inventario, df_base = ler_planilha_inventario(arquivo_contagem)
    validar_colunas(df_inventario, df_base)

    df_resultado = preparar_validacao(df_inventario, df_base)

    gerar_relatorio_excel(df_resultado, caminho_relatorio)
    gerar_recontagem(df_resultado, caminho_recontagem)
    gerar_resumo_json(df_resultado, caminho_resumo)

    total_itens = len(df_resultado)
    divergentes = int((df_resultado["status"] == "DIVERGENTE").sum())
    criticas = int((df_resultado["criticidade"] == "CRÍTICA").sum())
    percentual_divergente = round((divergentes / total_itens) * 100, 1) if total_itens > 0 else 0.0
    impacto_total = int(df_resultado["diferenca_absoluta"].sum())

    resumo_execucao = {
        "total_skus": total_itens,
        "divergentes": divergentes,
        "percentual_divergente": percentual_divergente,
        "criticas": criticas,
        "valor_total_divergencia": impacto_total,
        "alerta_critico": criticas > 0
    }

    logger.info("Validação concluída com sucesso.")
    logger.info(f"Total de itens: {total_itens}")
    logger.info(f"Divergentes: {divergentes} ({percentual_divergente}%)")
    logger.info(f"Críticas: {criticas}")
    logger.info(f"Impacto total: {impacto_total}")

    return df_resultado, resumo_execucao


if __name__ == "__main__":
    arquivo_entrada = "output/planilhas/planilha_inventario.xlsx"
    caminho_relatorio = "output/relatorios/relatorio_divergencias.xlsx"
    caminho_resumo = "output/relatorios/resumo_inventario.json"
    caminho_recontagem = "output/planilhas/recontagem.xlsx"

    try:
        df_resultado, resumo = validar_inventario(
            arquivo_entrada,
            caminho_relatorio,
            caminho_resumo,
            caminho_recontagem
        )
        print("✅ Validação concluída com sucesso.")
        print(resumo)
        print(df_resultado.head())
    except Exception as erro:
        print(f"❌ Erro na validação: {erro}")