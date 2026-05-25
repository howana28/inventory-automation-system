import json
import logging
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from scripts.utils_contagem import normalizar_localizacao_para_arquivo, to_int_safe

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


CAMINHO_BASE_PADRAO = Path("data/processado/estoque_consolidado.csv")
DIRETORIO_SAIDA_PADRAO = Path("output/inventario_por_local")
CAMINHO_MANIFESTO_PADRAO = DIRETORIO_SAIDA_PADRAO / "manifesto_localizacoes.json"


COLUNAS_BASE_OBRIGATORIAS = [
    "cod",
    "descricao",
    "localizacao",
    "ean",
    "marca",
    "estoque_sistema"
]

COLUNAS_ARQUIVO_LOCAL = [
    "cod",
    "descricao",
    "localizacao",
    "ean",
    "marca",
    "estoque_sistema",
    "estoq_contado",
    "validade",
    "valida"
]


def carregar_base_consolidada(caminho_base: Path = CAMINHO_BASE_PADRAO) -> pd.DataFrame:
    """
    Carrega a base consolidada do projeto.

    Espera o arquivo:
        data/processado/estoque_consolidado.csv

    Com as colunas:
        cod, descricao, localizacao, ean, marca, estoque_sistema
    """
    if not caminho_base.exists():
        raise FileNotFoundError(
            f"Base consolidada não encontrada em: {caminho_base}. "
            "Gere a base/planilha antes de quebrar por localização."
        )

    df = pd.read_csv(caminho_base, dtype=str, keep_default_na=False)

    faltantes = [col for col in COLUNAS_BASE_OBRIGATORIAS if col not in df.columns]
    if faltantes:
        raise ValueError(f"Base consolidada sem colunas obrigatórias: {faltantes}")

    df["cod"] = df["cod"].astype(str).str.strip()
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["estoque_sistema"] = df["estoque_sistema"].apply(to_int_safe)

    df = df[df["cod"] != ""].copy()

    return df.reset_index(drop=True)


def listar_localizacoes_disponiveis(
    caminho_base: Path = CAMINHO_BASE_PADRAO
) -> List[str]:
    """
    Lista as localizações disponíveis na base consolidada.
    """
    df = carregar_base_consolidada(caminho_base)

    df["localizacao"] = (
        df["localizacao"]
        .fillna("")
        .astype(str)
        .str.strip()
        .replace("", "SEM_LOCALIZACAO")
    )

    localizacoes = (
        df["localizacao"]
        .drop_duplicates()
        .sort_values()
        .tolist()
    )

    return localizacoes


def preparar_dataframe_local(df_local: pd.DataFrame) -> pd.DataFrame:
    """
    Prepara o DataFrame de uma localização para contagem.

    Adiciona as colunas operacionais:
    - estoq_contado
    - validade
    - valida
    """
    df_saida = df_local[
        [
            "cod",
            "descricao",
            "localizacao",
            "ean",
            "marca",
            "estoque_sistema"
        ]
    ].copy()

    df_saida["estoq_contado"] = ""
    df_saida["validade"] = ""
    df_saida["valida"] = ""

    return df_saida[COLUNAS_ARQUIVO_LOCAL]


def gerar_arquivos_por_localizacao(
    caminho_base: Path = CAMINHO_BASE_PADRAO,
    diretorio_saida: Path = DIRETORIO_SAIDA_PADRAO
) -> Dict[str, dict]:
    """
    Lê a base consolidada e gera um arquivo CSV por localização.

    Entrada:
        data/processado/estoque_consolidado.csv

    Saída:
        output/inventario_por_local/{LOCALIZACAO}.csv

    Também gera um manifesto:
        output/inventario_por_local/manifesto_localizacoes.json
    """
    df = carregar_base_consolidada(caminho_base)

    diretorio_saida.mkdir(parents=True, exist_ok=True)

    df["localizacao"] = (
        df["localizacao"]
        .fillna("")
        .astype(str)
        .str.strip()
        .replace("", "SEM_LOCALIZACAO")
    )

    manifesto: Dict[str, dict] = {}

    for localizacao, df_local in df.groupby("localizacao"):
        nome_arquivo = normalizar_localizacao_para_arquivo(localizacao)
        caminho_saida = diretorio_saida / f"{nome_arquivo}.csv"

        df_saida = preparar_dataframe_local(df_local)
        df_saida.to_csv(caminho_saida, index=False, encoding="utf-8-sig")

        manifesto[localizacao] = {
            "localizacao": localizacao,
            "arquivo": str(caminho_saida),
            "nome_arquivo": caminho_saida.name,
            "total_itens": int(len(df_saida)),
            "estoque_sistema_total": int(df_saida["estoque_sistema"].sum())
        }

        logger.info(
            f"Arquivo gerado para localização '{localizacao}': "
            f"{caminho_saida} | itens={len(df_saida)}"
        )

    salvar_manifesto(manifesto, diretorio_saida / "manifesto_localizacoes.json")

    logger.info(f"Total de localizações geradas: {len(manifesto)}")

    return manifesto


def salvar_manifesto(
    manifesto: Dict[str, dict],
    caminho_manifesto: Path = CAMINHO_MANIFESTO_PADRAO
) -> None:
    """
    Salva o manifesto das localizações em JSON.
    """
    caminho_manifesto.parent.mkdir(parents=True, exist_ok=True)

    with open(caminho_manifesto, "w", encoding="utf-8") as f:
        json.dump(manifesto, f, ensure_ascii=False, indent=2)

    logger.info(f"Manifesto de localizações salvo em: {caminho_manifesto}")


def carregar_manifesto(
    caminho_manifesto: Path = CAMINHO_MANIFESTO_PADRAO
) -> Dict[str, dict]:
    """
    Carrega o manifesto de localizações, se existir.
    """
    if not caminho_manifesto.exists():
        return {}

    with open(caminho_manifesto, "r", encoding="utf-8") as f:
        return json.load(f)


def obter_caminho_arquivo_localizacao(
    localizacao: str,
    diretorio_saida: Path = DIRETORIO_SAIDA_PADRAO
) -> Path:
    """
    Retorna o caminho esperado do arquivo CSV de uma localização.
    """
    nome_arquivo = normalizar_localizacao_para_arquivo(localizacao)
    return diretorio_saida / f"{nome_arquivo}.csv"


def carregar_base_localizacao(
    localizacao: str,
    diretorio_saida: Path = DIRETORIO_SAIDA_PADRAO,
    gerar_se_nao_existir: bool = True
) -> pd.DataFrame:
    """
    Carrega o CSV de uma localização específica.

    Se o arquivo não existir e gerar_se_nao_existir=True,
    gera todos os arquivos por localização antes de tentar carregar.
    """
    caminho_local = obter_caminho_arquivo_localizacao(localizacao, diretorio_saida)

    if not caminho_local.exists() and gerar_se_nao_existir:
        gerar_arquivos_por_localizacao(
            caminho_base=CAMINHO_BASE_PADRAO,
            diretorio_saida=diretorio_saida
        )

    if not caminho_local.exists():
        raise FileNotFoundError(
            f"Arquivo da localização '{localizacao}' não encontrado em: {caminho_local}"
        )

    df = pd.read_csv(caminho_local, dtype=str, keep_default_na=False)

    faltantes = [col for col in COLUNAS_ARQUIVO_LOCAL if col not in df.columns]
    if faltantes:
        raise ValueError(
            f"Arquivo da localização '{localizacao}' sem colunas obrigatórias: {faltantes}"
        )

    df["cod"] = df["cod"].astype(str).str.strip()
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["estoque_sistema"] = df["estoque_sistema"].apply(to_int_safe)

    return df.reset_index(drop=True)


def resumo_por_localizacao(
    caminho_base: Path = CAMINHO_BASE_PADRAO
) -> pd.DataFrame:
    """
    Retorna um resumo por localização.

    Colunas:
    - localizacao
    - total_skus
    - estoque_sistema_total
    """
    df = carregar_base_consolidada(caminho_base)

    df["localizacao"] = (
        df["localizacao"]
        .fillna("")
        .astype(str)
        .str.strip()
        .replace("", "SEM_LOCALIZACAO")
    )

    resumo = (
        df.groupby("localizacao", as_index=False)
        .agg(
            total_skus=("cod", "count"),
            estoque_sistema_total=("estoque_sistema", "sum")
        )
        .sort_values("localizacao")
        .reset_index(drop=True)
    )

    return resumo


if __name__ == "__main__":
    try:
        manifesto_gerado = gerar_arquivos_por_localizacao()
        print("✅ Arquivos por localização gerados com sucesso.")
        print(f"Total de localizações: {len(manifesto_gerado)}")

        for local, info in list(manifesto_gerado.items())[:10]:
            print(f"- {local}: {info['total_itens']} itens | {info['arquivo']}")

    except Exception as erro:
        print(f"❌ Erro ao quebrar por localização: {erro}")