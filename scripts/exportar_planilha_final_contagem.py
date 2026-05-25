import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List

import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


CAMINHO_BASE_CONSOLIDADA = Path("data/processado/estoque_consolidado.csv")
DIRETORIO_CONTAGENS_RUA = Path("data/processado/contagens_rua")
DIRETORIO_SAIDA = Path("output/planilhas")
CAMINHO_SAIDA_PADRAO = DIRETORIO_SAIDA / "inventario_final_contado.xlsx"


COLUNAS_INVENTARIO = [
    "Cód",
    "Descrição",
    "Localização",
    "EAN",
    "Marca",
    "Estoq",
    "Valida"
]


COLUNAS_BASE_SISTEMA = [
    "cod",
    "descricao",
    "localizacao",
    "ean",
    "marca",
    "imagem_url",
    "estoque_sistema"
]


def carregar_base_consolidada(
    caminho_base: Path = CAMINHO_BASE_CONSOLIDADA
) -> pd.DataFrame:
    """
    Carrega a base consolidada usada pelo sistema.

    Essa base será usada para montar:
    - a aba Inventario
    - a aba Base_Sistema
    """
    if not caminho_base.exists():
        raise FileNotFoundError(
            f"Base consolidada não encontrada em: {caminho_base}. "
            "Gere a base pela API ou CSV antes de extrair a planilha final."
        )

    df = pd.read_csv(caminho_base, dtype=str, keep_default_na=False)

    for coluna in ["cod", "descricao", "localizacao", "ean", "marca", "estoque_sistema"]:
        if coluna not in df.columns:
            df[coluna] = ""

    if "imagem_url" not in df.columns:
        df["imagem_url"] = ""

    df["cod"] = (
        df["cod"]
        .astype(str)
        .str.strip()
        .str.replace(r"\s+", "", regex=True)
    )

    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["imagem_url"] = df["imagem_url"].astype(str).str.strip()

    df["estoque_sistema"] = (
        pd.to_numeric(df["estoque_sistema"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    df = df[df["cod"] != ""].copy()

    df = (
        df.sort_values(by=["localizacao", "cod"])
        .drop_duplicates(subset=["cod"], keep="first")
        .reset_index(drop=True)
    )

    return df


def listar_jsons_contagem_rua(
    diretorio: Path = DIRETORIO_CONTAGENS_RUA
) -> List[Path]:
    """
    Lista arquivos JSON das contagens por rua.
    """
    if not diretorio.exists():
        return []

    return sorted(diretorio.glob("contagem_RUA_*.json"))


def carregar_json(caminho: Path) -> Dict[str, Any]:
    """
    Carrega um arquivo JSON.
    """
    with open(caminho, "r", encoding="utf-8") as f:
        return json.load(f)


def consolidar_contagens_json(
    diretorio: Path = DIRETORIO_CONTAGENS_RUA
) -> pd.DataFrame:
    """
    Consolida os JSONs de contagem em uma tabela por SKU.

    Resultado:
    - cod
    - contado
    - validade
    """
    arquivos = listar_jsons_contagem_rua(diretorio)

    registros = []

    for arquivo in arquivos:
        dados = carregar_json(arquivo)

        for item in dados.get("itens", []):
            cod = str(item.get("cod", "")).strip()
            contado = item.get("contado", 0)
            validade = str(item.get("validade", "")).strip()

            if not cod:
                continue

            contado = pd.to_numeric(contado, errors="coerce")

            if pd.isna(contado):
                contado = 0

            registros.append({
                "cod": cod,
                "contado": int(contado),
                "validade": validade
            })

    if not registros:
        return pd.DataFrame(columns=["cod", "contado", "validade"])

    df = pd.DataFrame(registros)

    df["cod"] = (
        df["cod"]
        .astype(str)
        .str.strip()
        .str.replace(r"\s+", "", regex=True)
    )

    df["contado"] = (
        pd.to_numeric(df["contado"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    df["validade"] = df["validade"].astype(str).str.strip()

    df_final = (
        df.groupby("cod", as_index=False)
        .agg({
            "contado": "sum",
            "validade": lambda x: next((v for v in x if str(v).strip()), "")
        })
    )

    return df_final


def montar_aba_inventario(
    df_base: pd.DataFrame,
    df_contagens: pd.DataFrame
) -> pd.DataFrame:
    """
    Monta a aba Inventario no mesmo padrão do template original.

    Importante:
    - A planilha final precisa continuar compatível com a validação.
    - Por isso ela leva todos os produtos da base.
    - Os produtos contados recebem Estoq/Valida.
    - Os não contados ficam com Estoq vazio.
    """
    df = df_base.copy()

    if df_contagens.empty:
        df["contado"] = ""
        df["validade"] = ""
    else:
        df = df.merge(
            df_contagens,
            on="cod",
            how="left"
        )

        df["contado"] = df["contado"].fillna("")
        df["validade"] = df["validade"].fillna("").astype(str).str.strip()

        # Se não foi contado, deixa vazio em vez de 0.
        # Isso mantém o comportamento parecido com planilha operacional preenchível.
        df["contado"] = df["contado"].apply(
            lambda x: "" if str(x).strip() in ["", "nan", "None"] else int(float(x))
        )

    df_inventario = pd.DataFrame({
        "Cód": df["cod"].astype(str).str.strip(),
        "Descrição": df["descricao"].astype(str).str.strip(),
        "Localização": df["localizacao"].astype(str).str.strip(),
        "EAN": df["ean"].astype(str).str.strip(),
        "Marca": df["marca"].astype(str).str.strip(),
        "Estoq": df["contado"],
        "Valida": df["validade"].astype(str).str.strip()
    })

    df_inventario = (
        df_inventario
        .sort_values(by=["Localização", "Cód"])
        .reset_index(drop=True)
    )

    return df_inventario[COLUNAS_INVENTARIO]


def montar_aba_base_sistema(df_base: pd.DataFrame) -> pd.DataFrame:
    """
    Monta a aba Base_Sistema.

    Essa aba é obrigatória para a validação reconhecer a planilha.
    """
    df = df_base.copy()

    for coluna in COLUNAS_BASE_SISTEMA:
        if coluna not in df.columns:
            df[coluna] = ""

    df = df[COLUNAS_BASE_SISTEMA].copy()

    df["cod"] = df["cod"].astype(str).str.strip()
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["imagem_url"] = df["imagem_url"].astype(str).str.strip()

    df["estoque_sistema"] = (
        pd.to_numeric(df["estoque_sistema"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    return df


def aplicar_bordas(ws, min_row: int, max_row: int, min_col: int, max_col: int) -> None:
    """
    Aplica bordas finas na planilha.
    """
    thin = Side(style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for row in ws.iter_rows(
        min_row=min_row,
        max_row=max_row,
        min_col=min_col,
        max_col=max_col
    ):
        for cell in row:
            cell.border = border


def estilizar_aba_inventario(ws, total_linhas: int) -> None:
    """
    Estiliza a aba Inventario.
    """
    roxo = "7030A0"
    branco = "FFFFFF"
    cinza = "E7E6E6"

    ws.merge_cells("A1:G1")
    ws["A1"] = f"INVENTÁRIO CONTADO {datetime.today().strftime('%d/%m/%Y')}"
    ws["A1"].fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
    ws["A1"].font = Font(color=branco, bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

    for cell in ws[2]:
        cell.fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
        cell.font = Font(color=branco, bold=True, size=11)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    if total_linhas >= 3:
        for row in ws.iter_rows(
            min_row=3,
            max_row=total_linhas,
            min_col=6,
            max_col=7
        ):
            for cell in row:
                cell.fill = PatternFill(fill_type="solid", start_color=cinza, end_color=cinza)
                cell.alignment = Alignment(horizontal="center", vertical="center")

    larguras = {
        "A": 14,
        "B": 55,
        "C": 20,
        "D": 20,
        "E": 20,
        "F": 12,
        "G": 16
    }

    for col, largura in larguras.items():
        ws.column_dimensions[col].width = largura

    ws.row_dimensions[1].height = 26
    ws.row_dimensions[2].height = 22

    ws.freeze_panes = "A3"

    aplicar_bordas(
        ws,
        min_row=2,
        max_row=max(total_linhas, 2),
        min_col=1,
        max_col=7
    )


def estilizar_aba_base_sistema(ws, total_linhas: int, total_colunas: int) -> None:
    """
    Estiliza minimamente a aba Base_Sistema.
    """
    azul = "1F4E78"
    branco = "FFFFFF"

    for cell in ws[1]:
        cell.fill = PatternFill(fill_type="solid", start_color=azul, end_color=azul)
        cell.font = Font(color=branco, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for col_idx in range(1, total_colunas + 1):
        letra = get_column_letter(col_idx)
        ws.column_dimensions[letra].width = 22

    ws.freeze_panes = "A2"

    aplicar_bordas(
        ws,
        min_row=1,
        max_row=max(total_linhas, 1),
        min_col=1,
        max_col=total_colunas
    )


def gerar_planilha_final_contagem(
    diretorio_contagens: Path = DIRETORIO_CONTAGENS_RUA,
    caminho_saida: Path = CAMINHO_SAIDA_PADRAO,
    caminho_base: Path = CAMINHO_BASE_CONSOLIDADA
) -> Path:
    """
    Gera a planilha final do inventário contado em formato compatível
    com a validação do sistema.

    Abas geradas:
    - Inventario
    - Base_Sistema
    """
    df_base = carregar_base_consolidada(caminho_base)
    df_contagens = consolidar_contagens_json(diretorio_contagens)

    df_inventario = montar_aba_inventario(df_base, df_contagens)
    df_base_sistema = montar_aba_base_sistema(df_base)

    caminho_saida.parent.mkdir(parents=True, exist_ok=True)

    if caminho_saida.exists():
        caminho_saida.unlink()

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_inventario.to_excel(
            writer,
            sheet_name="Inventario",
            index=False,
            startrow=1
        )

        df_base_sistema.to_excel(
            writer,
            sheet_name="Base_Sistema",
            index=False
        )

        ws_inv = writer.sheets["Inventario"]
        ws_base = writer.sheets["Base_Sistema"]

        estilizar_aba_inventario(
            ws_inv,
            total_linhas=len(df_inventario) + 2
        )

        estilizar_aba_base_sistema(
            ws_base,
            total_linhas=len(df_base_sistema) + 1,
            total_colunas=len(df_base_sistema.columns)
        )

    qtd_contados = 0

    if not df_contagens.empty:
        qtd_contados = int((df_contagens["contado"] > 0).sum())

    logger.info(f"Planilha final compatível gerada em: {caminho_saida}")
    logger.info(f"Total de SKUs na base: {len(df_base)}")
    logger.info(f"Total de SKUs com contagem: {qtd_contados}")

    return caminho_saida


if __name__ == "__main__":
    try:
        caminho = gerar_planilha_final_contagem()
        print(f"✅ Planilha final gerada em: {caminho}")

    except Exception as erro:
        print(f"❌ Erro ao gerar planilha final: {erro}")