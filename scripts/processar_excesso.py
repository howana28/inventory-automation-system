import logging
import unicodedata
from pathlib import Path
from typing import List

import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


# Linha 5 da planilha visual = índice 4 no pandas
LINHA_CABECALHO_EXCESSO = 4

COLUNAS_ESPERADAS = [
    "sku",
    "caixa",
    "local",
    "produto",
    "marca",
    "quantidade"
]


def remover_acentos(texto: str) -> str:
    """
    Remove acentos de uma string.
    """
    if texto is None:
        return ""

    texto = str(texto)

    return "".join(
        c for c in unicodedata.normalize("NFKD", texto)
        if not unicodedata.combining(c)
    )


def normalizar_nome_coluna(coluna: str) -> str:
    """
    Normaliza nome de coluna para facilitar mapeamento.
    """
    coluna = remover_acentos(str(coluna))
    coluna = coluna.strip().lower()
    coluna = coluna.replace(" ", "_")
    coluna = coluna.replace("/", "_")
    coluna = coluna.replace("-", "_")

    return coluna


def normalizar_sku(valor) -> str:
    """
    Normaliza SKU vindo da planilha.

    Regras:
    - converte para texto
    - remove espaços
    - remove .0 de números vindos do Excel
    - remove quebras de linha/tab
    """
    if valor is None:
        return ""

    sku = str(valor).strip()
    sku = sku.replace("\n", "").replace("\r", "").replace("\t", "").replace(" ", "")

    if sku.endswith(".0"):
        sku = sku[:-2]

    return sku


def normalizar_quantidade(valor) -> int:
    """
    Converte quantidade para inteiro de forma segura.
    """
    if valor is None:
        return 0

    try:
        texto = str(valor).strip()

        if texto == "":
            return 0

        texto = texto.replace(",", ".")

        return int(float(texto))

    except Exception:
        return 0


def juntar_valores_unicos(valores: pd.Series) -> str:
    """
    Junta valores únicos em texto separado por vírgula.
    Usado para caixas e locais quando o SKU aparece mais de uma vez.
    """
    unicos = (
        valores
        .dropna()
        .astype(str)
        .str.strip()
    )

    unicos = [v for v in unicos if v and v.lower() != "nan"]

    return ", ".join(sorted(set(unicos)))


def ler_planilha_excesso(caminho_arquivo: str | Path) -> pd.DataFrame:
    """
    Lê a planilha de excesso.

    A planilha possui cabeçalho real na linha 5.
    Portanto usamos header=4.

    Esperado na linha 5:
    SKU | CAIXA | LOCAL | PRODUTO | MARCA | QUANTIDADE
    """
    caminho = Path(caminho_arquivo)

    if not caminho.exists():
        raise FileNotFoundError(f"Planilha de excesso não encontrada: {caminho}")

    extensao = caminho.suffix.lower()

    if extensao in [".xlsx", ".xls"]:
        df = pd.read_excel(
            caminho,
            header=LINHA_CABECALHO_EXCESSO,
            dtype=str
        )
    elif extensao == ".csv":
        df = pd.read_csv(
            caminho,
            dtype=str,
            sep=None,
            engine="python"
        )
    else:
        raise ValueError(
            "Formato não suportado para planilha de excesso. "
            "Use .xlsx, .xls ou .csv."
        )

    # Remove colunas totalmente vazias
    df = df.dropna(axis=1, how="all")

    # Normaliza nomes das colunas
    df.columns = [normalizar_nome_coluna(col) for col in df.columns]

    logger.info(f"Colunas encontradas na planilha de excesso: {list(df.columns)}")

    return df


def validar_colunas_excesso(df: pd.DataFrame) -> None:
    """
    Valida se a planilha possui as colunas mínimas necessárias.
    """
    faltantes = [col for col in COLUNAS_ESPERADAS if col not in df.columns]

    if faltantes:
        raise ValueError(
            f"Planilha de excesso sem colunas obrigatórias: {faltantes}. "
            f"Colunas encontradas: {list(df.columns)}"
        )

    if df.empty:
        raise ValueError("Planilha de excesso está vazia.")


def tratar_base_excesso(df: pd.DataFrame) -> pd.DataFrame:
    """
    Limpa e padroniza a base de excesso.
    """
    validar_colunas_excesso(df)

    df = df.copy()

    df["sku"] = df["sku"].apply(normalizar_sku)
    df["caixa"] = df["caixa"].fillna("").astype(str).str.strip()
    df["local"] = df["local"].fillna("").astype(str).str.strip()
    df["produto"] = df["produto"].fillna("").astype(str).str.strip()
    df["marca"] = df["marca"].fillna("").astype(str).str.strip()
    df["quantidade"] = df["quantidade"].apply(normalizar_quantidade)

    # Remove linhas sem SKU
    df = df[df["sku"] != ""].copy()

    # Remove linhas sem quantidade positiva
    # Se futuramente quiser aceitar excesso 0 para conferência, alteramos aqui.
    df = df[df["quantidade"] > 0].copy()

    return df.reset_index(drop=True)


def consolidar_excesso_por_sku(df: pd.DataFrame) -> pd.DataFrame:
    """
    Agrupa a planilha de excesso por SKU.

    Resultado:
    - cod
    - contado_excesso
    - caixas_excesso
    - locais_excesso
    - produto_excesso
    - marca_excesso
    """
    if df.empty:
        return pd.DataFrame(columns=[
            "cod",
            "contado_excesso",
            "caixas_excesso",
            "locais_excesso",
            "produto_excesso",
            "marca_excesso"
        ])

    agrupado = (
        df.groupby("sku", as_index=False)
        .agg(
            contado_excesso=("quantidade", "sum"),
            caixas_excesso=("caixa", juntar_valores_unicos),
            locais_excesso=("local", juntar_valores_unicos),
            produto_excesso=("produto", lambda x: next((v for v in x.astype(str).str.strip() if v), "")),
            marca_excesso=("marca", lambda x: next((v for v in x.astype(str).str.strip() if v), ""))
        )
    )

    agrupado = agrupado.rename(columns={"sku": "cod"})

    agrupado["cod"] = agrupado["cod"].apply(normalizar_sku)
    agrupado["contado_excesso"] = pd.to_numeric(
        agrupado["contado_excesso"],
        errors="coerce"
    ).fillna(0).astype(int)

    agrupado = agrupado.sort_values("cod").reset_index(drop=True)

    return agrupado


def processar_planilha_excesso(caminho_arquivo: str | Path) -> pd.DataFrame:
    """
    Função principal do módulo.

    Entrada:
    - planilha de excesso

    Saída:
    DataFrame consolidado por SKU com:
    - cod
    - contado_excesso
    - caixas_excesso
    - locais_excesso
    - produto_excesso
    - marca_excesso
    """
    df_bruto = ler_planilha_excesso(caminho_arquivo)
    df_tratado = tratar_base_excesso(df_bruto)
    df_consolidado = consolidar_excesso_por_sku(df_tratado)

    logger.info(f"Total de linhas brutas no excesso: {len(df_bruto)}")
    logger.info(f"Total de linhas válidas no excesso: {len(df_tratado)}")
    logger.info(f"Total de SKUs consolidados no excesso: {len(df_consolidado)}")

    return df_consolidado


def salvar_excesso_processado(
    df_excesso: pd.DataFrame,
    caminho_saida: str | Path = "data/processado/excesso_processado.csv"
) -> Path:
    """
    Salva o excesso processado em CSV interno.
    """
    caminho_saida = Path(caminho_saida)
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)

    df_excesso.to_csv(
        caminho_saida,
        index=False,
        encoding="utf-8-sig"
    )

    logger.info(f"Excesso processado salvo em: {caminho_saida}")

    return caminho_saida


if __name__ == "__main__":
    """
    Teste manual.

    Exemplo:
    python scripts/processar_excesso.py
    """
    caminho_teste = "data/bruto/excesso.xlsx"

    try:
        df_excesso = processar_planilha_excesso(caminho_teste)
        salvar_excesso_processado(df_excesso)

        print("✅ Excesso processado com sucesso.")
        print(df_excesso.head(20).to_string(index=False))

    except Exception as erro:
        print(f"❌ Erro ao processar excesso: {erro}")