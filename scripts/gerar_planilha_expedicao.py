import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


COLUNAS_OBRIGATORIAS = [
    "cod",
    "descricao",
    "localizacao",
    "ean",
    "marca",
    "estoque_sistema"
]


def validar_consolidado(df: pd.DataFrame) -> None:
    """
    Valida se o consolidado possui as colunas obrigatórias.
    """
    faltantes = [col for col in COLUNAS_OBRIGATORIAS if col not in df.columns]
    if faltantes:
        raise ValueError(f"Arquivo consolidado sem colunas obrigatórias: {faltantes}")

    if df.empty:
        raise ValueError("O arquivo consolidado está vazio.")


def aplicar_bordas_grade(ws, linha_inicial: int, linha_final: int, col_inicial: int, col_final: int):
    """
    Aplica bordas finas em toda a grade da planilha.
    """
    thin = Side(style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for row in ws.iter_rows(min_row=linha_inicial, max_row=linha_final, min_col=col_inicial, max_col=col_final):
        for cell in row:
            cell.border = border


def ajustar_larguras(ws):
    """
    Ajusta larguras das colunas para ficar próximo ao template visual.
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


def estilizar_aba_inventario(ws, total_linhas: int):
    """
    Aplica estilo visual à aba principal de inventário.
    """
    roxo = "7030A0"
    branco = "FFFFFF"
    cinza = "E7E6E6"

    # Título mesclado
    ws.merge_cells("A1:G1")
    ws["A1"] = f"INVENTÁRIO {datetime.today().strftime('%d-%m-%Y')}"
    ws["A1"].fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
    ws["A1"].font = Font(color=branco, bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

    # Cabeçalho
    for cell in ws[2]:
        cell.fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
        cell.font = Font(color=branco, bold=True, size=11)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # Área cinza para preenchimento manual
    for row in ws.iter_rows(min_row=3, max_row=total_linhas, min_col=6, max_col=7):
        for cell in row:
            cell.fill = PatternFill(fill_type="solid", start_color=cinza, end_color=cinza)
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # Alinhamentos específicos
    for row in ws.iter_rows(min_row=3, max_row=total_linhas):
        for cell in row:
            if cell.column in [1, 4, 6, 7]:  # Cód, EAN, Estoq, Valida
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Altura das linhas
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 22

    # Congela abaixo do cabeçalho
    ws.freeze_panes = "A3"

    ajustar_larguras(ws)
    aplicar_bordas_grade(ws, linha_inicial=2, linha_final=total_linhas, col_inicial=1, col_final=7)


def estilizar_aba_base(ws, total_linhas: int, total_colunas: int):
    """
    Aplica estilo simples à aba técnica.
    """
    azul = "1F4E78"
    branco = "FFFFFF"

    for cell in ws[1]:
        cell.fill = PatternFill(fill_type="solid", start_color=azul, end_color=azul)
        cell.font = Font(color=branco, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    aplicar_bordas_grade(ws, linha_inicial=1, linha_final=total_linhas, col_inicial=1, col_final=total_colunas)
    ws.freeze_panes = "A2"


def gerar_planilha_contagem(arquivo_consolidado: str, caminho_saida: str) -> pd.DataFrame:
    """
    Gera planilha operacional de inventário com visual similar ao template real.

    Aba Inventario:
    - Cód
    - Descrição
    - Localização
    - EAN
    - Marca
    - Estoq (vazio)
    - Valida (vazio)

    Aba Base_Sistema:
    - base técnica usada para validação futura
    """
    caminho = Path(arquivo_consolidado)

    if not caminho.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arquivo_consolidado}")

    df = pd.read_csv(caminho)
    validar_consolidado(df)

    # Padronização
    df["cod"] = df["cod"].astype(str).str.strip()
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].fillna("").astype(str).str.strip()
    df["ean"] = df["ean"].fillna("").astype(str).str.strip()
    df["marca"] = df["marca"].fillna("").astype(str).str.strip()
    df["estoque_sistema"] = pd.to_numeric(df["estoque_sistema"], errors="coerce").fillna(0).astype(int)

    # Ordenação operacional
    df = df.sort_values(by=["localizacao", "descricao"]).reset_index(drop=True)

    # Aba operacional
    df_inventario = pd.DataFrame({
        "Cód": df["cod"],
        "Descrição": df["descricao"],
        "Localização": df["localizacao"],
        "EAN": df["ean"],
        "Marca": df["marca"],
        "Estoq": "",
        "Valida": ""
    })

    # Aba técnica
    df_base = pd.DataFrame({
        "cod": df["cod"],
        "descricao": df["descricao"],
        "localizacao": df["localizacao"],
        "ean": df["ean"],
        "marca": df["marca"],
        "estoque_sistema": df["estoque_sistema"]
    })

    caminho_excel = Path(caminho_saida)
    caminho_excel.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(caminho_excel, engine="openpyxl") as writer:
        # Escreve aba Inventario começando na linha 2 para reservar o título
        df_inventario.to_excel(writer, sheet_name="Inventario", index=False, startrow=1)
        df_base.to_excel(writer, sheet_name="Base_Sistema", index=False)

        ws_inventario = writer.sheets["Inventario"]
        ws_base = writer.sheets["Base_Sistema"]

        estilizar_aba_inventario(ws_inventario, total_linhas=len(df_inventario) + 2)
        estilizar_aba_base(ws_base, total_linhas=len(df_base) + 1, total_colunas=len(df_base.columns))

        # Opcional: esconder aba técnica
        ws_base.sheet_state = "hidden"

    logger.info(f"Planilha de inventário gerada em: {caminho_saida}")
    logger.info(f"Total de itens: {len(df_inventario)}")

    return df_inventario


if __name__ == "__main__":
    caminho_entrada = "data/processado/estoque_consolidado.csv"
    caminho_saida = "output/planilhas/planilha_inventario.xlsx"

    try:
        df = gerar_planilha_contagem(caminho_entrada, caminho_saida)
        print("✅ Planilha gerada com sucesso.")
        print(df.head())
    except Exception as erro:
        print(f"❌ Erro ao gerar planilha: {erro}")