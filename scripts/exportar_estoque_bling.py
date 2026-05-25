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


def remover_acentos(texto: str) -> str:
    """
    Remove acentos de um texto.
    """
    if not isinstance(texto, str):
        texto = str(texto)

    return ''.join(
        c for c in unicodedata.normalize('NFKD', texto)
        if not unicodedata.combining(c)
    )


def normalizar_nome_coluna(coluna: str) -> str:
    """
    Normaliza nome de coluna:
    - remove acentos
    - lower
    - substitui espaços e separadores por underscore
    """
    coluna = remover_acentos(coluna)
    coluna = coluna.strip().lower()
    coluna = coluna.replace(" ", "_")
    coluna = coluna.replace("/", "_")
    coluna = coluna.replace("-", "_")
    return coluna


def ler_csv_flexivel(caminho_arquivo: Path) -> pd.DataFrame:
    """
    Tenta ler CSV com diferentes encodings e separadores.
    """
    encodings = ["utf-8", "utf-8-sig", "latin1", "cp1252"]
    separadores = [";", ",", "\t"]

    ultimo_erro = None

    for encoding in encodings:
        for sep in separadores:
            try:
                df = pd.read_csv(caminho_arquivo, encoding=encoding, sep=sep)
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
    Mapeia colunas reais do arquivo para colunas padrão do sistema.
    """
    logger.info(f"Colunas originais encontradas: {list(df.columns)}")

    colunas_normalizadas = {col: normalizar_nome_coluna(col) for col in df.columns}
    df = df.rename(columns=colunas_normalizadas)

    logger.info(f"Colunas normalizadas: {list(df.columns)}")

    possiveis_cod = ["codigo", "cod", "sku", "codigo_produto"]
    possiveis_descricao = ["descricao", "produto", "nome", "descricao_produto"]
    possiveis_localizacao = ["localizacao", "endereco", "posicao"]
    possiveis_ean = ["gtin_ean", "ean", "codigo_barras", "gtin"]
    possiveis_marca = ["marca", "fabricante"]
    possiveis_estoque = ["quantidade", "estoque", "estoque_atual", "estoqueatual", "saldo"]

    coluna_cod = next((c for c in possiveis_cod if c in df.columns), None)
    coluna_descricao = next((c for c in possiveis_descricao if c in df.columns), None)
    coluna_localizacao = next((c for c in possiveis_localizacao if c in df.columns), None)
    coluna_ean = next((c for c in possiveis_ean if c in df.columns), None)
    coluna_marca = next((c for c in possiveis_marca if c in df.columns), None)
    coluna_estoque = next((c for c in possiveis_estoque if c in df.columns), None)

    if not coluna_cod:
        raise ValueError(f"Não foi encontrada coluna de código. Colunas disponíveis: {list(df.columns)}")
    if not coluna_descricao:
        raise ValueError(f"Não foi encontrada coluna de descrição. Colunas disponíveis: {list(df.columns)}")
    if not coluna_estoque:
        raise ValueError(f"Não foi encontrada coluna de estoque. Colunas disponíveis: {list(df.columns)}")

    # Campos opcionais podem ficar vazios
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
    Limpa e padroniza os dados.
    """
    df["cod"] = df["cod"].astype(str).str.strip()
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["estoque_sistema"] = pd.to_numeric(df["estoque_sistema"], errors="coerce").fillna(0).astype(int)

    # Remove linhas sem código
    df = df[df["cod"].notna()]
    df = df[df["cod"] != ""]
    df = df[df["cod"].str.lower() != "nan"]

    return df.reset_index(drop=True)


def unificar_estoques(diretorio_bruto: str) -> pd.DataFrame:
    """
    Consolida múltiplos arquivos CSV em um único DataFrame padronizado.
    """
    diretorio = Path(diretorio_bruto)

    if not diretorio.exists():
        raise FileNotFoundError(f"Diretório não encontrado: {diretorio_bruto}")

    arquivos_csv: List[Path] = sorted(diretorio.glob("*.csv"))

    if not arquivos_csv:
        raise FileNotFoundError(f"Nenhum arquivo CSV encontrado em {diretorio_bruto}")

    dfs = []

    for arquivo in arquivos_csv:
        try:
            df = ler_csv_flexivel(arquivo)
            df = mapear_colunas(df)
            df = tratar_dados(df)

            if df.empty:
                logger.warning(f"Arquivo '{arquivo.name}' sem registros válidos após tratamento.")
                continue

            dfs.append(df)
            logger.info(f"Arquivo processado com sucesso: {arquivo.name} | Registros válidos: {len(df)}")

        except Exception as e:
            logger.error(f"Erro ao processar '{arquivo.name}': {str(e)}")

    if not dfs:
        raise ValueError("Nenhum dado válido encontrado nos arquivos CSV.")

    estoque_consolidado = pd.concat(dfs, ignore_index=True)

    # Remove duplicatas por código mantendo o maior estoque
    estoque_consolidado = (
        estoque_consolidado
        .sort_values(by=["cod", "estoque_sistema"], ascending=[True, False])
        .drop_duplicates(subset=["cod"], keep="first")
        .reset_index(drop=True)
    )

    estoque_consolidado = estoque_consolidado.sort_values(by="cod").reset_index(drop=True)

    logger.info(f"Estoque consolidado final com {len(estoque_consolidado)} itens.")
    return estoque_consolidado


def salvar_consolidado(df: pd.DataFrame, caminho_saida: str) -> None:
    """
    Salva o consolidado em CSV.
    """
    caminho = Path(caminho_saida)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    df.to_csv(caminho, index=False, encoding="utf-8-sig")
    logger.info(f"Consolidado salvo em: {caminho}")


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