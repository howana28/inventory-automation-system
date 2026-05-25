import logging
import unicodedata
from pathlib import Path
from typing import List, Tuple

import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# REGRAS DE NEGÓCIO DO INVENTÁRIO
# -----------------------------------------------------------------------------
REMOVER_VARIACOES_COM_HIFEN = True
PREFIXOS_KIT_COMBO = ("8", "9")
REMOVER_FORA_DE_LINHA = True

CAMINHO_EXCLUIDOS = "data/processado/produtos_excluidos_regras.csv"


def remover_acentos(texto: str) -> str:
    """
    Remove acentos de um texto.
    """
    if not isinstance(texto, str):
        texto = str(texto)

    return "".join(
        c for c in unicodedata.normalize("NFKD", texto)
        if not unicodedata.combining(c)
    )


def normalizar_nome_coluna(coluna: str) -> str:
    """
    Normaliza nomes de colunas.
    """
    coluna = remover_acentos(coluna)
    coluna = coluna.strip().lower()
    coluna = coluna.replace(" ", "_")
    coluna = coluna.replace("/", "_")
    coluna = coluna.replace("-", "_")
    coluna = coluna.replace(".", "_")
    return coluna


def ler_csv_flexivel(caminho_arquivo: Path) -> pd.DataFrame:
    """
    Tenta ler CSV com diferentes encodings e separadores.

    Importante:
    - dtype=str preserva SKUs e EANs como texto.
    """
    encodings = ["utf-8", "utf-8-sig", "latin1", "cp1252"]
    separadores = [";", ",", "\t"]

    ultimo_erro = None

    for encoding in encodings:
        for sep in separadores:
            try:
                df = pd.read_csv(
                    caminho_arquivo,
                    encoding=encoding,
                    sep=sep,
                    dtype=str,
                    keep_default_na=False
                )

                if df.shape[1] > 1:
                    logger.info(
                        f"Arquivo '{caminho_arquivo.name}' lido com encoding={encoding} e sep='{sep}'"
                    )
                    return df

            except Exception as erro:
                ultimo_erro = erro

    raise ValueError(
        f"Não foi possível ler o arquivo '{caminho_arquivo.name}'. Último erro: {ultimo_erro}"
    )


def mapear_colunas(df: pd.DataFrame) -> pd.DataFrame:
    """
    Mapeia colunas do CSV para o padrão interno.
    """
    logger.info(f"Colunas originais encontradas: {list(df.columns)}")

    colunas_normalizadas = {col: normalizar_nome_coluna(col) for col in df.columns}
    df = df.rename(columns=colunas_normalizadas)

    logger.info(f"Colunas normalizadas: {list(df.columns)}")

    possiveis_cod = [
        "codigo",
        "cod",
        "sku",
        "codigo_produto"
    ]

    possiveis_descricao = [
        "descricao",
        "produto",
        "nome",
        "descricao_produto"
    ]

    possiveis_localizacao = [
        "localizacao",
        "local",
        "endereco",
        "posicao",
        "prateleira",
        "deposito",
        "armazenamento",
        "local_do_estoque",
        "endereco_estoque"
    ]

    possiveis_ean = [
        "gtin_ean",
        "ean",
        "gtin",
        "codigo_barras",
        "codigo_de_barras"
    ]

    possiveis_marca = [
        "marca",
        "fabricante",
        "marca_produto",
        "nome_marca",
        "marca_do_produto",
        "marca_fornecedor"
    ]

    possiveis_estoque = [
        "quantidade",
        "estoque",
        "estoque_atual",
        "estoqueatual",
        "saldo",
        "saldo_estoque"
    ]

    coluna_cod = next((c for c in possiveis_cod if c in df.columns), None)
    coluna_descricao = next((c for c in possiveis_descricao if c in df.columns), None)
    coluna_localizacao = next((c for c in possiveis_localizacao if c in df.columns), None)
    coluna_ean = next((c for c in possiveis_ean if c in df.columns), None)
    coluna_marca = next((c for c in possiveis_marca if c in df.columns), None)
    coluna_estoque = next((c for c in possiveis_estoque if c in df.columns), None)

    logger.info(
        f"Mapeamento identificado -> cod={coluna_cod}, descricao={coluna_descricao}, "
        f"localizacao={coluna_localizacao}, ean={coluna_ean}, marca={coluna_marca}, "
        f"estoque={coluna_estoque}"
    )

    if not coluna_cod:
        raise ValueError(f"Não foi encontrada coluna de código. Colunas disponíveis: {list(df.columns)}")

    if not coluna_descricao:
        raise ValueError(f"Não foi encontrada coluna de descrição. Colunas disponíveis: {list(df.columns)}")

    if not coluna_estoque:
        raise ValueError(f"Não foi encontrada coluna de estoque. Colunas disponíveis: {list(df.columns)}")

    if not coluna_localizacao:
        df["localizacao"] = ""
        coluna_localizacao = "localizacao"

    if not coluna_ean:
        df["ean"] = ""
        coluna_ean = "ean"

    if not coluna_marca:
        df["marca"] = ""
        coluna_marca = "marca"

    df = df.rename(columns={
        coluna_cod: "cod",
        coluna_descricao: "descricao",
        coluna_localizacao: "localizacao",
        coluna_ean: "ean",
        coluna_marca: "marca",
        coluna_estoque: "estoque_sistema"
    })

    return df[["cod", "descricao", "localizacao", "ean", "marca", "estoque_sistema"]].copy()


def tratar_dados(df: pd.DataFrame) -> pd.DataFrame:
    """
    Limpa e padroniza os dados finais.
    """
    df["cod"] = df["cod"].astype(str).str.strip()
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()

    df["estoque_sistema"] = (
        df["estoque_sistema"]
        .astype(str)
        .str.strip()
        .str.replace(",", ".", regex=False)
    )

    df["estoque_sistema"] = pd.to_numeric(
        df["estoque_sistema"],
        errors="coerce"
    ).fillna(0).astype(int)

    df = df[df["cod"].notna()]
    df = df[df["cod"] != ""]
    df = df[df["cod"].str.lower() != "nan"]

    return df.reset_index(drop=True)


def classificar_motivo_exclusao(row: pd.Series) -> str:
    """
    Classifica motivo de exclusão conforme regras operacionais.
    """
    cod = str(row.get("cod", "")).strip()
    descricao = str(row.get("descricao", "")).strip().upper()
    localizacao = str(row.get("localizacao", "")).strip().upper()

    if REMOVER_VARIACOES_COM_HIFEN and "-" in cod:
        return "VARIACAO_SKU_COM_HIFEN"

    if cod.startswith(PREFIXOS_KIT_COMBO):
        return "KIT_COMBO_PREFIXO_8_9"

    if REMOVER_FORA_DE_LINHA:
        if "FL" in localizacao or "FORA DE LINHA" in localizacao:
            return "FORA_DE_LINHA_LOCALIZACAO"

        if "FL>" in descricao or "FORA DE LINHA" in descricao:
            return "FORA_DE_LINHA_DESCRICAO"

    return ""


def aplicar_regras_inventario(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Aplica regras para remover itens que não devem entrar no inventário.

    Retorna:
    - DataFrame válido
    - DataFrame excluído
    """
    df = df.copy()

    df["motivo_exclusao"] = df.apply(classificar_motivo_exclusao, axis=1)

    df_excluidos = df[df["motivo_exclusao"] != ""].copy()
    df_validos = df[df["motivo_exclusao"] == ""].copy()

    df_validos = df_validos.drop(columns=["motivo_exclusao"])

    return df_validos.reset_index(drop=True), df_excluidos.reset_index(drop=True)


def salvar_excluidos(df_excluidos: pd.DataFrame) -> None:
    """
    Salva produtos excluídos pelas regras de negócio.
    """
    if df_excluidos.empty:
        return

    caminho = Path(CAMINHO_EXCLUIDOS)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    df_excluidos.to_csv(caminho, index=False, encoding="utf-8-sig")

    logger.info(f"Produtos excluídos pelas regras salvos em: {caminho}")
    logger.info(f"Total de produtos excluídos: {len(df_excluidos)}")


def unificar_estoques(diretorio_bruto: str) -> pd.DataFrame:
    """
    Consolida múltiplos arquivos CSV exportados do Bling em um único DataFrame.
    Também aplica as regras de negócio para remover kits, variações e fora de linha.
    """
    diretorio = Path(diretorio_bruto)

    if not diretorio.exists():
        raise FileNotFoundError(f"Diretório não encontrado: {diretorio_bruto}")

    arquivos_csv: List[Path] = sorted(diretorio.glob("*.csv"))

    if not arquivos_csv:
        raise FileNotFoundError(f"Nenhum arquivo CSV encontrado em {diretorio_bruto}")

    dfs_validos = []
    dfs_excluidos = []

    for arquivo in arquivos_csv:
        try:
            df = ler_csv_flexivel(arquivo)
            df = mapear_colunas(df)
            df = tratar_dados(df)

            if df.empty:
                logger.warning(f"Arquivo '{arquivo.name}' sem registros válidos após tratamento.")
                continue

            df_validos, df_excluidos = aplicar_regras_inventario(df)

            df_validos["arquivo_origem"] = arquivo.name
            if not df_excluidos.empty:
                df_excluidos["arquivo_origem"] = arquivo.name

            dfs_validos.append(df_validos)

            if not df_excluidos.empty:
                dfs_excluidos.append(df_excluidos)

            logger.info(
                f"Arquivo processado: {arquivo.name} | "
                f"válidos={len(df_validos)} | excluídos={len(df_excluidos)}"
            )

        except Exception as e:
            logger.error(f"Erro ao processar '{arquivo.name}': {str(e)}")

    if not dfs_validos:
        raise ValueError("Nenhum dado válido encontrado nos arquivos CSV.")

    base_consolidada = pd.concat(dfs_validos, ignore_index=True)

    if dfs_excluidos:
        base_excluidos = pd.concat(dfs_excluidos, ignore_index=True)
        salvar_excluidos(base_excluidos)

    # Remove coluna técnica de origem antes de gerar planilha
    if "arquivo_origem" in base_consolidada.columns:
        base_consolidada = base_consolidada.drop(columns=["arquivo_origem"])

    base_consolidada = (
        base_consolidada
        .sort_values(by=["cod", "estoque_sistema"], ascending=[True, False])
        .drop_duplicates(subset=["cod"], keep="first")
        .reset_index(drop=True)
    )

    base_consolidada = base_consolidada.sort_values(by="cod").reset_index(drop=True)

    logger.info(f"Base consolidada final com {len(base_consolidada)} itens válidos.")
    return base_consolidada


def salvar_consolidado(df: pd.DataFrame, caminho_saida: str) -> None:
    """
    Salva a base consolidada em CSV.
    """
    caminho = Path(caminho_saida)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    df.to_csv(caminho, index=False, encoding="utf-8-sig")
    logger.info(f"Base consolidada salva em: {caminho}")


if __name__ == "__main__":
    caminho_entrada = "data/bruto"
    caminho_saida = "data/processado/estoque_consolidado.csv"

    try:
        df_consolidado = unificar_estoques(caminho_entrada)
        salvar_consolidado(df_consolidado, caminho_saida)
        print("✅ Consolidação concluída com sucesso.")
        print(df_consolidado.head())
    except Exception as erro:
        print(f"❌ Erro na consolidação: {erro}")